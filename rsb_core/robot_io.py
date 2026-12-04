"""RobotIO — domain interface to the vacuum (no Valetudo credentials)."""

from __future__ import annotations

import asyncio
import copy
import math
from enum import Enum
from typing import Any, Protocol, runtime_checkable


class RobotIOKind(str, Enum):
    TIMEOUT = "timeout"
    REJECTED = "rejected"
    UNAVAILABLE = "unavailable"


class RobotIOError(Exception):
    """Structured failure from robot I/O (F40)."""

    def __init__(self, message: str, *, kind: RobotIOKind = RobotIOKind.REJECTED) -> None:
        super().__init__(message)
        self.kind = kind


_VALID_BASIC = frozenset({"start", "stop", "home", "pause"})
_MOTION_CLEARED = frozenset({"idle", "error", "paused", "docked", ""})


@runtime_checkable
class RobotIO(Protocol):
    """Only channel from rsb_core domain code to the physical robot."""

    async def get_map(self) -> dict[str, Any]: ...

    async def get_state(self) -> str: ...

    async def goto(self, x_cm: float, y_cm: float) -> None: ...

    async def basic_control(self, action: str) -> None: ...

    async def start_zone_cleanup(self, rects: list[list[float]]) -> None: ...

    async def clear_motion(self, *, only_returning: bool = False) -> None: ...


def _status_from_payload(payload: Any) -> str:
    if isinstance(payload, str):
        return payload.strip().lower()
    if isinstance(payload, dict):
        status = payload.get("status") or payload.get("value") or ""
        if isinstance(status, dict):
            return str(status.get("value") or "").strip().lower()
        return str(status).strip().lower()
    return str(payload or "").strip().lower()


def _is_returning(status: str) -> bool:
    return status in {"returning", "returning_home", "docking"} or "return" in status


class FakeRobotIO:
    """In-memory RobotIO for unit / katalog tests (F40)."""

    def __init__(
        self,
        map_data: dict[str, Any] | None = None,
        *,
        timeout_budget_s: float = 20.0,
        clear_poll_s: float = 0.0,
        max_map_bytes: int | None = None,
    ) -> None:
        if timeout_budget_s < 0:
            raise ValueError("timeout_budget_s must be >= 0")
        self._closed = False
        self._lock = asyncio.Lock()
        self.timeout_budget_s = float(timeout_budget_s)
        self.clear_poll_s = float(clear_poll_s)
        self.max_map_bytes = max_map_bytes
        self.map_data: dict[str, Any] = copy.deepcopy(map_data) if map_data else {
            "pixelSize": 5,
            "layers": [{"type": "floor", "pixels": [0, 0, 1, 0]}],
        }
        self.state_value = "idle"
        self.stubborn_after_stop = False
        self.fail_get_map_timeout = False
        self.fail_unavailable = False
        self.goto_calls: list[tuple[float, float]] = []
        self.basic_calls: list[str] = []
        self.zone_calls: list[list[list[float]]] = []
        self.clear_calls: list[dict[str, Any]] = []
        self._ops: list[str] = []

    def close(self) -> None:
        self._closed = True

    def _ensure_open(self) -> None:
        if self._closed or self.fail_unavailable:
            raise RobotIOError("robot unavailable", kind=RobotIOKind.UNAVAILABLE)

    async def get_map(self) -> dict[str, Any]:
        async with self._lock:
            self._ensure_open()
            self._ops.append("get_map")
            if self.fail_get_map_timeout:
                raise RobotIOError("get_map timeout", kind=RobotIOKind.TIMEOUT)
            payload = copy.deepcopy(self.map_data)
            if "layers" not in payload:
                raise RobotIOError("map missing layers", kind=RobotIOKind.REJECTED)
            if self.max_map_bytes is not None:
                # Cheap size guard for tests (stringified length).
                if len(str(payload)) > self.max_map_bytes:
                    raise RobotIOError("map too large", kind=RobotIOKind.REJECTED)
            return payload

    async def get_state(self) -> str:
        async with self._lock:
            self._ensure_open()
            self._ops.append("get_state")
            return str(self.state_value)

    async def goto(self, x_cm: float, y_cm: float) -> None:
        async with self._lock:
            self._ensure_open()
            if not math.isfinite(float(x_cm)) or not math.isfinite(float(y_cm)):
                raise RobotIOError("goto coords must be finite", kind=RobotIOKind.REJECTED)
            self._ops.append("goto")
            self.goto_calls.append((float(x_cm), float(y_cm)))
            self.state_value = "going"

    async def basic_control(self, action: str) -> None:
        async with self._lock:
            self._ensure_open()
            act = str(action or "").strip().lower()
            if act not in _VALID_BASIC:
                raise RobotIOError(f"unknown basic_control action: {action!r}", kind=RobotIOKind.REJECTED)
            self._ops.append(f"basic:{act}")
            self.basic_calls.append(act)
            if act == "stop":
                if self.stubborn_after_stop and self.state_value in {"going", "returning"}:
                    # Leave motion status; pause must clear (F39/F40).
                    return
                self.state_value = "idle"
            elif act == "pause":
                self.state_value = "paused"
            elif act == "home":
                self.state_value = "returning"
            elif act == "start":
                self.state_value = "cleaning"

    async def start_zone_cleanup(self, rects: list[list[float]]) -> None:
        async with self._lock:
            self._ensure_open()
            if not isinstance(rects, list):
                raise RobotIOError("zone rects must be a list", kind=RobotIOKind.REJECTED)
            if not rects:
                raise RobotIOError("zone clean needs at least one rectangle", kind=RobotIOKind.REJECTED)
            normalized: list[list[float]] = []
            for rect in rects:
                if not isinstance(rect, (list, tuple)) or len(rect) != 4:
                    raise RobotIOError(f"rectangle needs 4 values, got {rect!r}", kind=RobotIOKind.REJECTED)
                x1, y1, x2, y2 = (float(v) for v in rect)
                if x1 > x2:
                    x1, x2 = x2, x1
                if y1 > y2:
                    y1, y2 = y2, y1
                normalized.append([x1, y1, x2, y2])
            self._ops.append("zone")
            self.zone_calls.append(normalized)
            self.state_value = "cleaning"

    async def clear_motion(self, *, only_returning: bool = False) -> None:
        """Stop then pause until idle/paused/docked/error (mirrors F39 semantics)."""
        self._ensure_open()
        self.clear_calls.append({"only_returning": bool(only_returning)})
        deadline = asyncio.get_running_loop().time() + self.timeout_budget_s
        used_pause = False
        while asyncio.get_running_loop().time() <= deadline:
            status = await self.get_state()
            if status in _MOTION_CLEARED:
                return
            if only_returning and not _is_returning(status) and status != "docked":
                return
            await self.basic_control("pause" if used_pause else "stop")
            used_pause = True
            if self.clear_poll_s > 0:
                await asyncio.sleep(self.clear_poll_s)
            else:
                await asyncio.sleep(0)
        raise RobotIOError("clear_motion deadline exceeded", kind=RobotIOKind.TIMEOUT)


def assert_robot_io(obj: Any) -> RobotIO:
    """Runtime check that *obj* satisfies RobotIO (F40-S11)."""
    required = (
        "get_map",
        "get_state",
        "goto",
        "basic_control",
        "start_zone_cleanup",
        "clear_motion",
    )
    for name in required:
        if not callable(getattr(obj, name, None)):
            raise TypeError(f"object is not RobotIO: missing {name}")
    return obj  # type: ignore[return-value]
