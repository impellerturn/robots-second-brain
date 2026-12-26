"""Runtime state, matching and Valetudo calls for one config entry."""

from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_CONFIDENCE,
    ATTR_DX_CM,
    ATTR_DY_CM,
    ATTR_GOLDEN_UPDATED_AT,
    ATTR_HAS_GOLDEN,
    ATTR_HAS_PREVIOUS_GOLDEN,
    ATTR_NAVIGATION,
    ATTR_PREVIOUS_GOLDEN_STASHED_AT,
    ATTR_ROOM_COUNT,
    ATTR_SCAN,
    ATTR_SESSION_PHASE,
    ATTR_THETA_DEG,
    ATTR_VOICE_STATUS,
    ATTR_ZONE_COUNT,
    DEFAULT_DOCK_ACCEPT_NEAR_CM,
    DEFAULT_DOCK_HANDOFF_CM,
    DEFAULT_DOCK_SEARCH_OFFSET_CM,
    DEFAULT_DOCK_SEARCH_SNAP_CM,
    DEFAULT_FLOOR_HINT,
    CONF_ENABLE_EARLY_MATCH,
    CONF_GPU_MATCH_MODE,
    CONF_GPU_MATCH_URL,
    CONF_MIN_CONFIDENCE_EARLY,
    CONF_MIN_CONFIDENCE_POST,
    CONF_VALETUDO_HOST,
    CONF_VALETUDO_PASSWORD,
    CONF_VALETUDO_USERNAME,
    CONF_VACUUM_ENTITY,
    DEFAULT_ENABLE_EARLY_MATCH,
    DEFAULT_GPU_MATCH_MODE,
    DEFAULT_GPU_MATCH_URL,
    DEFAULT_LF_SIGMA_PX,
    DEFAULT_LIVE_MATCH_ENTITY,
    DEFAULT_PARTICLE_MAX_ROUNDS,
    DEFAULT_PARTICLE_N_MIN,
    DEFAULT_PARTICLE_N_PARTICLES,
    DEFAULT_PARTICLE_SCORE_MODE,
    EDITOR_AUTO_REMATCH,
    DEFAULT_DOCK_SNAP_MAX_CM,
    DEFAULT_GOTO_ARRIVAL_CM,
    DEFAULT_ROBOT_RADIUS_CM,
    DEFAULT_ROOM_CENTER_ARRIVAL_CM,
    DEFAULT_ZONE_CLEAN_BATCH_SIZE,
    DEFAULT_MIN_CONFIDENCE_EARLY,
    DEFAULT_MIN_CONFIDENCE_GOLDEN_UPDATE,
    DEFAULT_MIN_CONFIDENCE_POST,
    DEFAULT_NAVIGATE_BEFORE_CLEAN,
    DEFAULT_SCAN_MAX_SECONDS,
    DEFAULT_SESSION_DOCK_DISAGREE_CM,
    DEFAULT_SESSION_DOCKED_AWAY_CM,
    DEFAULT_USERNAME,
    DOMAIN,
    MATCH_LOCK_WAIT_S,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .addon_client import AddonClientError
from .gpu_match_client import transform_from_result, walls_payload
from .map_io import ValetudoMap, parse_map
from .button_attribution import ButtonAttribution
from .navigation import NoPathError
from .session_fsm import AssetSessionController, SessionTransitionError
from .nav_path_paint import (
    clear_nav_paths,
    ensure_nav_path_frames,
    sync_nav_path_from_progress,
)
from .navigation import NavigationController, PlannedRoute
from .previous_golden import (
    pack_previous_snapshot,
    unpack_rooms,
    validate_previous_snapshot,
)
from .scan_match import (
    ScanProgress,
    ScanUntilMatchAbort,
    ScanUntilMatchTimeout,
    run_scan_until_match,
)
from .shapes import point_in_polygon, transform_polygon
from .transform import MapTransform
from .valetudo_api import (
    ValetudoApi,
    ValetudoApiError,
    clear_robot_motion,
    is_onboard_zone_cleaning,
    is_returning_to_station,
    iter_zone_batches,
    robot_status_from_state,
)
from .voice_dock_helpers import (
    build_voice_status,
    dock_search_ring_cm,
    keep_points_near_floor,
    order_points_nearest_first,
    resolve_room_refs,
    rooms_from_mission_work,
    select_dock_goal_live_cm,
    should_native_dock_handoff,
)
from .zones import Room, rename_room_in_list, rooms_from_service_data

_LOGGER = logging.getLogger(__name__)


class MapMatcherCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Holds golden map, rooms, last transform and asset session FSM."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN)
        self.entry = entry
        self.vacuum_entity: str = entry.data[CONF_VACUUM_ENTITY]
        self._store = Store(hass, STORAGE_VERSION, f"{STORAGE_KEY}.{entry.entry_id}")
        self.golden_raw: dict[str, Any] | None = None
        self.golden_updated_at: datetime | None = None
        self.rooms: list[Room] = []
        self.transform: MapTransform | None = None
        self.session = AssetSessionController(asset_id=entry.entry_id)
        self.last_match_at: datetime | None = None
        # One-slot backup of the golden dataset displaced by the last update (F18).
        self.previous_golden: dict[str, Any] | None = None
        # Set by ha_setup after Addon health check (F43 mandatory).
        self.addon_client: Any | None = None
        self.addon_ready: bool = False
        self._api = ValetudoApi(
            async_get_clientsession(hass),
            entry.data[CONF_VALETUDO_HOST],
            entry.data.get(CONF_VALETUDO_USERNAME, DEFAULT_USERNAME),
            entry.data.get(CONF_VALETUDO_PASSWORD, ""),
        )
        self.navigation = NavigationController(
            self._api,
            arrival_cm=DEFAULT_GOTO_ARRIVAL_CM,
            robot_radius_cm=DEFAULT_ROBOT_RADIUS_CM,
        )
        # Scan and dock share this. When the addon is up, A* runs there.
        self.navigation.plan_route_async = self._async_plan_route  # type: ignore[attr-defined]
        self._nav_task: asyncio.Task | None = None
        self._scan_task: asyncio.Task | None = None
        self._op_lock = asyncio.Lock()
        # Serializes start/retarget of GoTo chains (F13-G04): cancel old → clear → plan → start.
        self._nav_start_lock = asyncio.Lock()
        # Serializes GPU/CPU match work: never start a second match while one runs.
        self._match_lock = asyncio.Lock()
        self.last_nav_path_cm: list[list[float]] = []
        self.last_nav_path_golden_cm: list[list[float]] = []
        self.last_nav_goal_cm: list[float] | None = None
        self.last_nav_goal_golden_cm: list[float] | None = None
        self.last_nav_strategy: str | None = None
        self.scan_progress = ScanProgress()
        # Live-map nonce that ``self.transform`` was computed against.
        # When Valetudo grows/shifts the session map the nonce changes and a
        # stale identity/100% confidence must not be reused.
        self._matched_live_nonce: str | None = None
        # Editor Live-Matching rematch must not block get_editor (card poll).
        self._editor_rematch_task: asyncio.Task[None] | None = None
        # Nesting counter: while >0, Live-Matching must not rematch (mission /
        # Approach / clean own the robot — nonce churn must not steal the GPU).
        self._ops_hold_depth: int = 0
        # User pause from the card (F34): robot paused, loops must not treat
        # Valetudo ``paused`` as arrival / zone-done.
        self._action_paused: bool = False
        self.buttons = ButtonAttribution()
        self._api.on_basic_control = self.buttons.note_self_command  # type: ignore[attr-defined]
        self._api.on_motion_command = self.buttons.note_motion  # type: ignore[attr-defined]
        self.navigation.pause_gate = lambda: self._action_paused
        self.navigation.stall_frozen = self.buttons.mark_open
        self.navigation.status_observer = self._observe_nav_buttons
        self.navigation.on_activity_start = self.buttons.begin_activity
        # User pressed „Aktuelle Aktion abbrechen“. Stays set until the next
        # explicit user command so a mission/clean loop cannot start the next leg.
        self._user_stop: bool = False

    @staticmethod
    def _map_nonce(raw: dict[str, Any] | None) -> str | None:
        if not isinstance(raw, dict):
            return None
        meta = raw.get("metaData") or {}
        nonce = meta.get("nonce")
        return str(nonce) if nonce is not None else None

    @property
    def zones(self) -> list[Room]:
        """Alias used by older call sites."""
        return self.rooms

    @property
    def min_confidence_post(self) -> float:
        return float(
            self.entry.options.get(CONF_MIN_CONFIDENCE_POST, DEFAULT_MIN_CONFIDENCE_POST)
        )

    @property
    def min_confidence_early(self) -> float:
        return float(
            self.entry.options.get(CONF_MIN_CONFIDENCE_EARLY, DEFAULT_MIN_CONFIDENCE_EARLY)
        )

    @property
    def enable_early_match(self) -> bool:
        return bool(
            self.entry.options.get(CONF_ENABLE_EARLY_MATCH, DEFAULT_ENABLE_EARLY_MATCH)
        )

    @property
    def gpu_match_url(self) -> str:
        """Base URL for the remote GPU matcher; empty string disables it."""
        raw = self.entry.options.get(CONF_GPU_MATCH_URL, DEFAULT_GPU_MATCH_URL)
        if raw is None:
            return DEFAULT_GPU_MATCH_URL
        return str(raw).strip()

    @property
    def gpu_match_mode(self) -> str:
        """``particle`` (F27) or ``grid`` (F26 cardinal sweep)."""
        raw = self.entry.options.get(CONF_GPU_MATCH_MODE, DEFAULT_GPU_MATCH_MODE)
        mode = str(raw or DEFAULT_GPU_MATCH_MODE).strip().lower()
        return mode if mode in ("particle", "grid") else DEFAULT_GPU_MATCH_MODE

    @property
    def live_match_entity(self) -> str:
        """input_boolean that arms editor auto-rematch (dashboard tile)."""
        return DEFAULT_LIVE_MATCH_ENTITY

    @property
    def editor_auto_rematch_enabled(self) -> bool:
        """True when the Live-Matching helper is on (else legacy constant)."""
        state = self.hass.states.get(self.live_match_entity)
        if state is not None:
            return state.state == "on"
        return bool(EDITOR_AUTO_REMATCH)

    async def _async_match_maps(
        self,
        golden: ValetudoMap,
        live: ValetudoMap,
        *,
        editor_light: bool = False,
    ) -> MapTransform:
        """Match via the brain (CUDA preferred there; CPU path is slow).

        Only one match runs at a time (``_match_lock``). Waiters give up after
        ``MATCH_LOCK_WAIT_S`` so a stuck match cannot block the UI forever.
        Particle defaults match prod bench (~3 s at N=800, σ=1.0).
        ``editor_light`` is accepted for call-site compatibility; the brain owns
        timeouts — HA does not fall back to a local CPU matcher.
        """
        try:
            await asyncio.wait_for(
                self._match_lock.acquire(), timeout=MATCH_LOCK_WAIT_S
            )
        except TimeoutError as err:
            raise ValetudoApiError(
                f"Match already running longer than {MATCH_LOCK_WAIT_S:.0f}s — "
                "refusing to start another (GPU busy or stuck)"
            ) from err
        try:
            return await self._async_match_maps_locked(
                golden, live, editor_light=editor_light
            )
        finally:
            self._match_lock.release()

    async def _async_match_maps_locked(
        self,
        golden: ValetudoMap,
        live: ValetudoMap,
        *,
        editor_light: bool = False,
    ) -> MapTransform:
        """Match only via the brain container (CUDA preferred there; CPU is slow)."""
        del editor_light  # Brain owns timeouts; HA does not call a separate GPU URL.
        if not self._brain_ready():
            raise ValetudoApiError(
                "Brain required — RobotsSecondBrain will not start without a reachable brain."
            )
        mode = self.gpu_match_mode
        body: dict[str, Any] = {
            "golden": golden.raw,
            "live": live.raw,
            "mode": mode,
        }
        if mode == "particle":
            body.update(
                {
                    "n_particles": DEFAULT_PARTICLE_N_PARTICLES,
                    "n_min": DEFAULT_PARTICLE_N_MIN,
                    "max_rounds": DEFAULT_PARTICLE_MAX_ROUNDS,
                    "score_mode": DEFAULT_PARTICLE_SCORE_MODE,
                    "lf_sigma_px": DEFAULT_LF_SIGMA_PX,
                }
            )
        data = await self.addon_client.compute("match", body)
        if not data.get("ok", False):
            raise ValetudoApiError(str(data.get("error") or "brain match failed"))
        saved = data["transform"]
        return MapTransform(
            dx_cm=float(saved["dx_cm"]),
            dy_cm=float(saved["dy_cm"]),
            theta_rad=float(saved["theta_rad"]),
            confidence=float(saved["confidence"]),
        )

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.golden_raw = data.get("golden_map")
        if data.get("golden_updated_at"):
            self.golden_updated_at = dt_util.parse_datetime(str(data["golden_updated_at"]))
        # Prefer "rooms"; fall back to legacy "zones"
        raw_rooms = data.get("rooms")
        if raw_rooms is None:
            raw_rooms = data.get("zones") or []
        self.rooms = [Room.from_storage(item) for item in raw_rooms]
        # Prefer per-asset transform bucket; fall back to legacy top-level key.
        asset_bucket = ((data.get("assets") or {}).get(self.vacuum_entity)) or {}
        saved = asset_bucket.get("transform") or data.get("transform")
        if saved:
            self.transform = MapTransform(
                dx_cm=float(saved["dx_cm"]),
                dy_cm=float(saved["dy_cm"]),
                theta_rad=float(saved["theta_rad"]),
                confidence=float(saved["confidence"]),
            )
        # Prefer the nonce recorded at match time; fall back to golden nonce
        # (valid right after a golden save that stored identity).
        nonce_saved = asset_bucket.get("matched_live_nonce", data.get("matched_live_nonce"))
        self._matched_live_nonce = (
            str(nonce_saved)
            if nonce_saved is not None
            else self._map_nonce(self.golden_raw)
        )
        sess = data.get("session_fsm")
        if isinstance(sess, dict) and sess.get("asset_id"):
            try:
                self.session = AssetSessionController.from_snapshot(sess)
            except Exception:  # noqa: BLE001
                _LOGGER.warning("Ignoring corrupt session_fsm snapshot")
                self.session = AssetSessionController(asset_id=self.entry.entry_id)
        else:
            self.session = AssetSessionController(asset_id=self.entry.entry_id)
        # Heal sticky busy phases after core restart (F36-G09).
        try:
            robot_status = "idle"
            task_alive = bool(
                (self._nav_task and not self._nav_task.done())
                or (self._scan_task and not self._scan_task.done())
                or self.navigation.busy
            )
            self.session.reconcile(
                robot_status=robot_status, task_alive=task_alive
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("session reconcile skipped", exc_info=True)
        prev = data.get("previous_golden")
        if prev is None:
            self.previous_golden = None
        else:
            try:
                self.previous_golden = validate_previous_snapshot(prev)
            except ValueError:
                _LOGGER.warning("Ignoring corrupt previous_golden snapshot in storage")
                self.previous_golden = None
        self.async_set_updated_data(self._snapshot())

    async def async_save(self) -> None:
        transform_dict = self.transform.to_dict() if self.transform else None
        payload: dict[str, Any] = {
            "golden_map": self.golden_raw,
            "golden_updated_at": (
                self.golden_updated_at.isoformat() if self.golden_updated_at else None
            ),
            "rooms": [room.to_storage() for room in self.rooms],
            # Keep legacy key in sync for older tooling
            "zones": [room.to_storage() for room in self.rooms],
            "session_fsm": self.session.to_snapshot(),
            # Legacy top-level transform (still written for older readers).
            "transform": transform_dict,
            "matched_live_nonce": self._matched_live_nonce,
            # Explicit per-robot-asset bucket (F19): never share across vacuums.
            "assets": {
                self.vacuum_entity: {
                    "vacuum_entity": self.vacuum_entity,
                    "transform": transform_dict,
                    "matched_live_nonce": self._matched_live_nonce,
                    "dx_cm": transform_dict["dx_cm"] if transform_dict else None,
                    "dy_cm": transform_dict["dy_cm"] if transform_dict else None,
                    "theta_deg": transform_dict["theta_deg"] if transform_dict else None,
                    "confidence": transform_dict["confidence"] if transform_dict else None,
                }
            },
            "previous_golden": self.previous_golden,
        }
        await self._store.async_save(payload)

    def _snapshot(self) -> dict[str, Any]:
        transform = self.transform
        count = len(self.rooms)
        prev = self.previous_golden
        voice = self._voice_status_payload()
        return {
            ATTR_HAS_GOLDEN: self.golden_raw is not None,
            ATTR_HAS_PREVIOUS_GOLDEN: prev is not None,
            ATTR_PREVIOUS_GOLDEN_STASHED_AT: (
                None if prev is None else prev.get("stashed_at")
            ),
            ATTR_GOLDEN_UPDATED_AT: (
                self.golden_updated_at.isoformat() if self.golden_updated_at else None
            ),
            ATTR_ROOM_COUNT: count,
            ATTR_ZONE_COUNT: count,
            ATTR_SESSION_PHASE: self.session.phase,
            "session_view": self.session.session_view(),
            ATTR_CONFIDENCE: transform.confidence if transform else None,
            ATTR_DX_CM: transform.dx_cm if transform else None,
            ATTR_DY_CM: transform.dy_cm if transform else None,
            ATTR_THETA_DEG: transform.theta_deg if transform else None,
            "min_confidence_post": self.min_confidence_post,
            "last_match_at": self.last_match_at.isoformat() if self.last_match_at else None,
            "vacuum_entity": self.vacuum_entity,
            "room_names": [room.name for room in self.rooms],
            ATTR_NAVIGATION: self.navigation.progress.to_dict(),
            ATTR_SCAN: self.scan_progress.to_dict(),
            "last_nav_path_cm": self.last_nav_path_cm,
            "last_nav_path_golden_cm": self.last_nav_path_golden_cm,
            "last_nav_goal_cm": self.last_nav_goal_cm,
            "last_nav_goal_golden_cm": self.last_nav_goal_golden_cm,
            "last_nav_strategy": self.last_nav_strategy,
            "match_in_progress": self._match_lock.locked(),
            "action_paused": self._action_paused,
            ATTR_VOICE_STATUS: voice.get("voice_status"),
            "voice_status_attrs": voice,
        }

    def _voice_status_payload(self) -> dict[str, Any]:
        """Build Assist-friendly spoken status (sync; no Valetudo round-trip)."""
        session_view = self.session.session_view()
        robot_state = ""
        battery: float | None = None
        vac = self.hass.states.get(self.vacuum_entity) if self.hass else None
        if vac is not None:
            robot_state = str(vac.state or "").strip().lower()
            raw_batt = vac.attributes.get("battery_level")
            if raw_batt is None:
                raw_batt = vac.attributes.get("battery")
            try:
                battery = float(raw_batt) if raw_batt is not None else None
            except (TypeError, ValueError):
                battery = None
        if battery is None and self.session.facts.battery_level is not None:
            battery = float(self.session.facts.battery_level)

        mission_name: str | None = None
        mission_status: str | None = None
        rooms_done: list[str] = []
        rooms_open: list[str] = []
        rooms_failed: list[str] = []
        label_by_id = {r.name: (r.label or r.name) for r in self.rooms}
        try:
            from .const import DATA_MISSIONS

            manager = self.hass.data.get(DATA_MISSIONS) if self.hass else None
            view = manager.mission_view() if manager is not None else None
            if isinstance(view, dict) and view:
                mission_name = str(view.get("mission_name") or "").strip() or None
                mission_status = str(view.get("phase") or view.get("headline") or "") or None
                rooms_done, rooms_open, rooms_failed = rooms_from_mission_work(
                    view.get("work"),
                    label_by_id=label_by_id,
                )
        except Exception as err:  # noqa: BLE001 — voice must not break snapshot
            _LOGGER.debug("voice_status mission overview skipped: %s", err)

        floor_hint = str(
            self.entry.options.get("floor_hint", DEFAULT_FLOOR_HINT)
            if self.entry
            else DEFAULT_FLOOR_HINT
        )
        return build_voice_status(
            floor_hint=floor_hint or DEFAULT_FLOOR_HINT,
            robot_state=robot_state,
            session_phase=str(session_view.get("phase") or self.session.phase or ""),
            session_label=str(session_view.get("headline") or ""),
            mission_name=mission_name,
            mission_status=mission_status,
            rooms_done=rooms_done,
            rooms_open=rooms_open,
            rooms_failed=rooms_failed,
            battery_percent=battery,
            last_error=str(self.session.last_error or "").strip() or None,
        )

    def _publish(self) -> None:
        self.async_set_updated_data(self._snapshot())

    @property
    def min_confidence_golden_update(self) -> float:
        return float(
            self.entry.options.get(
                CONF_MIN_CONFIDENCE_POST, DEFAULT_MIN_CONFIDENCE_GOLDEN_UPDATE
            )
        )

    async def async_save_golden_map(self, *, keep_rooms: bool = True) -> MapTransform:
        """Fetch current map and set/replace the golden reference atomically.

        First save: store map as golden (no prior assets to migrate).
        Update: match old golden → new map, transform rooms/assets into the new
        frame, then commit storage+memory only if match confidence is high enough.
        On any abort/error the previous golden data remains in effect.
        """
        live_raw = await self._api.get_map()
        now = dt_util.utcnow()
        now_iso = now.isoformat()

        # Snapshot of the dataset we are about to displace (F18). First save
        # leaves previous_golden unchanged (usually None).
        stashed_previous = self.previous_golden

        if self.golden_raw is None:
            new_rooms: list[Room] = [] if not keep_rooms else list(self.rooms)
            new_nav_golden: list[list[float]] = []
            old_to_new: MapTransform | None = None
            cleaned_raw = live_raw
        else:
            # Match + fuse run in the addon. HA only waits for the answer.
            try:
                if not self._brain_ready():
                    raise ValetudoApiError(
                        "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
                    )
                data = await self.addon_client.compute(
                    "golden_rollover",
                    {
                        "old_golden": self.golden_raw,
                        "new_golden": live_raw,
                        "rooms": [room.to_storage() for room in self.rooms],
                        "nav_path_golden_cm": list(self.last_nav_path_golden_cm or []),
                        "keep_rooms": keep_rooms,
                        "min_confidence": self.min_confidence_golden_update,
                    },
                )
                if not data.get("ok", False):
                    raise ValetudoApiError(
                        str(data.get("error") or "golden update aborted")
                    )
                saved = data["transform"]
                old_to_new = MapTransform(
                    dx_cm=float(saved["dx_cm"]),
                    dy_cm=float(saved["dy_cm"]),
                    theta_rad=float(saved["theta_rad"]),
                    confidence=float(saved["confidence"]),
                )
                new_rooms = [Room.from_storage(item) for item in data.get("rooms") or []]
                new_nav_golden = data.get("nav_path_golden_cm") or []
                cleaned_raw = data.get("cleaned_raw")
            except ValetudoApiError:
                raise
            except Exception as err:
                raise ValetudoApiError(
                    f"Golden update preparation failed; keeping previous data: {err}"
                ) from err
            stashed_previous = pack_previous_snapshot(
                golden_raw=self.golden_raw,
                golden_updated_at=(
                    self.golden_updated_at.isoformat() if self.golden_updated_at else None
                ),
                rooms=self.rooms,
                nav_path_golden_cm=self.last_nav_path_golden_cm,
                transform=self.transform.to_dict() if self.transform else None,
                matched_live_nonce=self._matched_live_nonce,
                stashed_at=now_iso,
            )

        # After commit the stored golden *is* the cleaned live map, so the
        # live→golden transform is identity — but only for this live nonce.
        if not self._brain_ready():
            raise ValetudoApiError(
                "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
            )
        data = await self.addon_client.compute(
            "match",
            {"golden": cleaned_raw, "live": cleaned_raw},
        )
        if not data.get("ok", False):
            raise ValetudoApiError(str(data.get("error") or "addon identity match failed"))
        saved = data["transform"]
        identity = MapTransform(
            dx_cm=float(saved["dx_cm"]),
            dy_cm=float(saved["dy_cm"]),
            theta_rad=float(saved["theta_rad"]),
            confidence=float(saved["confidence"]),
        )
        live_nonce = self._map_nonce(live_raw)

        payload: dict[str, Any] = {
            "golden_map": cleaned_raw,
            "golden_updated_at": now_iso,
            "rooms": [room.to_storage() for room in new_rooms],
            "zones": [room.to_storage() for room in new_rooms],
            "transform": identity.to_dict(),
            "matched_live_nonce": live_nonce,
            "previous_golden": stashed_previous,
            "golden_rollover": (
                None
                if old_to_new is None
                else {
                    "old_to_new": old_to_new.to_dict(),
                    "keep_rooms": keep_rooms,
                }
            ),
        }

        # Disk first (HA Store is replace-style). Only then commit memory.
        try:
            await self._store.async_save(payload)
        except Exception as err:
            # Memory still on old golden; disk should remain old if write failed.
            raise ValetudoApiError(
                f"Golden update storage write failed; keeping previous data: {err}"
            ) from err

        self.golden_raw = cleaned_raw
        self.golden_updated_at = now
        self.rooms = new_rooms
        self.last_nav_path_golden_cm = new_nav_golden
        self.last_nav_path_cm = []
        self.transform = identity
        self._matched_live_nonce = live_nonce
        self.previous_golden = stashed_previous
        self.last_match_at = now
        self._session_apply("match_ok", confidence=float(identity.confidence))
        # Persist session_fsm (first write was golden-only for atomic map swap).
        await self.async_save()
        self._publish()
        _LOGGER.info(
            "Golden map committed for %s (update=%s keep_rooms=%s rooms=%s "
            "rollover_conf=%s has_previous=%s)",
            self.vacuum_entity,
            old_to_new is not None,
            keep_rooms,
            len(self.rooms),
            None if old_to_new is None else round(old_to_new.confidence, 3),
            stashed_previous is not None,
        )
        return identity

    async def async_revert_golden_map(self) -> None:
        """Restore the previous golden snapshot; current golden becomes the new previous.

        Swap semantics so the user can undo a mistaken revert. After revert the
        live transform/nonce are cleared so the next match is against the restored
        golden (F18).
        """
        if self.previous_golden is None:
            raise ValetudoApiError(
                "No previous golden map to revert to. Update the golden map once first."
            )
        try:
            previous = validate_previous_snapshot(self.previous_golden)
        except ValueError as err:
            raise ValetudoApiError(f"Corrupt previous golden snapshot: {err}") from err
        if self.golden_raw is None:
            raise ValetudoApiError("Current golden map missing; cannot swap with previous.")

        now = dt_util.utcnow()
        now_iso = now.isoformat()
        current_as_previous = pack_previous_snapshot(
            golden_raw=self.golden_raw,
            golden_updated_at=(
                self.golden_updated_at.isoformat() if self.golden_updated_at else None
            ),
            rooms=self.rooms,
            nav_path_golden_cm=self.last_nav_path_golden_cm,
            transform=self.transform.to_dict() if self.transform else None,
            matched_live_nonce=self._matched_live_nonce,
            stashed_at=now_iso,
        )
        restored_rooms = unpack_rooms(previous)
        restored_nav = list(previous.get("last_nav_path_golden_cm") or [])
        restored_updated = previous.get("golden_updated_at")
        restored_at = (
            dt_util.parse_datetime(str(restored_updated)) if restored_updated else now
        )

        payload: dict[str, Any] = {
            "golden_map": previous["golden_map"],
            "golden_updated_at": (
                restored_at.isoformat() if restored_at else now_iso
            ),
            "rooms": [room.to_storage() for room in restored_rooms],
            "zones": [room.to_storage() for room in restored_rooms],
            "transform": None,
            "matched_live_nonce": None,
            "previous_golden": current_as_previous,
        }

        try:
            await self._store.async_save(payload)
        except Exception as err:
            raise ValetudoApiError(
                f"Golden revert storage write failed; keeping current data: {err}"
            ) from err

        self.golden_raw = previous["golden_map"]
        self.golden_updated_at = restored_at
        self.rooms = restored_rooms
        self.last_nav_path_golden_cm = restored_nav
        self.last_nav_path_cm = []
        self.last_nav_goal_cm = None
        self.last_nav_goal_golden_cm = None
        self.transform = None
        self._matched_live_nonce = None
        self.previous_golden = current_as_previous
        self.last_match_at = None
        self.session = AssetSessionController(asset_id=self.entry.entry_id)
        await self.async_save()
        self._publish()
        _LOGGER.info(
            "Golden map reverted for %s (rooms=%s)",
            self.vacuum_entity,
            len(self.rooms),
        )

    async def async_fetch_live_map(self) -> ValetudoMap:
        return parse_map(await self._api.get_map())

    async def async_match(self) -> MapTransform:
        if not self.golden_raw:
            raise ValetudoApiError("No golden map stored. Call save_golden_map first.")
        async with self._op_lock:
            live_raw = await self._api.get_map()
            live = parse_map(live_raw)
            golden = parse_map(self.golden_raw)
            transform = await self._async_match_maps(golden, live)
            self.transform = transform
            self._matched_live_nonce = self._map_nonce(live_raw)
            self.last_match_at = dt_util.utcnow()
            if self.navigation.busy:
                self.navigation.update_planning_transform(transform)
            if transform.confidence >= self.min_confidence_post:
                self._session_apply("match_ok", confidence=float(transform.confidence))
            else:
                self._session_apply("match_weak", confidence=float(transform.confidence))
            await self.async_save()
            self._publish()
            return transform

    async def async_set_rooms(self, rooms: list[dict[str, Any]]) -> None:
        """Replace all room definitions."""
        self.rooms = rooms_from_service_data(rooms)
        await self.async_save()
        self._publish()

    async def async_upsert_room(self, room_data: dict[str, Any]) -> None:
        """Insert or replace a single room by name."""
        room = rooms_from_service_data([room_data])[0]
        self.rooms = [r for r in self.rooms if r.name != room.name] + [room]
        self.rooms.sort(key=lambda r: r.name)
        await self.async_save()
        self._publish()

    async def async_rename_room(
        self,
        old_name: str,
        *,
        new_name: str | None = None,
        new_label: str | None = None,
    ) -> Room:
        """Rename room id and/or display label; geometry stays unchanged."""
        try:
            self.rooms, updated = rename_room_in_list(
                self.rooms,
                old_name,
                new_name=new_name,
                new_label=new_label,
            )
        except KeyError as err:
            raise ValetudoApiError(f"Unknown room: {err.args[0]}") from err
        except LookupError as err:
            raise ValetudoApiError(f"Room id already exists: {err.args[0]}") from err
        await self.async_save()
        self._publish()
        return updated

    async def async_remove_room(self, name: str) -> None:
        before = len(self.rooms)
        self.rooms = [r for r in self.rooms if r.name != name]
        if len(self.rooms) == before:
            raise ValetudoApiError(f"Unknown room: {name}")
        await self.async_save()
        self._publish()

    # Backwards-compatible wrappers
    async def async_set_zones(self, zones: list[dict[str, Any]]) -> None:
        await self.async_set_rooms(zones)

    def _resolve_rooms(self, names: list[str] | None) -> list[Room]:
        """Resolve by room id or display label (casefold). Floor aliases stay HA-side."""
        found, missing = resolve_room_refs(self.rooms, names)
        if missing:
            raise ValetudoApiError(f"Unknown rooms: {', '.join(sorted(missing))}")
        return list(found)

    async def _live_nonce_stale(self) -> bool:
        """True when Valetudo's session map no longer matches the stored transform."""
        if self.transform is None:
            return True
        try:
            live_raw = await self._api.get_map()
        except ValetudoApiError:
            return False
        nonce = self._map_nonce(live_raw)
        if nonce is None or self._matched_live_nonce is None:
            return False
        return nonce != self._matched_live_nonce

    async def _async_clear_match_state(self, *, reason: str) -> None:
        """Drop a stale live↔golden transform so the next drive cannot reuse it (F47)."""
        _LOGGER.info("Clearing match state (%s)", reason)
        self.transform = None
        self._matched_live_nonce = None
        self.last_match_at = None
        self.navigation.update_planning_transform(None)
        try:
            self._session_apply("match_weak", confidence=0.0)
        except Exception:  # noqa: BLE001 — session best-effort
            pass
        await self.async_save()
        self._publish()

    async def _async_session_integrity(
        self, transform: MapTransform | None
    ) -> dict[str, Any]:
        """Ask the addon whether dock/pose still agree with the stored match (F47)."""
        live_raw = await self._api.get_map()
        state = await self._api.get_state()
        status_value, status_flag = robot_status_from_state(state)
        body: dict[str, Any] = {
            "live": live_raw,
            "status_value": status_value,
            "status_flag": status_flag,
            "docked_away_cm": DEFAULT_SESSION_DOCKED_AWAY_CM,
            "dock_disagree_cm": DEFAULT_SESSION_DOCK_DISAGREE_CM,
        }
        if self.golden_raw is not None:
            body["golden"] = self.golden_raw
        if transform is not None:
            body["transform"] = transform.to_dict()
        try:
            return await self._async_addon_compute("session_integrity", body)
        except ValetudoApiError:
            # Without the addon brain we cannot soft-fail closed; treat as ok so
            # callers still require a fresh rematch confidence gate.
            _LOGGER.debug("session_integrity compute unavailable", exc_info=True)
            return {"ok": True, "integrity_ok": True, "reason": "ok"}

    async def _ensure_match(self, *, scan_if_needed: bool = False) -> MapTransform:
        """Return a transform at/above ``min_confidence_post``.

        With ``scan_if_needed=True`` (mission slice): always rematch once, run
        F47 session integrity, and on fail or weak confidence clear the stale
        transform and use existing F11 ``async_scan_until_matchable``.

        Without scan: if confidence is already good enough, reuse it immediately
        — even when the live map nonce changed (F08). Weak matches rematch once;
        auto-scan stays off unless ``scan_if_needed=True``.
        """
        if scan_if_needed:
            transform = await self.async_match()
            integrity = await self._async_session_integrity(transform)
            integrity_ok = bool(integrity.get("integrity_ok", True))
            reason = str(integrity.get("reason") or "ok")
            weak = transform.confidence < self.min_confidence_post
            if integrity_ok and not weak:
                return transform
            fail_reason = (
                reason
                if not integrity_ok
                else "weak_after_forced_rematch"
            )
            _LOGGER.info(
                "Session integrity/rematch failed (%s, conf=%.0f%% < %.0f%%) — "
                "clearing transform and starting F11 scan",
                fail_reason,
                transform.confidence * 100.0,
                self.min_confidence_post * 100.0,
            )
            await self._async_clear_match_state(reason=fail_reason)
            return await self.async_scan_until_matchable()

        transform = self.transform
        if (
            transform is not None
            and transform.confidence >= self.min_confidence_post
        ):
            if await self._live_nonce_stale():
                _LOGGER.info(
                    "Reusing match %.0f%% for approach/clean despite live map "
                    "nonce change (threshold %.0f%%) — Live-Matching rematches "
                    "in the background",
                    transform.confidence * 100.0,
                    self.min_confidence_post * 100.0,
                )
            return transform

        # No usable match yet — rematch once (nonce change or missing/weak).
        transform = await self.async_match()
        if transform.confidence >= self.min_confidence_post:
            return transform
        raise ValetudoApiError(
            f"Match confidence {transform.confidence:.2f} below threshold "
            f"{self.min_confidence_post:.2f} — start scan_until_matchable "
            "explicitly if you want hybrid exploration"
        )

    async def _async_stop_navigation_only(
        self, *, clear_motion: bool = True
    ) -> None:
        """Cancel an in-flight GoTo chain without touching scan workflow.

        With ``clear_motion`` (default), also clears leftover Valetudo motion so
        a retarget/new route is not fighting the previous GoTo target (F13-G04).
        """
        if self._nav_task and not self._nav_task.done():
            self._nav_task.cancel()
            try:
                await self._nav_task
            except asyncio.CancelledError:
                pass
        self._nav_task = None
        await self.navigation.cancel(hold=False)
        if not clear_motion:
            return
        await clear_robot_motion(
            self._api,
            timeout=6.0,
            poll_s=0.25,
            reason="nav stop/retarget",
            only_returning=False,
        )
        try:
            await self._api.basic_control("stop")
        except ValetudoApiError:
            _LOGGER.debug("post-retarget stop failed", exc_info=True)

    def _sync_nav_path_from_progress(self, data: dict[str, Any]) -> None:
        """Keep editor path paint in sync when live re-routing updates path_cm (F14)."""
        sync_nav_path_from_progress(self, data)

    def _clear_nav_paths(self) -> None:
        clear_nav_paths(self)
        self.last_nav_strategy = None

    def _ensure_nav_path_frames(self) -> None:
        ensure_nav_path_frames(self)

    def _session_apply(self, event: str, **payload: Any) -> None:
        """Best-effort session FSM event; never break the robot path."""
        try:
            self.session.apply(event, **payload)
        except SessionTransitionError as err:
            _LOGGER.debug("session FSM ignored %s: %s", event, err.reason)
        # Terminal fail/cancel must not leave the card looking like a user pause.
        if event in {"fail", "cancelled_done", "clear_error"}:
            self._action_paused = False

    def _abort_missions_for_this_asset(self) -> None:
        """Cancel mission runners for this vacuum without waiting on them.

        Waiting would deadlock when cancel is invoked from inside the mission
        task itself. The stop flag blocks any command the runner still reaches.
        """
        from .const import DATA_MISSIONS

        manager = self.hass.data.get(DATA_MISSIONS) if self.hass else None
        if manager is None or not hasattr(manager, "settle_cancelled_mission"):
            return
        entry_id = self.entry.entry_id
        missions = list(getattr(manager, "missions", {}).values())
        for mission in missions:
            if getattr(mission, "status", None) != "running":
                continue
            involved = getattr(mission, "primary_entry_id", None) == entry_id
            if not involved:
                for item in getattr(mission, "assignment", None) or []:
                    if str(item.get("asset_entry_id") or "") == entry_id:
                        involved = True
                        break
            if involved:
                manager.settle_cancelled_mission(mission)

    def _classify_button(
        self,
        value: str,
        flag: str,
        *,
        activity_open: bool,
        expect_robot_dock: bool = False,
    ) -> str:
        """Apply a button verdict to the pause/stop latches. No extra command."""
        verdict = self.buttons.observe(
            value,
            flag,
            activity_open=activity_open,
            expect_robot_dock=expect_robot_dock,
        )
        if verdict == "user_pause":
            self._action_paused = True
            self._session_apply("pause")
        elif verdict == "user_resume":
            self._action_paused = False
            self._session_apply("resume")
        elif verdict == "user_home":
            self._user_stop = True
            self.navigation.hold_motion()
            self._session_apply("cancel")
        return verdict

    def _observe_nav_buttons(self, value: str, flag: str) -> str:
        return self._classify_button(
            value, flag, activity_open=True, expect_robot_dock=False
        )

    async def _mute_robot_announcement(self) -> None:
        mute = getattr(self._api, "mute_through_announcement", None)
        if callable(mute):
            await mute()

    async def async_wait_if_user_paused(self) -> None:
        """Hold the mission/clean runner while the user pause is set.

        Cancel during that pause ends the wait by cancelling the runner.
        """
        while self._action_paused and not self._user_stop:
            await asyncio.sleep(0.25)
        if self._user_stop:
            raise asyncio.CancelledError

    async def async_cancel_navigation(self, *, from_mission: bool = False) -> None:
        # Latch first, before any await, so an in-flight loop cannot send the
        # next GoTo or zone while we are still stopping the previous one.
        self._user_stop = True
        self.navigation.hold_motion()
        if not from_mission:
            self._abort_missions_for_this_asset()
        self._session_apply("cancel")
        # Immediate stop + cancel GoTo loop (navigation.cancel stops first).
        await self._async_stop_navigation_only()
        if self._scan_task and not self._scan_task.done():
            self._scan_task.cancel()
            try:
                await self._scan_task
            except asyncio.CancelledError:
                pass
        self.scan_progress.status = "cancelled"
        self.scan_progress.message = "Scan/navigation cancelled"
        self._clear_nav_paths()
        self._action_paused = False
        # V1 often keeps ``going`` toward the last GoTo / ``returning`` after one
        # stop — escalate stop→pause until really idle/paused (F39).
        await clear_robot_motion(
            self._api,
            timeout=20.0,
            reason="user cancel",
            only_returning=False,
        )
        try:
            await self._api.basic_control("stop")
        except ValetudoApiError:
            _LOGGER.debug("stop after cancel failed", exc_info=True)
        self._session_apply("cancelled_done")
        await self.async_save()
        self._publish()

    async def async_return_to_dock(self) -> None:
        """Lead the robot around the dock until Valetudo sees it (F38).

        This is a new user command, so a previous cancel latch is cleared.

        1. Resolve dock pose (live charger, else golden via match).
        2. If live charger already within 2 m → native ``home``.
        3. Else visit up to four free-space points 40 cm around the dock
           (nearest first). Mid-route, hand off to ``home`` once a live
           charger appears within 2 m.
        4. If all search points are done and still no live dock → session fail
           (no further wandering, no blind ``home``).
        """
        self._user_stop = False
        self._action_paused = False
        self.navigation.release_motion()
        self.push_ops_hold()
        try:
            await self._async_return_to_dock_inner()
        finally:
            self.pop_ops_hold()

    async def _async_native_home_if_live_dock(
        self, *, reason: str
    ) -> tuple[bool, float | None]:
        """Send ``home`` only when live map has a charger within handoff range."""
        try:
            raw = await self._api.get_map()
        except ValetudoApiError:
            return False, None
        live = parse_map(raw)
        ready, dist = should_native_dock_handoff(
            robot_cm=live.robot_cm,
            live_charger_cm=live.charger_cm,
            live_chargers_cm=live.chargers_cm,
            within_cm=DEFAULT_DOCK_HANDOFF_CM,
        )
        if not ready:
            return False, dist
        _LOGGER.info(
            "return_to_dock: %s — live dock at %.0f cm, native home",
            reason,
            dist if dist is not None else -1.0,
        )
        await self._async_stop_navigation_only()
        await self._api.basic_control("home")
        self._publish()
        return True, dist

    def _brain_ready(self) -> bool:
        return self.addon_client is not None and bool(self.addon_ready)

    async def _async_addon_compute(self, op: str, body: dict[str, Any]) -> dict[str, Any]:
        if not self._brain_ready():
            raise ValetudoApiError(
                "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
            )
        try:
            return await self.addon_client.compute(op, body)
        except AddonClientError as exc:
            raise ValetudoApiError(f"Addon {op} fehlgeschlagen: {exc}") from exc

    async def _async_plan_route(
        self,
        live: Any,
        start_cm: Any,
        goal_cm: Any,
        *,
        goal_golden_cm: Any = None,
        spacing_cm: float | None = None,
    ) -> PlannedRoute:
        """Plan in the addon. Without it there is no route."""
        nav = self.navigation
        if not self._brain_ready():
            raise ValetudoApiError(
                "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
            )
        transform = nav.planning_transform
        golden = nav.planning_golden
        body: dict[str, Any] = {
            "live": live.raw,
            "start_cm": [float(start_cm[0]), float(start_cm[1])],
            "goal_cm": [float(goal_cm[0]), float(goal_cm[1])],
            "spacing_cm": nav.spacing_cm if spacing_cm is None else float(spacing_cm),
            "robot_radius_cm": nav.robot_radius_cm,
            "forbidden_live_cm": nav.forbidden_polygons_cm,
            "forbidden_golden_cm": nav.forbidden_polygons_golden_cm,
        }
        if goal_golden_cm is not None:
            body["goal_golden_cm"] = [
                float(goal_golden_cm[0]),
                float(goal_golden_cm[1]),
            ]
        if golden is not None and transform is not None:
            body["golden"] = golden.raw
            body["transform"] = {
                "dx_cm": transform.dx_cm,
                "dy_cm": transform.dy_cm,
                "theta_rad": transform.theta_rad,
                "confidence": transform.confidence,
            }
        try:
            data = await self.addon_client.compute("route", body)
        except AddonClientError as exc:
            raise ValetudoApiError(f"Addon-Planung fehlgeschlagen: {exc}") from exc
        if not data.get("ok", False):
            message = str(data.get("error") or "route failed")
            if data.get("code") == "no_path":
                raise NoPathError(message)
            raise ValueError(message)
        g_goal = data.get("goal_golden_cm")
        return PlannedRoute(
            drive_live_cm=[
                (float(p[0]), float(p[1])) for p in (data.get("drive_live_cm") or [])
            ],
            path_golden_cm=[
                (float(p[0]), float(p[1])) for p in (data.get("path_golden_cm") or [])
            ],
            strategy=str(data.get("strategy") or ""),
            goal_live_cm=(float(goal_cm[0]), float(goal_cm[1])),
            goal_golden_cm=(
                (float(g_goal[0]), float(g_goal[1])) if g_goal else None
            ),
        )

    async def _async_goto_dock_search_point(
        self,
        *,
        live: Any,
        golden: Any,
        transform: Any,
        target_cm: tuple[float, float],
        point_index: int,
        point_total: int,
    ) -> bool:
        """Drive one search-ring point. Returns True if native home was sent."""
        if transform is not None:
            forbidden_live, forbidden_golden = self._forbidden_polygons_for_nav(
                transform
            )
            self.navigation.set_map_fusion_context(
                golden,
                transform,
                forbidden_live_cm=forbidden_live,
                forbidden_golden_cm=forbidden_golden,
            )
        goal_golden = (
            transform.invert_cm(target_cm[0], target_cm[1])
            if transform is not None
            else target_cm
        )
        self.navigation.clear_sticky_blocks()
        try:
            route = await self._async_plan_route(
                live,
                live.robot_cm,
                target_cm,
                goal_golden_cm=goal_golden,
            )
        except (NoPathError, ValueError) as err:
            _LOGGER.info(
                "return_to_dock: search point %d/%d plan failed (%s) — skip",
                point_index,
                point_total,
                err,
            )
            return False
        if not route.drive_live_cm:
            _LOGGER.info(
                "return_to_dock: search point %d/%d empty plan — skip",
                point_index,
                point_total,
            )
            return False

        self.last_nav_path_cm = [list(p) for p in route.drive_live_cm]
        self.last_nav_path_golden_cm = [list(p) for p in route.path_golden_cm]
        self.last_nav_goal_cm = [target_cm[0], target_cm[1]]
        self.last_nav_goal_golden_cm = [goal_golden[0], goal_golden[1]]
        self._ensure_nav_path_frames()
        self.last_nav_strategy = f"dock_search:{route.strategy}"
        self._session_apply(
            "start_navigate", intent="nav_only", goal=list(target_cm)
        )
        await self.async_save()
        self._publish()
        _LOGGER.info(
            "return_to_dock: search point %d/%d via %s (%d pts)",
            point_index,
            point_total,
            route.strategy,
            len(route.drive_live_cm),
        )

        async def _on_progress(data: dict[str, Any]) -> None:
            self._sync_nav_path_from_progress(data)
            self._publish()

        async def _dock_handoff_ready() -> bool:
            try:
                raw_now = await self._api.get_map()
            except ValetudoApiError:
                return False
            live_now = parse_map(raw_now)
            ready, dist = should_native_dock_handoff(
                robot_cm=live_now.robot_cm,
                live_charger_cm=live_now.charger_cm,
                live_chargers_cm=live_now.chargers_cm,
                within_cm=DEFAULT_DOCK_HANDOFF_CM,
            )
            if ready:
                _LOGGER.info(
                    "return_to_dock: mid-route live dock at %.0f cm "
                    "— handoff to native home",
                    dist if dist is not None else -1.0,
                )
            return ready

        await self.navigation.run_waypoints(
            route.drive_live_cm,
            room=None,
            goal_cm=route.goal_live_cm,
            goal_golden_cm=route.goal_golden_cm,
            path_golden_cm=route.path_golden_cm,
            on_progress=_on_progress,
            accept_near_points=[target_cm],
            accept_near_cm=DEFAULT_DOCK_ACCEPT_NEAR_CM,
            early_arrive_fn=_dock_handoff_ready,
        )
        self._session_apply("arrived")
        sent, _ = await self._async_native_home_if_live_dock(
            reason=f"search point {point_index}/{point_total}"
        )
        return sent

    async def _async_return_to_dock_inner(self) -> None:
        live_raw = await self._api.get_map()
        live = parse_map(live_raw)
        golden = parse_map(self.golden_raw) if self.golden_raw else None
        transform = self.transform
        apply_fn = transform.apply_cm if transform is not None else None
        goal, source = select_dock_goal_live_cm(
            live_charger_cm=live.charger_cm,
            live_chargers_cm=live.chargers_cm,
            golden_charger_cm=golden.charger_cm if golden is not None else None,
            apply_golden_to_live=apply_fn,
        )

        sent, _ = await self._async_native_home_if_live_dock(
            reason="already near live dock"
        )
        if sent:
            return

        if goal is None or live.robot_cm is None:
            reason = (
                "return_to_dock failed: no dock pose and no live charger"
                if goal is None
                else "return_to_dock failed: no robot pose on live map"
            )
            self._session_apply("fail", reason=reason)
            await self.async_save()
            self._publish()
            raise ValetudoApiError(reason)

        await self._async_stop_navigation_only()
        if transform is None:
            try:
                transform = await self._ensure_match()
            except ValetudoApiError:
                transform = self.transform
            if transform is not None:
                apply_fn = transform.apply_cm
                goal, source = select_dock_goal_live_cm(
                    live_charger_cm=live.charger_cm,
                    live_chargers_cm=live.chargers_cm,
                    golden_charger_cm=(
                        golden.charger_cm if golden is not None else None
                    ),
                    apply_golden_to_live=apply_fn,
                )
                if goal is None:
                    reason = "return_to_dock failed: dock pose lost after match"
                    self._session_apply("fail", reason=reason)
                    await self.async_save()
                    self._publish()
                    raise ValetudoApiError(reason)

        # Refresh live map before filtering free-space search points.
        try:
            live = parse_map(await self._api.get_map())
        except ValetudoApiError:
            pass

        ring = dock_search_ring_cm(
            goal, offset_cm=DEFAULT_DOCK_SEARCH_OFFSET_CM
        )
        ps = max(1.0, float(getattr(live, "pixel_size", 5) or 5))
        max_radius_px = max(
            1, int(math.ceil(DEFAULT_DOCK_SEARCH_SNAP_CM / ps))
        )

        snapped = await self._async_addon_compute(
            "snap_floor",
            {
                "live": live.raw,
                "points": [[float(p[0]), float(p[1])] for p in ring],
                "max_radius": max_radius_px,
            },
        )
        snapped_points = list(snapped.get("points") or [])

        def _snap(point: tuple[float, float]) -> tuple[float, float] | None:
            try:
                index = ring.index(point)
            except ValueError:
                return None
            found = snapped_points[index] if index < len(snapped_points) else None
            if not found:
                return None
            return (float(found[0]), float(found[1]))

        candidates = keep_points_near_floor(
            ring,
            snap_fn=_snap,
            max_snap_cm=DEFAULT_DOCK_SEARCH_SNAP_CM,
        )
        candidates = order_points_nearest_first(live.robot_cm, candidates)
        _LOGGER.info(
            "return_to_dock: dock source=%s — %d/%d search points on free space",
            source,
            len(candidates),
            len(ring),
        )
        if not candidates:
            reason = (
                "Dock not in live map after search "
                "(no free floor 40 cm around the dock)"
            )
            self._session_apply("fail", reason=reason)
            await self.async_save()
            self._publish()
            raise ValetudoApiError(reason)

        total = len(candidates)
        try:
            for idx, target in enumerate(candidates, start=1):
                sent, _ = await self._async_native_home_if_live_dock(
                    reason=f"before search point {idx}/{total}"
                )
                if sent:
                    return
                # Re-read live pose for planning each leg.
                try:
                    live = parse_map(await self._api.get_map())
                except ValetudoApiError:
                    pass
                if live.robot_cm is None:
                    continue
                sent = await self._async_goto_dock_search_point(
                    live=live,
                    golden=golden,
                    transform=transform,
                    target_cm=target,
                    point_index=idx,
                    point_total=total,
                )
                if sent:
                    return
        except Exception as err:
            self._session_apply("fail", reason=str(err))
            await self.async_save()
            self._publish()
            raise

        reason = "Dock not in live map after search"
        _LOGGER.info("return_to_dock: %s — stopping", reason)
        self._session_apply("fail", reason=reason)
        await self.async_save()
        self._publish()
        raise ValetudoApiError(reason)

    async def async_pause_action(self) -> None:
        """Pause the robot without ending the current mission/nav wait (F34)."""
        self._action_paused = True
        try:
            await self._api.basic_control("pause")
        except ValetudoApiError as err:
            self._action_paused = False
            raise ValetudoApiError(f"pause failed: {err}") from err
        self._session_apply("pause")
        self._publish()

    async def async_resume_action(self) -> None:
        """Resume after ``async_pause_action`` (F34)."""
        if not self._action_paused:
            return
        self._action_paused = False
        try:
            await self._api.basic_control("start")
        except ValetudoApiError as err:
            self._action_paused = True
            raise ValetudoApiError(f"resume failed: {err}") from err
        self._session_apply("resume")
        self._publish()

    async def async_scan_until_matchable(
        self,
        *,
        max_seconds: float | None = None,
        min_confidence: float | None = None,
        allow_over_cap: bool = False,
    ) -> MapTransform:
        """Start a clean and rematch until live↔golden is matchable (max 10 min)."""
        if not self.golden_raw:
            raise ValetudoApiError("No golden map stored. Call save_golden_map first.")
        if self.session.phase == "ensuring_match" and self._scan_task and not self._scan_task.done():
            raise ValetudoApiError("Scan already running")

        threshold = (
            self.min_confidence_post if min_confidence is None else float(min_confidence)
        )
        budget = DEFAULT_SCAN_MAX_SECONDS if max_seconds is None else float(max_seconds)

        self._session_apply("start_ensure_match")
        self.scan_progress = ScanProgress(
            status="scanning",
            max_seconds=budget,
            min_confidence=threshold,
            message="Scan started",
        )
        await self.async_save()
        self._publish()

        async def _on_progress(data: dict[str, Any]) -> None:
            t_data = data.get("transform")
            interim: MapTransform | None = None
            if isinstance(t_data, dict) and t_data.get("confidence") is not None:
                try:
                    interim = MapTransform(
                        dx_cm=float(t_data["dx_cm"]),
                        dy_cm=float(t_data["dy_cm"]),
                        theta_rad=float(t_data["theta_rad"]),
                        confidence=float(t_data["confidence"]),
                    )
                except (KeyError, TypeError, ValueError):
                    interim = None
            # Publish rematch while scanning so Overlay/Match-% track the live map
            # (do not flip workflow away from scanning until the scan finishes).
            if interim is not None:
                self.transform = interim
            path_raw = data.get("path_cm") or []
            path_cm = [
                (float(p[0]), float(p[1]))
                for p in path_raw
                if isinstance(p, (list, tuple)) and len(p) >= 2
            ]
            target_raw = data.get("target_cm")
            target_cm = (
                None
                if not isinstance(target_raw, (list, tuple)) or len(target_raw) < 2
                else (float(target_raw[0]), float(target_raw[1]))
            )
            self.scan_progress = ScanProgress(
                status=str(data.get("status") or "scanning"),
                attempt=int(data.get("attempt") or 0),
                max_seconds=float(data.get("max_seconds") or budget),
                elapsed_seconds=float(data.get("elapsed_seconds") or 0.0),
                confidence=(
                    None
                    if data.get("confidence") is None
                    else float(data["confidence"])
                ),
                min_confidence=float(data.get("min_confidence") or threshold),
                target_cm=target_cm,
                path_cm=path_cm,
                visited_cm=[
                    (float(p[0]), float(p[1])) for p in (data.get("visited_cm") or [])
                ],
                message=str(data.get("message") or ""),
                transform=interim,
                mode=str(data.get("mode") or "idle"),
                clean_phase_seconds=float(
                    data.get("clean_phase_seconds")
                    if data.get("clean_phase_seconds") is not None
                    else 120.0
                ),
            )
            # Paint scan GoTo hops like mission navigation (F11 / F13 card path).
            if path_cm:
                self.last_nav_path_cm = [list(p) for p in path_cm]
                self.last_nav_goal_cm = (
                    list(target_cm) if target_cm is not None else list(path_cm[-1])
                )
                self.last_nav_strategy = "scan_freespace"
                self._ensure_nav_path_frames()
            elif target_cm is not None and str(data.get("mode") or "") == "goto":
                self.last_nav_goal_cm = list(target_cm)
                self._ensure_nav_path_frames()
            self._publish()

        try:
            transform = await run_scan_until_match(
                self._api,
                self.navigation,
                self.golden_raw,
                min_confidence=threshold,
                max_seconds=budget,
                allow_over_cap=allow_over_cap,
                on_progress=_on_progress,
                match_fn=self._async_match_maps,
            )
        except ScanUntilMatchTimeout as err:
            self._session_apply("fail", reason=str(err))
            await self.async_save()
            self._publish()
            raise ValetudoApiError(str(err)) from err
        except ScanUntilMatchAbort as err:
            self._session_apply("fail", reason=str(err))
            await self.async_save()
            self._publish()
            raise ValetudoApiError(str(err)) from err
        except asyncio.CancelledError:
            self._session_apply("cancelled_done")
            self.scan_progress.status = "cancelled"
            await self.async_save()
            self._publish()
            raise
        except Exception as err:
            self._session_apply("fail", reason=str(err))
            await self.async_save()
            self._publish()
            raise

        self.transform = transform
        self.last_match_at = dt_util.utcnow()
        try:
            live_raw = await self._api.get_map()
            self._matched_live_nonce = self._map_nonce(live_raw)
        except ValetudoApiError:
            _LOGGER.debug("Could not refresh matched live nonce after scan")
        self._session_apply("match_ok", confidence=float(transform.confidence))
        self.scan_progress.status = "matched"
        await self.async_save()
        self._publish()
        return transform

    def _forbidden_polygons_for_nav(
        self, transform: MapTransform
    ) -> tuple[list[list[list[float]]], list[list[list[float]]]]:
        """Return (live_cm, golden_cm) forbidden polygons for path planning (F25)."""
        live_polys: list[list[list[float]]] = []
        golden_polys: list[list[list[float]]] = []
        for room in self.rooms:
            if not getattr(room, "forbidden", False) or not room.polygon_cm:
                continue
            golden = [[float(p[0]), float(p[1])] for p in room.polygon_cm]
            if len(golden) < 3:
                continue
            golden_polys.append(golden)
            live_polys.append(
                [[float(p[0]), float(p[1])] for p in transform_polygon(golden, transform)]
            )
        return live_polys, golden_polys

    async def async_navigate_to_point(
        self,
        x_cm: float,
        y_cm: float,
        *,
        frame: str = "golden",
    ) -> list[list[float]]:
        """Click-GoTo: plan (with golden section fallback) and start driving immediately.

        Returns the live waypoint list after scheduling the background GoTo chain
        so the UI can paint Abschnitte without waiting for arrival (F13-G03).
        A second call retargets by cancelling the previous chain (F13-G04).
        """
        try:
            x = float(x_cm)
            y = float(y_cm)
        except (TypeError, ValueError) as err:
            raise ValetudoApiError("GoTo coordinates must be numeric") from err
        if x != x or y != y:  # NaN
            raise ValetudoApiError("GoTo coordinates must not be NaN")

        frame_norm = str(frame or "golden").strip().lower()
        if frame_norm not in {"golden", "live"}:
            raise ValetudoApiError("frame must be 'golden' or 'live'")

        # New click-GoTo. Freeze the old loop first, then drop the cancel latch
        # only after that loop is gone (see inner).
        self._user_stop = False
        self.navigation.hold_motion()
        self.push_ops_hold()
        try:
            return await self._async_navigate_to_point_inner(x_cm=x, y_cm=y, frame_norm=frame_norm)
        finally:
            self.pop_ops_hold()

    async def _async_navigate_to_point_inner(
        self,
        *,
        x_cm: float,
        y_cm: float,
        frame_norm: str,
    ) -> list[list[float]]:
        x, y = x_cm, y_cm
        # Serialize retarget: cancel previous chain + Valetudo target, then plan.
        async with self._nav_start_lock:
            await self._async_stop_navigation_only()
            if self._user_stop:
                raise asyncio.CancelledError
            self._action_paused = False
            self.navigation.release_motion()
            transform = await self._ensure_match()

            live_raw = await self._api.get_map()
            live = parse_map(live_raw)
            if not live.floor or live.robot_cm is None:
                raise ValetudoApiError(
                    "Keine nutzbare Live-Karte/Roboterpose — nach Neustart zuerst "
                    "Kartierfahrt + Match, sonst kennt der V1 keine Koordinaten."
                )

            if frame_norm == "live":
                goal_live = (x, y)
                goal_golden = transform.invert_cm(x, y)
            else:
                goal_golden = (x, y)
                goal_live = transform.apply_cm(x, y)

            forbidden_live, forbidden_golden = self._forbidden_polygons_for_nav(
                transform
            )
            for poly in forbidden_live:
                if point_in_polygon(goal_live[0], goal_live[1], poly):
                    raise ValetudoApiError(
                        "Target is inside a no-go zone — click outside it"
                    )
            golden = parse_map(self.golden_raw) if self.golden_raw else None
            self.navigation.set_map_fusion_context(
                golden,
                transform,
                forbidden_live_cm=forbidden_live,
                forbidden_golden_cm=forbidden_golden,
            )
            # New user GoTo: drop sticky from a prior probe-fail so the golden
            # doorway is tried again (F46 sticky clear on new run).
            self.navigation.clear_sticky_blocks()
            try:
                route = await self._async_plan_route(
                    live,
                    live.robot_cm,
                    goal_live,
                    goal_golden_cm=goal_golden,
                )
            except (NoPathError, ValueError) as err:
                self._session_apply("fail", reason=str(err))
                self.last_nav_strategy = None
                await self.async_save()
                self._publish()
                raise ValetudoApiError(str(err)) from err

            if not route.drive_live_cm:
                raise ValetudoApiError(
                    "Path planning returned an empty waypoint list — refusing navigation"
                )

            self.last_nav_path_cm = [list(p) for p in route.drive_live_cm]
            self.last_nav_path_golden_cm = [list(p) for p in route.path_golden_cm]
            self.last_nav_goal_cm = [goal_live[0], goal_live[1]]
            self.last_nav_goal_golden_cm = [goal_golden[0], goal_golden[1]]
            self._ensure_nav_path_frames()
            self.last_nav_strategy = route.strategy
            self._session_apply(
                "start_navigate", intent="nav_only", goal=list(goal_live)
            )
            await self.async_save()
            self._publish()

            async def _on_progress(data: dict[str, Any]) -> None:
                self._sync_nav_path_from_progress(data)
                self._publish()

            async def _run() -> None:
                try:
                    await self.navigation.run_waypoints(
                        route.drive_live_cm,
                        room=None,
                        goal_cm=route.goal_live_cm,
                        goal_golden_cm=route.goal_golden_cm,
                        path_golden_cm=route.path_golden_cm,
                        on_progress=_on_progress,
                    )
                except asyncio.CancelledError:
                    self._session_apply("cancel")
                    self._session_apply("cancelled_done")
                    raise
                except Exception as err:
                    self._session_apply("fail", reason=str(err))
                    await self.async_save()
                    self._publish()
                    raise
                else:
                    self._session_apply("arrived")
                    await self.async_save()
                    self._publish()

            # Drop a raced background task without another motion-clear round.
            await self._async_stop_navigation_only(clear_motion=False)
            self.navigation.set_map_fusion_context(
                golden,
                transform,
                forbidden_live_cm=forbidden_live,
                forbidden_golden_cm=forbidden_golden,
            )
            if self._user_stop or self.navigation.motion_held:
                raise asyncio.CancelledError
            self._nav_task = asyncio.create_task(_run())
            return self.last_nav_path_cm

    async def async_navigate_to_room(
        self,
        name: str,
        *,
        goal_live_cm: tuple[float, float] | list[float] | None = None,
        ensure_match: bool = True,
        session_intent: str = "nav_only",
        accept_near_points: list[tuple[float, float] | list[float]] | None = None,
        accept_near_cm: float | None = None,
        user_command: bool = False,
    ) -> list[list[float]]:
        """Lead the robot to a room with sequential GoTo waypoints on the live map.

        ``goal_live_cm`` overrides the default walkable room-centre pick.
        ``ensure_match=False`` when the caller (mission / clean_rooms) already
        gated confidence — avoids a second rematch between rooms.
        ``session_intent`` feeds the asset session FSM (nav_only / clean /
        mission_slice).
        Default Anfahrt ends within ``DEFAULT_ROOM_CENTER_ARRIVAL_CM`` (1.5 m)
        of the room centre; callers may override via ``accept_near_*``.
        """
        rooms = self._resolve_rooms([name])
        room = rooms[0]
        if getattr(room, "forbidden", False):
            raise ValetudoApiError(f"Room {room.name} is a forbidden zone")
        if user_command:
            self._user_stop = False
            self._action_paused = False
            self.navigation.hold_motion()
        elif self._user_stop:
            raise asyncio.CancelledError
        self.push_ops_hold()
        try:
            return await self._async_navigate_to_room_inner(
                room,
                goal_live_cm=goal_live_cm,
                ensure_match=ensure_match,
                session_intent=session_intent,
                accept_near_points=accept_near_points,
                accept_near_cm=accept_near_cm,
                user_command=user_command,
            )
        finally:
            self.pop_ops_hold()

    async def _async_navigate_to_room_inner(
        self,
        room: Room,
        *,
        goal_live_cm: tuple[float, float] | list[float] | None,
        ensure_match: bool,
        session_intent: str = "nav_only",
        accept_near_points: list[tuple[float, float] | list[float]] | None = None,
        accept_near_cm: float | None = None,
        user_command: bool = False,
    ) -> list[list[float]]:
        if self._user_stop and not user_command:
            raise asyncio.CancelledError
        await self._async_stop_navigation_only()
        if self._user_stop:
            raise asyncio.CancelledError
        if user_command:
            self._action_paused = False
            self.navigation.release_motion()
        if ensure_match:
            transform = await self._ensure_match()
        else:
            transform = self.transform
            if transform is None:
                raise ValetudoApiError(
                    "No map match available — call match before navigate"
                )
            if transform.confidence < self.min_confidence_post:
                raise ValetudoApiError(
                    f"Match confidence {transform.confidence:.2f} below threshold "
                    f"{self.min_confidence_post:.2f}"
                )

        live_raw = await self._api.get_map()
        live = parse_map(live_raw)
        if not live.floor or live.robot_cm is None:
            raise ValetudoApiError(
                "Keine nutzbare Live-Karte/Roboterpose — nach Neustart zuerst "
                "Kartierfahrt + Match, sonst kennt der V1 keine Koordinaten."
            )

        forbidden_live, forbidden_golden = self._forbidden_polygons_for_nav(transform)
        golden_nav = parse_map(self.golden_raw) if self.golden_raw else None
        self.navigation.set_map_fusion_context(
            golden_nav,
            transform,
            forbidden_live_cm=forbidden_live,
            forbidden_golden_cm=forbidden_golden,
        )

        live_poly = transform_polygon(room.polygon_cm, transform)
        robot = live.robot_cm
        assert robot is not None  # checked above

        # Geometric / walkable room centre — not zone-edge / doorway snap.
        # Expanded clean zones often stick past walls; room centre stays on
        # traversable floor (F08-G06).
        preferred = (
            (float(goal_live_cm[0]), float(goal_live_cm[1]))
            if goal_live_cm is not None
            else None
        )
        goal_data = await self._async_addon_compute(
            "room_goal",
            {
                "live": live.raw,
                "polygon": live_poly,
                "preferred": list(preferred) if preferred else None,
                "mode": "navigate",
            },
        )
        goal_point = goal_data.get("point") or [0.0, 0.0]
        goal = (float(goal_point[0]), float(goal_point[1]))
        for poly in forbidden_live:
            if point_in_polygon(goal[0], goal[1], poly):
                raise ValetudoApiError(
                    f"Room target for {room.name} is inside a no-go zone"
                )

        near_pts: list[tuple[float, float]] = [
            (float(p[0]), float(p[1]))
            for p in (accept_near_points or [])
            if p is not None and len(p) >= 2
        ]
        if accept_near_cm is not None:
            near_r = float(accept_near_cm)
        elif near_pts:
            near_r = DEFAULT_ROOM_CENTER_ARRIVAL_CM
        else:
            near_r = DEFAULT_ROOM_CENTER_ARRIVAL_CM
        # Always accept the *driven* (floor-clamped) goal — callers may pass a
        # geometric centroid that later snaps elsewhere; otherwise the robot
        # can sit idle near the clamped point while accept_near still watches
        # the far centroid (no next GoTo, hang until timeout).
        if near_r > 0:
            if not any(
                math.hypot(goal[0] - p[0], goal[1] - p[1]) <= 1.0 for p in near_pts
            ):
                near_pts.append(goal)
        if not near_pts:
            near_pts = [goal]
            near_r = DEFAULT_ROOM_CENTER_ARRIVAL_CM

        dist_goal = math.hypot(robot[0] - goal[0], robot[1] - goal[1])
        already_near_goal = dist_goal <= max(
            self.navigation.arrival_cm, DEFAULT_GOTO_ARRIVAL_CM
        )
        if near_pts and near_r > 0:
            for cx, cy in near_pts:
                if math.hypot(robot[0] - cx, robot[1] - cy) <= near_r:
                    already_near_goal = True
                    break
        # Being somewhere else in the same room is not enough — drive to centre.
        skip_nav = already_near_goal
        nav_intent = str(session_intent or "nav_only")
        if skip_nav:
            self.last_nav_path_cm = []
            self.last_nav_path_golden_cm = []
            self.last_nav_goal_cm = [robot[0], robot[1]]
            self.last_nav_goal_golden_cm = list(
                transform.invert_cm(robot[0], robot[1])
            )
            self.last_nav_strategy = "already_at_goal"
            await self._async_ensure_robot_idle(timeout=30.0)
            self.navigation.progress.status = "idle"
            self.navigation.progress.message = "Already at room centre"
            if self.session.phase not in {"navigating", "cleaning"}:
                self._session_apply(
                    "start_navigate",
                    intent=nav_intent,
                    room_id=room.name,
                    goal=list(goal),
                )
                self._session_apply("arrived")
            await self.async_save()
            self._publish()
            return self.last_nav_path_cm

        goal_golden = transform.invert_cm(goal[0], goal[1])
        self.navigation.clear_sticky_blocks()
        try:
            route = await self._async_plan_route(
                live,
                robot,
                goal,
                goal_golden_cm=goal_golden,
            )
        except (NoPathError, ValueError) as err:
            self._session_apply("fail", reason=str(err))
            await self.async_save()
            self._publish()
            raise ValetudoApiError(str(err)) from err
        if not route.drive_live_cm:
            raise ValetudoApiError(
                "Path planning returned an empty waypoint list — refusing navigation"
            )
        nav_goal = route.goal_live_cm
        self.last_nav_path_cm = [list(p) for p in route.drive_live_cm]
        self.last_nav_path_golden_cm = (
            [list(p) for p in route.path_golden_cm]
            if route.path_golden_cm
            else [list(transform.invert_cm(p[0], p[1])) for p in route.drive_live_cm]
        )
        self.last_nav_goal_cm = [nav_goal[0], nav_goal[1]]
        self.last_nav_goal_golden_cm = list(
            route.goal_golden_cm
            if route.goal_golden_cm is not None
            else transform.invert_cm(nav_goal[0], nav_goal[1])
        )
        self._ensure_nav_path_frames()
        self.last_nav_strategy = route.strategy
        self._session_apply(
            "start_navigate",
            intent=nav_intent,
            room_id=room.name,
            goal=list(nav_goal),
        )
        await self.async_save()
        self._publish()

        async def _on_progress(data: dict[str, Any]) -> None:
            self._sync_nav_path_from_progress(data)
            self._publish()

        try:
            await self.navigation.run_waypoints(
                route.drive_live_cm,
                room=room.name,
                goal_cm=nav_goal,
                goal_golden_cm=route.goal_golden_cm,
                path_golden_cm=route.path_golden_cm,
                on_progress=_on_progress,
                accept_near_points=near_pts or None,
                accept_near_cm=near_r if near_pts and near_r > 0 else None,
            )
        except Exception as err:
            self._session_apply("fail", reason=str(err))
            await self.async_save()
            self._publish()
            raise
        # Stop leftover GoTo so ZoneCleaningCapability can start (F08).
        await self._async_ensure_robot_idle(timeout=45.0)
        self.navigation.progress.status = "idle"
        self.navigation.progress.message = "Arrived — ready for zone clean"
        self._session_apply("arrived")
        await self.async_save()
        self._publish()
        return self.last_nav_path_cm

    async def async_clean_rooms(
        self,
        names: list[str] | None = None,
        *,
        navigate: bool | None = None,
    ) -> MapTransform:
        """Optionally navigate to each room, then clean via live-frame zone cover.

        Uses the same heuristic as missions/preview (soft overlap, expand, forbidden
        clip) and runs zones one-by-one so Valetudo is not handed one oversized AABB.
        """
        if not self.rooms and not names:
            raise ValetudoApiError("No rooms configured.")
        do_nav = DEFAULT_NAVIGATE_BEFORE_CLEAN if navigate is None else navigate
        self._user_stop = False
        self._action_paused = False
        self.navigation.release_motion()
        self.push_ops_hold()
        try:
            transform = await self._ensure_match()
            rooms = [
                room
                for room in self._resolve_rooms(names)
                if not getattr(room, "forbidden", False)
            ]
            if not rooms:
                raise ValetudoApiError("No cleanable rooms in selection.")

            # Local import: missions pulls fleet/HA helpers; keep coordinator import-light.
            from .missions import sample_room_live_zones

            for room_i, room in enumerate(rooms):
                await self.async_wait_if_user_paused()
                transform = self.transform or transform
                sampled = await sample_room_live_zones(
                    room.polygon_cm,
                    transform,
                    asset_entry_id=self.entry.entry_id,
                    room_id=room.name,
                    rooms=list(self.rooms),
                    peer_room_ids={room.name},
                    client=self.addon_client,
                )
                zones = [
                    [float(v) for v in (z.get("rect_cm") or [])]
                    for z in (sampled.get("zones") or [])
                ]
                zones = [z for z in zones if len(z) == 4]
                if not zones:
                    raise ValetudoApiError(
                        f"Room {room.name} produced no live zones "
                        f"(uncovered_cells={sampled.get('uncovered_cells', 0)})."
                    )

                if do_nav:
                    live_now = parse_map(await self._api.get_map())
                    robot_now = live_now.robot_cm
                    live_poly = transform_polygon(room.polygon_cm, transform)
                    goal_data = await self._async_addon_compute(
                        "room_goal",
                        {
                            "live": live_now.raw,
                            "polygon": live_poly,
                            "mode": "mission",
                        },
                    )
                    goal_point = goal_data.get("point") or [0.0, 0.0]
                    room_goal = (float(goal_point[0]), float(goal_point[1]))

                    already_near = False
                    if robot_now is not None:
                        already_near = (
                            math.hypot(
                                float(robot_now[0]) - room_goal[0],
                                float(robot_now[1]) - room_goal[1],
                            )
                            <= DEFAULT_ROOM_CENTER_ARRIVAL_CM
                        )
                    if already_near:
                        _LOGGER.info(
                            "Skip navigate for %s — within %.0f cm of room centre",
                            room.name,
                            DEFAULT_ROOM_CENTER_ARRIVAL_CM,
                        )
                    else:
                        await self.async_navigate_to_room(
                            room.name,
                            goal_live_cm=room_goal,
                            ensure_match=False,
                            session_intent="clean",
                            accept_near_points=[room_goal],
                            accept_near_cm=DEFAULT_ROOM_CENTER_ARRIVAL_CM,
                        )
                        transform = self.transform or transform

                more_rooms = room_i < len(rooms) - 1
                await self.async_run_zone(
                    zones,
                    iterations=room.iterations,
                    more_work_pending=more_rooms,
                )

            return self.transform or transform
        finally:
            self.pop_ops_hold()

    async def async_run_zone(
        self,
        rect_live_cm: list[float] | list[list[float]],
        *,
        iterations: int = 1,
        more_work_pending: bool = False,
    ) -> None:
        """Send live zone rect(s), then leave the robot alone until done.

        One Valetudo call may include up to ``DEFAULT_ZONE_CLEAN_BATCH_SIZE``
        rects so the firmware does not dock between them (F08-G01). Larger
        lists are split into batches. After each batch, if more work remains
        (later batches or ``more_work_pending``), dock return is stopped
        (F08-G07). Mid-batch we never ``stop`` or re-send points (F08-G08).
        """
        if self._user_stop:
            raise asyncio.CancelledError
        if not rect_live_cm:
            raise ValetudoApiError("async_run_zone needs at least one rectangle")
        # Single [x1,y1,x2,y2] vs list of rects.
        if len(rect_live_cm) == 4 and not isinstance(rect_live_cm[0], (list, tuple)):
            rects: list[list[float]] = [[float(v) for v in rect_live_cm]]  # type: ignore[arg-type]
        else:
            rects = [[float(v) for v in r] for r in rect_live_cm]  # type: ignore[union-attr]

        batches = iter_zone_batches(
            rects, batch_size=DEFAULT_ZONE_CLEAN_BATCH_SIZE
        )
        if not batches:
            raise ValetudoApiError("async_run_zone: no valid 4-value rectangles")

        for batch_i, batch in enumerate(batches):
            await self.async_wait_if_user_paused()
            more = more_work_pending or batch_i < len(batches) - 1
            await self._async_ensure_robot_idle(timeout=45.0)
            _LOGGER.info(
                "Sending zone clean batch %s/%s n=%s iterations=%s more_work=%s",
                batch_i + 1,
                len(batches),
                len(batch),
                iterations,
                more,
            )
            try:
                await self._api.start_zone_cleanup(
                    batch, iterations=max(1, int(iterations))
                )
            except Exception:
                _LOGGER.warning(
                    "ZoneCleaningCapability call failed for batch=%s",
                    batch,
                    exc_info=True,
                )
                raise
            self.last_nav_goal_cm = None
            self.last_nav_goal_golden_cm = None
            clean_intent = self.session.intent or "clean"
            if self.session.phase != "cleaning":
                self._session_apply(
                    "start_clean", intent=clean_intent, more_work=more
                )
            else:
                self.session.context["more_work"] = more
            if self.session.phase not in {"cleaning", "suppressing_dock"}:
                self.session.phase = "cleaning"
                self.session.context["more_work"] = more
            await self.async_save()
            self._publish()
            await self._wait_until_idle(
                timeout=3600, suppress_dock_return=more
            )
            try:
                if self.session.phase == "cleaning":
                    self.session.apply("batch_done", more_work=more)
                if more and self.session.phase == "suppressing_dock":
                    self.session.apply("dock_cleared")
            except SessionTransitionError:
                self.session.phase = "matched"
                self.session.intent = None
            await self.async_save()
            self._publish()

    async def _stop_dock_return_until_clear(
        self, *, timeout: float = 30.0, reason: str = "more work pending"
    ) -> None:
        """Interrupt Valetudo home/dock only — leave ordinary GoTo alone (F08-G07)."""
        await clear_robot_motion(
            self._api,
            timeout=timeout,
            poll_s=0.5,
            reason=reason,
            only_returning=True,
        )

    async def _async_ensure_robot_idle(self, *, timeout: float = 60.0) -> None:
        """Wait until idle/docked; stop only to clear GoTo — never abort zone clean.

        If the robot is already in onboard zone cleaning, we wait for success or
        error without sending ``stop`` or new zone points (F08-G08).
        """
        await self.async_wait_if_user_paused()
        value, flag = robot_status_from_state(await self._api.get_state())
        if self._action_paused:
            await self.async_wait_if_user_paused()
            value, flag = robot_status_from_state(await self._api.get_state())
        if value in {"idle", "docked"}:
            # Already at dock from a previous auto-return: stop is a no-op; next
            # zone / nav starts from here. Caller decides whether that is ok.
            return
        if is_onboard_zone_cleaning(value, flag) or (
            self.session.phase in {"cleaning", "suppressing_dock"}
            and value not in {"idle", "docked", "error"}
            and not is_returning_to_station(value, flag)
        ):
            _LOGGER.debug(
                "Zone clean active (status=%s flag=%s) — wait without stop",
                value,
                flag,
            )
        elif is_returning_to_station(value, flag):
            # Between zones Valetudo often still shows returning; keep stopping
            # until clear so the next zone does not start while docking (F08-G07).
            await self._stop_dock_return_until_clear(
                timeout=min(timeout, 30.0), reason="pre-zone clear (still-homing)"
            )
            value, flag = robot_status_from_state(await self._api.get_state())
            if value in {"idle", "docked", "error"}:
                return
        else:
            # Clear leftover GoTo before the next zone.
            try:
                await self._api.basic_control("stop")
            except ValetudoApiError:
                _LOGGER.debug("stop before zone/idle wait failed", exc_info=True)
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            if self._action_paused or self._user_stop:
                await self.async_wait_if_user_paused()
                continue
            value, flag = robot_status_from_state(await self._api.get_state())
            if value in {"idle", "docked", "error"}:
                await self._mute_robot_announcement()
                return
            if value in {"going", "moving"}:
                await self._mute_robot_announcement()
            if is_returning_to_station(value, flag):
                try:
                    await self._api.basic_control("stop")
                except ValetudoApiError:
                    _LOGGER.debug("stop while waiting idle failed", exc_info=True)
            await asyncio.sleep(1.0)
        _LOGGER.warning(
            "Robot did not become idle within %.0fs (last status=%s flag=%s)",
            timeout,
            value,
            flag,
        )

    async def _wait_until_idle(
        self, *, timeout: float, suppress_dock_return: bool = False
    ) -> None:
        """Wait until the vacuum finishes the zone after it has left idle once.

        Valetudo sometimes stays idle if a zone command was ignored; treating
        that as success made "Drive and clean" look finished while the robot
        just stood still (F08-S24). Status must be read from
        ``StatusStateAttribute`` (F08-G07) — flat ``state[\"value\"]`` is empty
        on real Valetudo and made zone waits never see cleaning.

        When ``suppress_dock_return`` is set (more zones/rooms still open), an
        automatic return to the station after the zone is stopped so the next
        zone can start immediately (F08-G07). Valetudo often goes
        ``cleaning → idle → returning``; a brief idle must not end the wait
        before that return can be interrupted.
        """
        # After zone end, Valetudo may idle briefly before starting dock return
        # (HA UI: "Returning to dock" == API ``returning``).
        dock_grace_s = 20.0
        self.buttons.begin_activity()
        deadline = asyncio.get_running_loop().time() + timeout
        saw_active = False
        end_muted = False
        # Give zone clean a moment to leave idle
        await asyncio.sleep(3)
        while asyncio.get_running_loop().time() < deadline:
            if self._user_stop:
                raise asyncio.CancelledError
            if self._action_paused:
                saw_active = True
                await asyncio.sleep(1)
                continue
            value, flag = robot_status_from_state(await self._api.get_state())
            expect_dock = bool(
                saw_active
                and (
                    suppress_dock_return
                    or is_returning_to_station(value, flag)
                    or value == "docked"
                )
            )
            self._classify_button(
                value,
                flag,
                activity_open=True,
                expect_robot_dock=expect_dock,
            )
            if self._user_stop:
                raise asyncio.CancelledError
            if value == "error":
                return
            # User/Valetudo pause must not finish the zone wait (F34-S06).
            if value == "paused":
                saw_active = True
                await asyncio.sleep(1)
                continue
            if is_onboard_zone_cleaning(value, flag):
                saw_active = True
                # Poll fast enough to mute the completion sentence. A 5 s wait
                # would let "Zoned cleaning completed" finish at full volume.
                await asyncio.sleep(0.5)
                continue
            if (
                saw_active
                and not end_muted
                and (
                    value in {"idle", "docked"}
                    or is_returning_to_station(value, flag)
                )
            ):
                end_muted = True
                await self._mute_robot_announcement()
            if value not in {"idle", "docked", ""}:
                saw_active = True
            if (
                suppress_dock_return
                and saw_active
                and (is_returning_to_station(value, flag) or value == "docked")
            ):
                await self._stop_dock_return_until_clear(
                    timeout=30.0, reason="more work pending"
                )
                return
            if (
                suppress_dock_return
                and saw_active
                and value == "idle"
            ):
                # Brief idle after zone — wait for delayed dock return.
                self.buttons.begin_dock_grace(dock_grace_s)
                grace_deadline = min(
                    deadline,
                    asyncio.get_running_loop().time() + dock_grace_s,
                )
                while asyncio.get_running_loop().time() < grace_deadline:
                    await asyncio.sleep(0.5)
                    value, flag = robot_status_from_state(
                        await self._api.get_state()
                    )
                    self._classify_button(
                        value,
                        flag,
                        activity_open=True,
                        expect_robot_dock=True,
                    )
                    if self._user_stop:
                        raise asyncio.CancelledError
                    if self._action_paused:
                        continue
                    if is_returning_to_station(value, flag) or value == "docked":
                        await self._stop_dock_return_until_clear(
                            timeout=30.0,
                            reason="more work pending (post-idle)",
                        )
                        return
                    if value == "error":
                        return
                    if is_onboard_zone_cleaning(value, flag):
                        # Unexpected re-entry into zone — keep waiting.
                        saw_active = True
                        break
                else:
                    return
                continue
            if saw_active and value in {"idle", "docked"}:
                return
            # Last zone (no suppress): Valetudo often goes straight to
            # ``returning`` without a stable idle — that still means the zone
            # finished; do not wait the full hour for idle (F08-G07).
            if (
                saw_active
                and not suppress_dock_return
                and is_returning_to_station(value, flag)
            ):
                _LOGGER.info(
                    "Zone done — allowing dock return (status=%s flag=%s)",
                    value,
                    flag,
                )
                return
            await asyncio.sleep(1.0 if suppress_dock_return else 5.0)
        if not saw_active:
            _LOGGER.warning(
                "Zone clean never left idle — command may have been ignored"
            )
            raise ValetudoApiError(
                "Zone clean did not start (vacuum stayed idle)"
            )
        _LOGGER.warning("Timeout waiting for vacuum to become idle after zone clean")

    async def async_clean_zones(self, names: list[str] | None = None) -> MapTransform:
        return await self.async_clean_rooms(names)

    async def async_start_post_map_workflow(self) -> None:
        """Workflow 1: start full clean via vacuum entity; match after return is separate."""
        self._session_apply("start_mapping")
        await self.async_save()
        self._publish()
        await self.hass.services.async_call(
            "vacuum",
            "start",
            {"entity_id": self.vacuum_entity},
            blocking=True,
        )

    @property
    def live_rematch_suppressed(self) -> bool:
        """True only while a scan owns matching — Live-Matching must wait.

        Nav/Clean/Mission do **not** suppress rematch: the latest transform is
        always welcome. Rematch must not abort the robot or flip the session
        phase away from navigating/cleaning (see ``_mission_ops_active``).
        """
        return self.session.phase == "ensuring_match"

    @property
    def _mission_ops_active(self) -> bool:
        """Nav/Clean/Mission critical section — rematch may update transform only."""
        if self._ops_hold_depth > 0:
            return True
        if self.navigation.busy:
            return True
        return self.session.phase in {
            "navigating",
            "cleaning",
            "suppressing_dock",
            "mapping",
        }

    def push_ops_hold(self) -> None:
        """Begin Nav/Clean/Mission section.

        Live-Matching may still run and **apply** the latest transform so the
        *next* phase sees it. Rematch must not abort the robot, re-send zone
        points, or flip the session phase away from navigating/cleaning.
        While a zone clean is onboard, the robot is left alone until idle/error.
        """
        self._ops_hold_depth += 1

    def pop_ops_hold(self) -> None:
        """End a critical section started with ``push_ops_hold``."""
        self._ops_hold_depth = max(0, self._ops_hold_depth - 1)

    def _editor_rematch_pending(self, live_raw: dict[str, Any] | None) -> bool:
        """True when Live-Matching should ask the Addon (F44 gate lives there)."""
        if self.live_rematch_suppressed:
            return False
        return (
            self.editor_auto_rematch_enabled
            and self.addon_client is not None
            and bool(getattr(self, "addon_ready", False))
            and live_raw is not None
            and self.golden_raw is not None
        )

    def _schedule_editor_rematch(self, live_raw: dict[str, Any]) -> None:
        """Kick Addon live-ingest without blocking the card poll."""
        if self.live_rematch_suppressed:
            return
        task = self._editor_rematch_task
        if task is not None and not task.done():
            return
        self._editor_rematch_task = self.hass.async_create_task(
            self._async_editor_rematch(live_raw),
            name=f"{DOMAIN}_addon_live_matching",
        )

    def _live_fingerprint_body(self, live_raw: dict[str, Any]) -> dict[str, Any]:
        """Compact live stats for the addon rematch decision (no wall pixels)."""
        live = parse_map(live_raw)
        meta = live.meta if isinstance(live.meta, dict) else {}
        vendor = meta.get("vendorMapId")
        path_ent = live.entity("path")
        path_pts = list(path_ent.points_cm) if path_ent and path_ent.points_cm else []
        wall_n = len(live.wall.pixels) if live.wall else 0
        floor_n = len(live.floor.pixels) if live.floor else 0
        return {
            "vendor_map_id": None if vendor is None else str(vendor),
            "wall_pixel_count": wall_n,
            "floor_pixel_count": floor_n,
            "pixel_size": float(live.pixel_size),
            "path_points": path_pts,
        }

    async def _async_editor_rematch(self, live_raw: dict[str, Any]) -> None:
        """Ask Addon whether to rematch; HA supplies maps, Addon calls GPU."""
        client = self.addon_client
        if client is None or self.golden_raw is None:
            return
        nonce = self._map_nonce(live_raw)
        try:
            body = await self.hass.async_add_executor_job(
                self._live_fingerprint_body, live_raw
            )
            decision = await client.ingest_live(body)
            if not decision.get("should_rematch") and not decision.get(
                "needs_match_payload"
            ):
                _LOGGER.debug(
                    "Addon live-matching throttled (%s)", decision.get("reason")
                )
                return

            _LOGGER.info(
                "Addon requests rematch reason=%s warm=%s — uploading walls",
                decision.get("reason"),
                decision.get("warm_start"),
            )
            golden_raw = self.golden_raw
            mode = self.gpu_match_mode

            def _build_payload() -> dict[str, Any]:
                golden = parse_map(golden_raw)
                live = parse_map(live_raw)
                match_kwargs: dict[str, Any] = {"mode": mode}
                if mode == "particle":
                    match_kwargs.update(
                        {
                            "n_particles": DEFAULT_PARTICLE_N_PARTICLES,
                            "n_min": DEFAULT_PARTICLE_N_MIN,
                            "max_rounds": DEFAULT_PARTICLE_MAX_ROUNDS,
                            "score_mode": DEFAULT_PARTICLE_SCORE_MODE,
                            "lf_sigma_px": DEFAULT_LF_SIGMA_PX,
                        }
                    )
                return walls_payload(golden, live, **match_kwargs)

            payload = await self.hass.async_add_executor_job(_build_payload)
            result = await client.ingest_live({**body, "match_payload": payload})
            match = result.get("match")
            if not isinstance(match, dict):
                _LOGGER.warning(
                    "Addon rematch returned no match (%s)", result.get("reason")
                )
                return

            transform = transform_from_result(match)
            async with self._op_lock:
                if self.live_rematch_suppressed:
                    return
                self.transform = transform
                if nonce is not None:
                    self._matched_live_nonce = nonce
                self.last_match_at = dt_util.utcnow()
                if self.navigation.busy:
                    self.navigation.update_planning_transform(transform)
                self._session_apply(
                    "match_update",
                    confidence=float(transform.confidence),
                    transform_hint=transform.to_dict(),
                )
                if not self._mission_ops_active:
                    if transform.confidence >= self.min_confidence_post:
                        self._session_apply(
                            "match_ok", confidence=float(transform.confidence)
                        )
                    else:
                        self._session_apply(
                            "match_weak", confidence=float(transform.confidence)
                        )
                await self.async_save()
                self._publish()
            _LOGGER.info(
                "Addon live-match applied reason=%s warm=%s conf=%.3f",
                result.get("reason"),
                result.get("warm_start"),
                transform.confidence,
            )
        except asyncio.CancelledError:
            raise
        except (AddonClientError, ValetudoApiError, ValueError) as err:
            _LOGGER.warning("Addon live-matching failed: %s", err, exc_info=True)
        except Exception as err:  # noqa: BLE001 — next poll can retry
            _LOGGER.warning("Addon live-matching failed: %s", err, exc_info=True)

    async def async_editor_payload(self, *, fetch_live: bool = True) -> dict[str, Any]:
        """Data for the Lovelace room editor / live matching card.

        Card poll feeds live fingerprint to the Addon; rematch is gated there
        (X/Y/Z / map reset). HA only supplies Valetudo maps as hands.
        """
        live_raw: dict[str, Any] | None = None
        if fetch_live:
            try:
                live_raw = await self._api.get_map()
            except ValetudoApiError as err:
                _LOGGER.debug("Live map unavailable for editor: %s", err)
        if self._editor_rematch_pending(live_raw) and live_raw is not None:
            self._schedule_editor_rematch(live_raw)
        from .const import DATA_MISSIONS
        from .fleet import asset_summaries

        missions_overview = None
        manager = self.hass.data.get(DATA_MISSIONS)
        if manager is not None:
            missions_overview = manager.overview()

        # Fusion preview + run compression are CPU-heavy — keep them off the
        # event loop so card polls / Update tab cannot freeze HA.
        fleet = asset_summaries(self.hass)
        snapshot = self._snapshot()
        entry_id = self.entry.entry_id
        title = self.entry.title
        golden_raw = self.golden_raw
        rooms = list(self.rooms)
        transform = self.transform
        vacuum_entity = self.vacuum_entity
        matched_live_nonce = self._matched_live_nonce

        if self._brain_ready():
            from .map_io import extract_path_golden_cm

            data = await self.addon_client.compute(
                "editor",
                {
                    "entry_id": entry_id,
                    "title": title,
                    "golden": golden_raw,
                    "rooms": [room.to_storage() for room in rooms],
                    "transform": (
                        {
                            "dx_cm": transform.dx_cm,
                            "dy_cm": transform.dy_cm,
                            "theta_rad": transform.theta_rad,
                            "confidence": transform.confidence,
                        }
                        if transform is not None
                        else None
                    ),
                    "live": live_raw,
                    "snapshot": snapshot,
                    "vacuum_entity": vacuum_entity,
                    "matched_live_nonce": matched_live_nonce,
                    "fleet": fleet,
                    "missions": missions_overview,
                },
            )
            data.pop("ok", None)
            # F33: live mission track is baseline-filtered (empty when idle).
            track: list[list[float]] = []
            if live_raw is not None and transform is not None:
                if manager is not None:
                    track = manager.live_mission_track_golden_cm(
                        entry_id, live_raw, transform
                    )
                else:
                    track = extract_path_golden_cm(live_raw, transform)
            data["mission_track_golden_cm"] = track
            return data

        raise ValetudoApiError(
            "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
        )
