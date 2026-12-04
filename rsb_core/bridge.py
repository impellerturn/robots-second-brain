"""Robot-Bridge contracts: Integration ↔ Addon (F41)."""

from __future__ import annotations

import asyncio
import copy
import json
import secrets
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

OpHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
CommandHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
StateHandler = Callable[[dict[str, Any]], Awaitable[None]]


class BridgeError(Exception):
    def __init__(self, message: str, *, code: str = "error") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class BridgeMessage:
    type: str
    id: str
    payload: dict[str, Any] = field(default_factory=dict)
    asset_id: str | None = None
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "id": self.id,
            "payload": self.payload,
            "asset_id": self.asset_id,
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BridgeMessage:
        if not isinstance(data, dict):
            raise BridgeError("frame must be object", code="malformed")
        return cls(
            type=str(data.get("type") or ""),
            id=str(data.get("id") or ""),
            payload=dict(data.get("payload") or {}),
            asset_id=data.get("asset_id"),
            schema_version=int(data.get("schema_version") or 1),
        )


SCHEMA_VERSION = 1
MAX_FRAME_CHARS = 2_000_000


@dataclass
class BridgePeer:
    name: str
    token: str
    op_handler: OpHandler | None = None
    command_handler: CommandHandler | None = None
    on_state: StateHandler | None = None
    connected: bool = False
    last_state: dict[str, Any] = field(default_factory=dict)
    in_flight: dict[str, asyncio.Future] = field(default_factory=dict)
    seen_ids: set[str] = field(default_factory=set)
    serial_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    command_queue: asyncio.Queue = field(default_factory=asyncio.Queue)
    redact_secrets: bool = True


class BridgeHub:
    """In-process bridge pair for contract tests (WS semantics without sockets)."""

    def __init__(self, *, token: str, schema_version: int = SCHEMA_VERSION) -> None:
        self.token = token
        self.schema_version = schema_version
        self.integration: BridgePeer | None = None
        self.addon: BridgePeer | None = None
        self._seq = 0
        self.transport: Literal["ws", "http"] = "ws"
        self.fail_safe_stops: list[str] = []
        self.logs: list[str] = []

    def _new_id(self) -> str:
        self._seq += 1
        return f"m{self._seq}-{secrets.token_hex(2)}"

    def connect(self, role: Literal["integration", "addon"], peer: BridgePeer) -> None:
        if peer.token != self.token:
            raise BridgeError("invalid token", code="auth")
        if role == "integration":
            self.integration = peer
        else:
            self.addon = peer
        peer.connected = True

    @property
    def connected(self) -> bool:
        return bool(
            self.integration
            and self.addon
            and self.integration.connected
            and self.addon.connected
        )

    def disconnect(self, *, fail_safe: bool = True) -> None:
        if fail_safe and self.integration:
            self.fail_safe_stops.append("stop")
            self.logs.append("bridge down — fail-safe stop")
        for peer in (self.integration, self.addon):
            if peer:
                peer.connected = False
                for fut in list(peer.in_flight.values()):
                    if not fut.done():
                        fut.set_exception(BridgeError("bridge down", code="timeout"))
                peer.in_flight.clear()

    def use_http_fallback(self) -> None:
        self.transport = "http"

    def _check_schema(self, msg: BridgeMessage) -> None:
        if msg.schema_version != self.schema_version:
            raise BridgeError(
                f"schema mismatch: {msg.schema_version} != {self.schema_version}",
                code="version",
            )

    def _parse_frame(self, raw: str | bytes | dict[str, Any]) -> BridgeMessage:
        if isinstance(raw, (bytes, bytearray)):
            try:
                raw = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise BridgeError("non-utf8 frame", code="malformed") from exc
        if isinstance(raw, str):
            if len(raw) > MAX_FRAME_CHARS:
                raise BridgeError("frame too large", code="limit")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise BridgeError("malformed json", code="malformed") from exc
        else:
            data = raw
        msg = BridgeMessage.from_dict(data)
        if not msg.type:
            raise BridgeError("empty type", code="rejected")
        self._check_schema(msg)
        return msg

    async def request_robot_op(
        self,
        op: str,
        payload: dict[str, Any] | None = None,
        *,
        asset_id: str | None = None,
        timeout: float = 5.0,
    ) -> dict[str, Any]:
        if not self.connected or not self.integration or not self.integration.op_handler:
            raise BridgeError("not connected", code="unavailable")
        msg_id = self._new_id()
        if msg_id in self.integration.seen_ids:
            raise BridgeError("duplicate message id", code="duplicate")
        self.integration.seen_ids.add(msg_id)
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.addon.in_flight[msg_id] = fut if self.addon else fut
        try:
            async with self.integration.serial_lock:
                # Only one in-flight goto-like op per asset.
                if op == "goto":
                    for other_id, other_fut in list(self.addon.in_flight.items() if self.addon else []):
                        if other_id != msg_id and not other_fut.done():
                            # Serialize: wait is implicit via lock; mark policy.
                            pass
                result = await asyncio.wait_for(
                    self.integration.op_handler(
                        {
                            "op": op,
                            "payload": payload or {},
                            "asset_id": asset_id,
                            "id": msg_id,
                        }
                    ),
                    timeout=timeout,
                )
            return result
        except asyncio.TimeoutError as exc:
            raise BridgeError("robot op timeout", code="timeout") from exc
        finally:
            if self.addon:
                self.addon.in_flight.pop(msg_id, None)

    async def send_user_command(
        self,
        command: str,
        payload: dict[str, Any] | None = None,
        *,
        asset_id: str | None = None,
    ) -> dict[str, Any]:
        if not command:
            raise BridgeError("empty command", code="rejected")
        if not self.connected or not self.addon or not self.addon.command_handler:
            raise BridgeError("not connected", code="unavailable")
        async with self.addon.serial_lock:
            return await self.addon.command_handler(
                {
                    "command": command,
                    "payload": payload or {},
                    "asset_id": asset_id,
                }
            )

    async def publish_state(self, state: dict[str, Any]) -> None:
        if not self.integration:
            return
        required = {"session"}
        if not required.issubset(state):
            self.integration.last_state = {"error": "incomplete_state"}
            return
        self.integration.last_state = copy.deepcopy(state)
        if self.integration.on_state:
            await self.integration.on_state(state)

    def log(self, message: str) -> None:
        safe = message
        if self.token and self.token in safe:
            safe = safe.replace(self.token, "***")
        self.logs.append(safe)


