"""Async Valetudo HTTP client (runs inside Home Assistant)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol
from urllib.parse import urlparse

from aiohttp import BasicAuth, ClientError, ClientSession, ClientTimeout

from .voice_dock_helpers import (
    MAX_REQUEST_ATTEMPTS,
    RETRY_BACKOFFS_S,
    is_retryable_transport_error,
    is_transient_http_error,
)

_LOGGER = logging.getLogger(__name__)

# The robot starts speaking after the HTTP reply. The longest command clip on
# this firmware is about 2.4 s, so the mute stays up until that sentence ends.
SPEAKER_ANNOUNCE_HOLD_S = 4.0
# Mute before the GoTo point is reached. "Reached the target" must start while
# the speaker is already at 0. Navigation polls once a second.
SPEAKER_ARRIVAL_MUTE_CM = 150.0


class _BasicControlApi(Protocol):
    async def get_state(self) -> dict[str, Any]: ...

    async def basic_control(self, action: str) -> None: ...


class ValetudoApiError(Exception):
    """Raised when Valetudo HTTP calls fail."""


def robot_status_from_state(state: dict[str, Any] | None) -> tuple[str, str]:
    """Extract ``(value, flag)`` from a Valetudo RobotState payload.

    Real Valetudo nests status under ``attributes`` as ``StatusStateAttribute``.
    Unit fakes and older callers may still send a flat ``{\"value\": \"idle\"}``.
    """
    if not isinstance(state, dict):
        return "", ""
    for attr in state.get("attributes") or []:
        if not isinstance(attr, dict):
            continue
        cls = str(attr.get("__class") or "")
        if cls.endswith("StatusStateAttribute"):
            return (
                str(attr.get("value") or "").lower(),
                str(attr.get("flag") or "").lower(),
            )
    value = str(
        state.get("value") or state.get("status") or state.get("state") or ""
    ).lower()
    flag = str(state.get("flag") or "").lower()
    return value, flag


def is_onboard_zone_cleaning(value: str, flag: str) -> bool:
    """True when Valetudo is running a zone clean we must not abort.

    Zone cleaning runs onboard after ``ZoneCleaningCapability`` start. Callers
    must wait for the zone to finish — never ``stop`` or re-send zone points
    while this is true. Dock-return interruption happens only *after* the zone
    flag clears (F08-G07 / F08-G08).
    """
    value_l = (value or "").lower()
    flag_l = (flag or "").lower()
    if value_l in {"idle", "docked", "error"}:
        return False
    return flag_l == "zone" or (
        value_l == "cleaning" and flag_l in {"zone", "zone_cleaning"}
    )


def is_returning_to_station(value: str, flag: str = "") -> bool:
    """True when the robot is heading to / entering the dock after a job.

    Used to abort auto-dock between remaining mission zones (F08-G07).
    Valetudo API uses ``returning``; HA UI often shows the German label
    "Returning to dock" (and German Valetudo labels) for the same status.
    """
    value_l = (value or "").lower().strip()
    flag_l = (flag or "").lower().strip()
    if value_l in {
        "returning",
        "returning_home",
        "docking",
        "going_home",
        "home",
        "chargego",
        "charger_go",
    }:
        return True
    # Localised / verbose status strings (rare on REST, common on HA entity).
    if "returning" in value_l or "rückkehr" in value_l or "rueckkehr" in value_l:
        return True
    if "ladestation" in value_l and (
        "rück" in value_l or "rueck" in value_l or "return" in value_l or "dock" in value_l
    ):
        return True
    # Some firmwares keep value=going/moving with a home/dock flag.
    if value_l in {"going", "moving"} and flag_l in {
        "home",
        "dock",
        "docking",
        "returning",
        "returning_home",
        "charge",
    }:
        return True
    return False


_MOTION_CLEARED = frozenset({"idle", "error", "paused", "docked", ""})


async def clear_robot_motion(
    api: _BasicControlApi,
    *,
    timeout: float = 20.0,
    poll_s: float = 0.35,
    reason: str = "clear motion",
    only_returning: bool = False,
) -> None:
    """Keep interrupting until the robot is idle/paused/docked/error (F39).

    One ``stop`` is often not enough on the V1: firmware may keep ``going``
    toward the last GoTo target or stay in ``returning``. Escalate to ``pause``
    on the next poll. When ``only_returning`` is True (dock suppress between
    zones), ordinary GoTo ``going``/``moving`` is left alone.
    """
    deadline = asyncio.get_running_loop().time() + float(timeout)
    interrupted = False
    used_pause = False
    while asyncio.get_running_loop().time() < deadline:
        value, flag = robot_status_from_state(await api.get_state())
        if value in _MOTION_CLEARED:
            if interrupted:
                _LOGGER.info(
                    "Robot motion cleared (%s; status=%s pause=%s)",
                    reason,
                    value,
                    used_pause,
                )
            return
        returning = is_returning_to_station(value, flag)
        if only_returning and not (returning or value == "docked"):
            # Mid-GoTo / cleaning — caller only wanted dock-return suppressed.
            return
        _LOGGER.info(
            "Interrupt robot motion (%s; status=%s flag=%s pause=%s)",
            reason,
            value,
            flag,
            used_pause,
        )
        action = "pause" if used_pause else "stop"
        try:
            await api.basic_control(action)
            interrupted = True
            if action == "stop":
                used_pause = True
        except ValetudoApiError:
            _LOGGER.debug(
                "%s to clear motion failed (%s)", action, reason, exc_info=True
            )
            used_pause = True
        await asyncio.sleep(float(poll_s))


def iter_zone_batches(
    rectangles_cm: list[list[float]],
    *,
    batch_size: int,
) -> list[list[list[float]]]:
    """Split zone rects into vendor-sized batches (F08-G01 / F08-S17)."""
    size = max(1, int(batch_size))
    rects = [r for r in rectangles_cm if r is not None and len(r) == 4]
    return [rects[i : i + size] for i in range(0, len(rects), size)]


class ValetudoApi:
    def __init__(
        self,
        session: ClientSession,
        host: str,
        username: str,
        password: str,
        *,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._session = session
        parsed = urlparse(host if "://" in host else f"http://{host}")
        netloc = parsed.netloc or parsed.path
        self._base = f"{parsed.scheme or 'http'}://{netloc.rstrip('/')}"
        self._auth = BasicAuth(username, password) if username else None
        self._timeout = ClientTimeout(total=timeout_seconds)
        # Level heard before our command. The mute stays until the robot has
        # spoken the sentence for that command, then this value is written back.
        self._saved_speaker_volume: int | None = None
        self._speaker_unsupported = False
        self._speaker_hold_s = SPEAKER_ANNOUNCE_HOLD_S
        self._speaker_restore_task: asyncio.Task[None] | None = None

    async def get_map(self) -> dict[str, Any]:
        return await self._request_json("GET", "/api/v2/robot/state/map")

    async def get_state(self) -> dict[str, Any]:
        """Robot status payload (value: idle/docked/cleaning/going/…)."""
        return await self._request_json("GET", "/api/v2/robot/state")

    async def read_speaker_volume(self) -> int | None:
        """Current speaker volume, or None when the robot has no speaker API."""
        if getattr(self, "_speaker_unsupported", False):
            return None
        try:
            payload = await self._request_json(
                "GET",
                "/api/v2/robot/capabilities/SpeakerVolumeControlCapability",
            )
        except ValetudoApiError as err:
            if "-> 404:" in str(err):
                self._speaker_unsupported = True
            _LOGGER.debug("speaker volume read skipped: %s", err)
            return None
        raw = payload.get("volume")
        if raw is None:
            return None
        return max(0, min(100, int(raw)))

    async def set_speaker_volume(self, volume: int) -> None:
        """Set the speaker. Failures are logged and swallowed."""
        if getattr(self, "_speaker_unsupported", False):
            return
        level = max(0, min(100, int(volume)))
        try:
            await self._request_json(
                "PUT",
                "/api/v2/robot/capabilities/SpeakerVolumeControlCapability",
                json={"action": "set_volume", "value": level},
            )
        except ValetudoApiError as err:
            if "-> 404:" in str(err):
                self._speaker_unsupported = True
            _LOGGER.debug("speaker volume %s skipped: %s", level, err)

    def _cancel_speaker_restore(self) -> None:
        task = getattr(self, "_speaker_restore_task", None)
        if task is not None and not task.done():
            task.cancel()
        self._speaker_restore_task = None

    def _speaker_hold_seconds(self) -> float:
        return float(getattr(self, "_speaker_hold_s", 0.0) or 0.0)

    async def quiet_speaker(self) -> None:
        """Read the current level, then force 0. Safe to call on every command."""
        if getattr(self, "_speaker_unsupported", False):
            return
        self._cancel_speaker_restore()
        current = await self.read_speaker_volume()
        if current is not None and current > 0:
            self._saved_speaker_volume = current
        await self.set_speaker_volume(0)

    async def restore_speaker(self) -> None:
        """Write the level from before this command back."""
        self._cancel_speaker_restore()
        saved = getattr(self, "_saved_speaker_volume", None)
        if getattr(self, "_speaker_unsupported", False) or saved is None:
            return
        await self.set_speaker_volume(saved)

    def _schedule_speaker_restore(self) -> None:
        """Restore after the announcement, unless another command extends the mute."""
        self._cancel_speaker_restore()
        hold = self._speaker_hold_seconds()
        if hold <= 0:
            return

        async def _later() -> None:
            try:
                await asyncio.sleep(hold)
                saved = getattr(self, "_saved_speaker_volume", None)
                if getattr(self, "_speaker_unsupported", False) or saved is None:
                    return
                await self.set_speaker_volume(saved)
            except asyncio.CancelledError:
                return

        self._speaker_restore_task = asyncio.get_running_loop().create_task(_later())

    async def _release_speaker_after_command(self) -> None:
        if self._speaker_hold_seconds() <= 0:
            await self.restore_speaker()
            return
        self._schedule_speaker_restore()

    async def mute_through_announcement(self) -> None:
        """Mute a sentence the robot says on its own, then restore afterwards."""
        await self.quiet_speaker()
        await self._release_speaker_after_command()

    async def goto(self, x_cm: float, y_cm: float) -> None:
        await self.quiet_speaker()
        try:
            self._note_motion()
            await self._request_json(
                "PUT",
                "/api/v2/robot/capabilities/GoToLocationCapability",
                json={
                    "action": "goto",
                    "coordinates": {"x": float(x_cm), "y": float(y_cm)},
                },
            )
        finally:
            await self._release_speaker_after_command()

    def _note_motion(self) -> None:
        hook = getattr(self, "on_motion_command", None)
        if callable(hook):
            hook()

    def _note_basic(self, action: str) -> None:
        hook = getattr(self, "on_basic_control", None)
        if callable(hook):
            hook(action)

    async def basic_control(self, action: str) -> None:
        """action: start | stop | home | pause."""
        await self.quiet_speaker()
        try:
            self._note_basic(action)
            await self._request_json(
                "PUT",
                "/api/v2/robot/capabilities/BasicControlCapability",
                json={"action": action},
            )
        finally:
            await self._release_speaker_after_command()

    async def start_zone_cleanup(
        self,
        rectangles_cm: list[list[float]],
        *,
        iterations: int = 1,
    ) -> None:
        """Start ZoneCleaningCapability with axis-aligned rectangles in cm.

        Prefer one call with up to the vendor ``zoneCount.max`` (typically 5)
        so the firmware treats them as a single job and does not dock between
        zones. ``iterations`` is top-level (Valetudo ≥2023.03).
        """
        if not rectangles_cm:
            raise ValetudoApiError("zone clean needs at least one rectangle")
        zones: list[dict[str, Any]] = []
        for rect in rectangles_cm:
            if len(rect) != 4:
                raise ValetudoApiError(f"rectangle needs 4 values, got {rect}")
            x1, y1, x2, y2 = (float(v) for v in rect)
            zones.append(
                {
                    "points": {
                        "pA": {"x": x1, "y": y1},
                        "pB": {"x": x2, "y": y1},
                        "pC": {"x": x2, "y": y2},
                        "pD": {"x": x1, "y": y2},
                    },
                }
            )
        # Valetudo ZoneCleaningCapability enum is ``clean`` (not ``start``).
        # ``action: start`` returns 400 and the robot stays idle after approach.
        await self.quiet_speaker()
        try:
            self._note_motion()
            await self._request_json(
                "PUT",
                "/api/v2/robot/capabilities/ZoneCleaningCapability",
                json={
                    "action": "clean",
                    "iterations": max(1, int(iterations)),
                    "zones": zones,
                },
            )
        finally:
            await self._release_speaker_after_command()

    async def _request_json(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """HTTP JSON helper with short retries on transient Valetudo/Miio failures."""
        url = f"{self._base}{path}"
        last_message = ""
        attempts = MAX_REQUEST_ATTEMPTS
        for attempt in range(1, attempts + 1):
            try:
                async with self._session.request(
                    method,
                    url,
                    auth=self._auth,
                    timeout=self._timeout,
                    **kwargs,
                ) as response:
                    if response.status >= 400:
                        text = await response.text()
                        if (
                            attempt < attempts
                            and is_transient_http_error(response.status, text)
                        ):
                            last_message = (
                                f"{method} {path} -> {response.status}: {text[:200]}"
                            )
                            delay = RETRY_BACKOFFS_S[min(attempt - 1, len(RETRY_BACKOFFS_S) - 1)]
                            await asyncio.sleep(delay)
                            continue
                        raise ValetudoApiError(
                            f"{method} {path} -> {response.status}: {text[:200]}"
                        )
                    return await self._parse_response_json(response)
            except ValetudoApiError:
                raise
            except Exception as err:
                if not is_retryable_transport_error(err) and not isinstance(
                    err, ClientError
                ):
                    raise
                kind = "timed out" if isinstance(
                    err, (TimeoutError, asyncio.TimeoutError)
                ) else "failed"
                last_message = f"{method} {path} {kind}: {err}"
                if attempt >= attempts:
                    raise ValetudoApiError(
                        f"{last_message} (after {attempt} attempts)"
                    ) from err
                delay = RETRY_BACKOFFS_S[min(attempt - 1, len(RETRY_BACKOFFS_S) - 1)]
                await asyncio.sleep(delay)
        raise ValetudoApiError(
            f"{last_message or f'{method} {path} failed'} "
            f"(after {attempts} attempts)"
        )

    @staticmethod
    async def _parse_response_json(response: Any) -> dict[str, Any]:
        if response.content_length == 0 or response.status == 200 and response.content_type in {
            None,
            "",
            "text/plain",
            "text/html",
        }:
            # Valetudo often returns empty 200 for capability PUTs
            try:
                data = await response.json(content_type=None)
                return data if isinstance(data, dict) else {}
            except Exception:
                return {}
        if "json" in (response.content_type or ""):
            try:
                data = await response.json(content_type=None)
                return data if isinstance(data, dict) else {}
            except Exception:
                return {}
        try:
            data = await response.json(content_type=None)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
