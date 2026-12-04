"""Execute Addon→HA robot-ops against Valetudo (F41/F43)."""

from __future__ import annotations

import logging
from typing import Any

from .valetudo_api import ValetudoApi, ValetudoApiError, clear_robot_motion

_LOGGER = logging.getLogger(__name__)


class RobotOpsExecutor:
    """HA-side handler for Bridge robot-ops (Valetudo stays here)."""

    def __init__(self, api: ValetudoApi) -> None:
        self._api = api

    async def handle(self, op: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        try:
            if op == "get_map":
                return {"ok": True, "map": await self._api.get_map()}
            if op == "get_state":
                return {"ok": True, "state": await self._api.get_state()}
            if op == "goto":
                await self._api.goto(float(payload["x_cm"]), float(payload["y_cm"]))
                return {"ok": True}
            if op == "basic_control":
                await self._api.basic_control(str(payload.get("action") or ""))
                return {"ok": True}
            if op == "start_zone_cleanup":
                await self._api.start_zone_cleanup(list(payload.get("rects") or []))
                return {"ok": True}
            if op == "clear_motion":
                await clear_robot_motion(
                    self._api,
                    only_returning=bool(payload.get("only_returning", False)),
                )
                return {"ok": True}
            return {"ok": False, "error": f"unknown op: {op}"}
        except ValetudoApiError as exc:
            _LOGGER.warning("robot op %s failed: %s", op, exc)
            return {"ok": False, "error": str(exc)}
        except (KeyError, TypeError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
