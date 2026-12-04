"""Adapter: existing ValetudoApi-like object → RobotIO (HA hands wiring)."""

from __future__ import annotations

from typing import Any

from rsb_core.robot_io import RobotIOError, RobotIOKind, _status_from_payload


class ValetudoRobotIO:
    """Wraps a Valetudo HTTP client without importing it (duck-typed)."""

    def __init__(self, api: Any, *, clear_timeout: float = 20.0) -> None:
        self._api = api
        self._clear_timeout = float(clear_timeout)
        # Optional credentials must not be copied onto this facade.
        if hasattr(self, "password"):
            delattr(self, "password")

    async def get_map(self) -> dict[str, Any]:
        try:
            return await self._api.get_map()
        except Exception as exc:  # noqa: BLE001
            raise RobotIOError(str(exc), kind=RobotIOKind.TIMEOUT) from exc

    async def get_state(self) -> str:
        try:
            raw = await self._api.get_state()
        except Exception as exc:  # noqa: BLE001
            raise RobotIOError(str(exc), kind=RobotIOKind.UNAVAILABLE) from exc
        return _status_from_payload(raw)

    async def goto(self, x_cm: float, y_cm: float) -> None:
        try:
            await self._api.goto(float(x_cm), float(y_cm))
        except Exception as exc:  # noqa: BLE001
            raise RobotIOError(str(exc), kind=RobotIOKind.REJECTED) from exc

    async def basic_control(self, action: str) -> None:
        try:
            await self._api.basic_control(action)
        except Exception as exc:  # noqa: BLE001
            raise RobotIOError(str(exc), kind=RobotIOKind.REJECTED) from exc

    async def start_zone_cleanup(self, rects: list[list[float]]) -> None:
        try:
            await self._api.start_zone_cleanup(rects)
        except Exception as exc:  # noqa: BLE001
            raise RobotIOError(str(exc), kind=RobotIOKind.REJECTED) from exc

    async def clear_motion(self, *, only_returning: bool = False) -> None:
        # Prefer shared helper when available (HA integration module).
        clear = getattr(self._api, "clear_robot_motion", None)
        if callable(clear):
            await clear(only_returning=only_returning)
            return
        try:
            from robots_second_brain.valetudo_api import clear_robot_motion

            await clear_robot_motion(
                self._api,
                timeout=self._clear_timeout,
                only_returning=only_returning,
            )
        except Exception as exc:  # noqa: BLE001
            raise RobotIOError(str(exc), kind=RobotIOKind.TIMEOUT) from exc
