"""Thin HA integration proxy contracts (F43) — no domain routing here."""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, field
from typing import Any

from rsb_core.addon_api import AddonApp, CommandError
from rsb_core.bridge import BridgeError, FakeBridgePair
from rsb_core.robot_io import FakeRobotIO, RobotIO, RobotIOError

_LOGGER = logging.getLogger(__name__)

# Public HA service names that must remain stable for the card.
STABLE_SERVICES = frozenset(
    {
        "navigate_to_point",
        "navigate_to_room",
        "return_to_dock",
        "cancel_navigation",
        "clean_rooms",
        "save_golden_map",
        "pause_action",
        "resume_action",
    }
)

CARD_CUSTOM_ELEMENT = "robots-second-brain-card"


@dataclass
class ProxyConfig:
    valetudo_host: str
    valetudo_username: str
    valetudo_password: str
    vacuum_entity_id: str
    addon_url: str | None = "http://127.0.0.1:8099"
    addon_token: str | None = "cmd-token"
    bridge_token: str = "test-token"

    def validate(self) -> None:
        if not self.vacuum_entity_id:
            raise ValueError("vacuum_entity_id required")
        if not self.addon_url:
            raise ValueError("addon_url required (or supervisor discovery)")


@dataclass
class ValetudoExecutor:
    """Runs Bridge robot-ops against a RobotIO (Valetudo stays in HA)."""

    robot: RobotIO
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def handle_op(self, req: dict[str, Any]) -> dict[str, Any]:
        op = req.get("op")
        payload = req.get("payload") or {}
        self.calls.append({"op": op, "payload": copy.deepcopy(payload)})
        try:
            if op == "get_map":
                return {"ok": True, "map": await self.robot.get_map()}
            if op == "get_state":
                return {"ok": True, "state": await self.robot.get_state()}
            if op == "goto":
                await self.robot.goto(float(payload["x_cm"]), float(payload["y_cm"]))
                return {"ok": True}
            if op == "basic_control":
                await self.robot.basic_control(str(payload.get("action") or ""))
                return {"ok": True}
            if op == "start_zone_cleanup":
                await self.robot.start_zone_cleanup(list(payload.get("rects") or []))
                return {"ok": True}
            if op == "clear_motion":
                await self.robot.clear_motion(
                    only_returning=bool(payload.get("only_returning", False))
                )
                return {"ok": True}
            raise BridgeError(f"unknown op: {op}", code="rejected")
        except RobotIOError as exc:
            raise BridgeError(str(exc), code=exc.kind.value) from exc


@dataclass
class AddonProxy:
    """HA-side proxy: services/WS → Addon; mirrors state into entities."""

    config: ProxyConfig
    addon: AddonApp | None = None
    bridge: FakeBridgePair | None = None
    executor: ValetudoExecutor | None = None
    entity_state: dict[str, Any] = field(default_factory=lambda: {"phase": "unknown"})
    last_editor: dict[str, Any] | None = None
    unloaded: bool = False
    reconnect_attempts: int = 0
    max_reconnect_backoff_s: float = 30.0

    def __post_init__(self) -> None:
        self.config.validate()
        if self.bridge is None:
            self.bridge = FakeBridgePair(token=self.config.bridge_token)
        if self.executor is None:
            self.executor = ValetudoExecutor(robot=FakeRobotIO())
            # Wire executor into bridge integration peer.
            self.bridge.integration.op_handler = self.executor.handle_op
        if self.addon is None:
            from rsb_core.addon_api import AddonConfig

            self.addon = AddonApp(
                config=AddonConfig(
                    match_backend="embedded",
                    bridge_token=self.config.bridge_token,
                    auth_token=self.config.addon_token,
                ),
                bridge=self.bridge,
            )

    def _ensure(self) -> None:
        if self.unloaded:
            raise CommandError("integration unloaded", status=503)
        if self.addon is None or not self.bridge or not self.bridge.hub.connected:
            self.entity_state = {"phase": "unavailable", "error": "addon unreachable"}
            raise CommandError("addon unreachable", status=503)

    def call_service(self, service: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        self._ensure()
        assert self.addon is not None
        if service not in STABLE_SERVICES:
            raise CommandError(f"unknown service {service}", status=400)
        # Critical: never fall back to local plan_route.
        if service == "return_to_dock":
            # Must not call vacuum.return_to_base — proxy only.
            return self.addon.handle(
                "POST",
                "/v1/commands/return_to_dock",
                body=data or {},
                headers={"Authorization": f"Bearer {self.config.addon_token}"},
            )
        path = f"/v1/commands/{service}"
        try:
            return self.addon.handle(
                "POST",
                path,
                body=data or {},
                headers={"Authorization": f"Bearer {self.config.addon_token}"},
            )
        except CommandError:
            raise

    def get_editor(self) -> dict[str, Any]:
        self._ensure()
        assert self.addon is not None
        try:
            payload = self.addon.get_editor()
        except Exception as exc:  # noqa: BLE001
            raise CommandError(f"editor timeout: {exc}", status=504) from exc
        self.last_editor = payload
        return payload

    def apply_state_feed(self, state: dict[str, Any]) -> None:
        if not isinstance(state, dict) or "session" not in state:
            # Keep last-good / mark unknown — no traceback loop.
            if "phase" not in self.entity_state:
                self.entity_state = {"phase": "unknown"}
            return
        session = state.get("session") or {}
        self.entity_state = {
            "phase": session.get("phase", "unknown"),
            "navigation": state.get("navigation"),
            "match": state.get("match"),
        }

    def redact(self, text: str) -> str:
        out = text
        if self.config.valetudo_password:
            out = out.replace(self.config.valetudo_password, "***")
        if self.config.addon_token:
            out = out.replace(self.config.addon_token, "***")
        return out

    def unload(self) -> None:
        if self.bridge:
            self.bridge.hub.disconnect(fail_safe=True)
        self.unloaded = True
        self.entity_state = {"phase": "unavailable"}

    def reload_options(self, *, addon_token: str | None = None, bridge_token: str | None = None) -> None:
        if addon_token:
            self.config.addon_token = addon_token
        if bridge_token:
            self.config.bridge_token = bridge_token
        self.reconnect_attempts += 1
        backoff = min(2**self.reconnect_attempts, self.max_reconnect_backoff_s)
        _LOGGER.debug("reconnect backoff %s", backoff)
        # Re-bind pair with new token.
        self.bridge = FakeBridgePair(token=self.config.bridge_token)
        self.executor = ValetudoExecutor(robot=FakeRobotIO())
        self.bridge.integration.op_handler = self.executor.handle_op
        from rsb_core.addon_api import AddonConfig

        self.addon = AddonApp(
            config=AddonConfig(
                match_backend="embedded",
                bridge_token=self.config.bridge_token,
                auth_token=self.config.addon_token,
            ),
            bridge=self.bridge,
        )
        self.unloaded = False

    @staticmethod
    def coordinator_imports_plan_route(coordinator_src: str) -> bool:
        """After cutover this must be False (domain lives in addon)."""
        return "plan_route" in coordinator_src and "NavigationController" in coordinator_src
