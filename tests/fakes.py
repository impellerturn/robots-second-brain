"""Test doubles for Valetudo HTTP and HA storage."""

from __future__ import annotations

import asyncio
import copy
from typing import Any, Callable


class FakeStore:
    """In-memory stand-in for homeassistant.helpers.storage.Store."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self.data: dict[str, Any] | None = copy.deepcopy(initial) if initial else None
        self.fail_next_save = False
        self.save_calls = 0

    async def async_load(self) -> dict[str, Any] | None:
        return copy.deepcopy(self.data)

    async def async_save(self, payload: dict[str, Any]) -> None:
        self.save_calls += 1
        if self.fail_next_save:
            self.fail_next_save = False
            raise OSError("fake disk full")
        self.data = copy.deepcopy(payload)


class FakeValetudoApi:
    """Controllable Valetudo API for unit / race tests."""

    def __init__(self, map_data: dict[str, Any] | None = None) -> None:
        self.map_data = map_data
        self.state_value = "idle"
        self.goto_calls: list[tuple[float, float]] = []
        self.zone_calls: list[dict[str, Any]] = []
        self.basic_calls: list[str] = []
        self.fail_get_map = False
        self.fail_goto = False
        self.fail_zone = False
        self.auth_error = False
        self.busy_reject_goto = False
        self.fail_basic_start = False
        self.robot_cm: tuple[float, float] | None = None
        # After N successful gotos, replace map_data (legacy GoTo scan simulation).
        self.map_after_gotos: dict[str, Any] | None = None
        self.map_after_goto_count: int | None = None
        # After clean start + N get_map calls, replace map (F11 cleaning scan).
        self.map_after_start: dict[str, Any] | None = None
        self.map_after_start_get_maps: int | None = None
        self._gets_since_start = 0
        self._clean_started = False
        # Mid-flight controls for race / navigation tests.
        self.get_map_calls = 0
        self.fail_get_map_after: int | None = None
        self.clear_map_after_get: int | None = None
        self.goto_delay_seconds = 0.0
        self.hold_goto: asyncio.Event | None = None
        self.on_get_map: Callable[[], None] | None = None
        # V1 quirk: stop alone may leave going/returning; pause clears (F39).
        self.stubborn_after_stop = False

    async def get_map(self) -> dict[str, Any]:
        self.get_map_calls += 1
        if self.on_get_map:
            self.on_get_map()
        if self.auth_error:
            from robots_second_brain.valetudo_api import ValetudoApiError

            raise ValetudoApiError("401 unauthorized")
        if self.fail_get_map:
            from robots_second_brain.valetudo_api import ValetudoApiError

            raise ValetudoApiError("map fetch failed")
        if (
            self.fail_get_map_after is not None
            and self.get_map_calls >= self.fail_get_map_after
        ):
            from robots_second_brain.valetudo_api import ValetudoApiError

            raise ValetudoApiError("map fetch failed mid-wait")
        if (
            self.clear_map_after_get is not None
            and self.get_map_calls >= self.clear_map_after_get
        ):
            self.map_data = None
        if self.map_data is None:
            from robots_second_brain.valetudo_api import ValetudoApiError

            raise ValetudoApiError("no map")
        if (
            self._clean_started
            and self.map_after_start is not None
            and self.map_after_start_get_maps is not None
        ):
            self._gets_since_start += 1
            if self._gets_since_start >= self.map_after_start_get_maps:
                self.map_data = copy.deepcopy(self.map_after_start)
        data = copy.deepcopy(self.map_data)
        if self.robot_cm is not None:
            ents = data.setdefault("entities", [])
            robot = next((e for e in ents if e.get("type") == "robot_position"), None)
            if robot is None:
                ents.append(
                    {
                        "type": "robot_position",
                        "points": [self.robot_cm[0], self.robot_cm[1]],
                        "metaData": {"angle": 0},
                    }
                )
            else:
                robot["points"] = [self.robot_cm[0], self.robot_cm[1]]
        return data

    async def get_state(self) -> dict[str, Any]:
        return {"value": self.state_value}

    async def goto(self, x_cm: float, y_cm: float) -> None:
        if self.busy_reject_goto or self.state_value in {"cleaning", "busy"}:
            from robots_second_brain.valetudo_api import ValetudoApiError

            raise ValetudoApiError("goto rejected: robot busy")
        if self.fail_goto:
            from robots_second_brain.valetudo_api import ValetudoApiError

            raise ValetudoApiError("goto failed")
        self.goto_calls.append((float(x_cm), float(y_cm)))
        self.state_value = "going"
        if self.hold_goto is not None:
            await self.hold_goto.wait()
        if self.goto_delay_seconds:
            await asyncio.sleep(self.goto_delay_seconds)
        # Instant arrival for tests unless still held elsewhere
        self.robot_cm = (float(x_cm), float(y_cm))
        self.state_value = "idle"
        if (
            self.map_after_gotos is not None
            and self.map_after_goto_count is not None
            and len(self.goto_calls) >= self.map_after_goto_count
        ):
            self.map_data = copy.deepcopy(self.map_after_gotos)

    async def basic_control(self, action: str) -> None:
        if action == "start" and self.fail_basic_start:
            from robots_second_brain.valetudo_api import ValetudoApiError

            raise ValetudoApiError("start failed")
        self.basic_calls.append(action)
        if action == "start":
            self.state_value = "cleaning"
            self._clean_started = True
            self._gets_since_start = 0
        if action == "stop":
            if self.stubborn_after_stop and self.state_value in {
                "going",
                "moving",
                "returning",
                "cleaning",
            }:
                # Keep driving state — mirrors V1 needing pause to break out.
                pass
            else:
                self.state_value = "idle"
        if action == "pause":
            self.state_value = "paused"

    async def start_zone_cleanup(
        self, rectangles_cm: list[list[float]], *, iterations: int = 1
    ) -> None:
        if self.fail_zone:
            from robots_second_brain.valetudo_api import ValetudoApiError

            raise ValetudoApiError("zone clean failed")
        self.zone_calls.append({"rectangles": rectangles_cm, "iterations": iterations})
        self.state_value = "cleaning"