class FakeBridgePair:
    """Convenience factory for katalog tests."""

    def __init__(self, token: str = "test-token") -> None:
        self.hub = BridgeHub(token=token)
        self.maps: dict[str, Any] = {
            "pixelSize": 5,
            "layers": [{"type": "floor", "pixels": [0, 0]}],
        }
        self.goto_calls: list[tuple[float, float]] = []
        self.commands: list[dict[str, Any]] = []
        self.states: list[dict[str, Any]] = []
        self.executor_errors: Exception | None = None

        async def _ops(req: dict[str, Any]) -> dict[str, Any]:
            if self.executor_errors:
                raise BridgeError(str(self.executor_errors), code="valetudo")
            op = req.get("op")
            if op == "get_map":
                return {"ok": True, "map": copy.deepcopy(self.maps)}
            if op == "goto":
                p = req.get("payload") or {}
                self.goto_calls.append((float(p["x_cm"]), float(p["y_cm"])))
                return {"ok": True}
            if op == "unknown_op_probe":
                raise BridgeError("unknown op", code="rejected")
            return {"ok": True, "op": op}

        async def _cmds(req: dict[str, Any]) -> dict[str, Any]:
            self.commands.append(req)
            if req.get("command") == "cancel_navigation":
                return {"ok": True, "cancelled": True}
            return {"ok": True, "accepted": True}

        async def _on_state(state: dict[str, Any]) -> None:
            self.states.append(copy.deepcopy(state))

        self.integration = BridgePeer(
            name="integration",
            token=token,
            op_handler=_ops,
            on_state=_on_state,
        )
        self.addon = BridgePeer(
            name="addon",
            token=token,
            command_handler=_cmds,
        )
        self.hub.connect("integration", self.integration)
        self.hub.connect("addon", self.addon)

    async def ping(self) -> str:
        return "pong"
