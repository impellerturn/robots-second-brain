"""RobotsSecondBrain domain core (Addon brain) — no Valetudo HTTP here."""

from __future__ import annotations

__all__ = [
    "RobotIO",
    "RobotIOError",
    "FakeRobotIO",
    "AddonApp",
    "AddonConfig",
    "FakeBridgePair",
]

from rsb_core.addon_api import AddonApp, AddonConfig
from rsb_core.bridge import FakeBridgePair
from rsb_core.robot_io import FakeRobotIO, RobotIO, RobotIOError
