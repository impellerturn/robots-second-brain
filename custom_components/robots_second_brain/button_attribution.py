"""Tell a button on the robot apart from stops we sent ourselves.

``paused`` and ``returning`` are only statuses. The same words appear when
this software sends stop/pause/home, when the robot heads for the dock after
a zone, and when a person presses a button. The mark records the command we
sent. A status that the mark explains is ours. Anything else during an open
drive or zone is the button.
"""

from __future__ import annotations

import time
from typing import Callable

from .valetudo_api import is_returning_to_station

SELF_COMMAND_SECONDS = 15.0
MOTION_COMMAND_SECONDS = 8.0
DOCK_GRACE_SECONDS = 20.0

_OURS_PAUSE = frozenset({"paused", "idle", "error"})
_BUSY = frozenset({"going", "moving", "cleaning"})


class ButtonAttribution:
    """In-memory command mark for one vacuum."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.monotonic
        self._mark = ""
        self._mark_until = 0.0
        self._dock_grace_until = 0.0
        self._saw_busy = False
        self.user_pause = False
        self.user_home = False

    def note_self_command(self, action: str, *, seconds: float = SELF_COMMAND_SECONDS) -> None:
        """Remember pause/stop/home we just sent."""
        action = str(action or "")
        if action == "start":
            self.note_motion()
            return
        if action not in {"pause", "stop", "home"}:
            return
        self._mark = action
        self._mark_until = self._clock() + float(seconds)

    def note_motion(self, *, seconds: float = MOTION_COMMAND_SECONDS) -> None:
        """A GoTo, start, or zone we just sent. Leftover pause is still ours
        until the robot is actually moving again."""
        self._mark = "motion"
        self._mark_until = self._clock() + float(seconds)

    def mark_open(self) -> bool:
        return self._clock() < self._mark_until

    def begin_dock_grace(self, seconds: float = DOCK_GRACE_SECONDS) -> None:
        """Robot may dock on its own right after a zone we started."""
        self._dock_grace_until = self._clock() + float(seconds)

    def dock_grace_open(self) -> bool:
        return self._clock() < self._dock_grace_until

    def begin_activity(self) -> None:
        """New drive or zone. A pause the person already holds stays held."""
        self._saw_busy = False
        self.user_home = False

    def _clear_mark(self) -> None:
        self._mark = ""
        self._mark_until = 0.0

    def _explains(self, value: str, flag: str) -> bool:
        if not self.mark_open():
            return False
        returning = is_returning_to_station(value, flag) or value == "docked"
        if self._mark in {"pause", "stop"} and value in _OURS_PAUSE:
            return True
        if self._mark == "stop" and (returning or value == "paused"):
            return True
        if self._mark == "home" and returning:
            return True
        if self._mark == "motion" and value in {"paused", "idle"}:
            return True
        return False

    def observe(
        self,
        value: str,
        flag: str = "",
        *,
        activity_open: bool,
        expect_robot_dock: bool = False,
    ) -> str:
        """ours | robot_dock | user_pause | user_resume | user_home | none."""
        value = str(value or "")
        flag = str(flag or "")
        if value in _BUSY:
            self._saw_busy = True
            if self._mark in {"motion", "pause", "stop", "home"}:
                self._clear_mark()
        if self._explains(value, flag):
            return "ours"

        returning = is_returning_to_station(value, flag) or value == "docked"
        robot_dock = bool(expect_robot_dock or self.dock_grace_open())
        if returning and robot_dock:
            return "robot_dock"

        if not activity_open:
            return "none"

        if value == "paused":
            self._saw_busy = True
            if not self.user_pause:
                self.user_pause = True
                return "user_pause"
            return "user_pause_held"

        if returning and value != "docked":
            self.user_home = True
            return "user_home"
        if value == "docked" and self._saw_busy:
            self.user_home = True
            return "user_home"

        if self.user_pause and value in _BUSY:
            self.user_pause = False
            return "user_resume"
        return "none"
