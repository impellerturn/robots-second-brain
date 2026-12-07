"""F47 — Session-Integrität nach manuellem Tragen → F11-Einstieg."""

from __future__ import annotations

import inspect
import math
from pathlib import Path

import pytest

from rsb_core.brain.const import (
    DEFAULT_SESSION_DOCK_DISAGREE_CM,
    DEFAULT_SESSION_DOCKED_AWAY_CM,
)
from rsb_core.brain.session_integrity import (
    REASON_DOCK_DISAGREE,
    REASON_DOCKED_AWAY,
    REASON_OK,
    REASON_WEAK_REMATCH,
    check_session_integrity,
    is_docked_status,
)
from rsb_core.brain.transform import MapTransform
from rsb_core.compute import ComputeError, run_compute
from tests.katalog_registry import case

ROOT = Path(__file__).resolve().parents[2]


def _identity(conf: float = 0.95) -> MapTransform:
    return MapTransform(0.0, 0.0, 0.0, conf)


def _shifted(dx: float = 200.0, conf: float = 0.95) -> MapTransform:
    return MapTransform(dx, 0.0, 0.0, conf)


def _raw_with_charger(
    *,
    robot_cm: tuple[float, float] = (50.0, 50.0),
    charger_cm: tuple[float, float] = (50.0, 50.0),
) -> dict:
    floor: list[int] = []
    for x in range(0, 40):
        for y in range(0, 40):
            floor.extend([x, y, 1])
    return {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 128, "y": 128},
        "pixelSize": 5,
        "layers": [
            {
                "type": "floor",
                "compressedPixels": floor,
                "dimensions": {"pixelCount": len(floor) // 3},
                "metaData": {},
            }
        ],
        "entities": [
            {
                "type": "robot_position",
                "points": [robot_cm[0], robot_cm[1]],
                "metaData": {"angle": 0},
            },
            {
                "type": "charger_location",
                "points": [charger_cm[0], charger_cm[1]],
                "metaData": {},
            },
        ],
    }


@case("F47-G01")
def _(ctx):
    result = check_session_integrity(
        robot_cm=(50.0, 50.0),
        live_chargers_cm=[(50.0, 50.0)],
        golden_chargers_cm=[(50.0, 50.0)],
        transform=_identity(),
        status_value="docked",
    )
    assert result.ok is True
    assert result.reason == REASON_OK


@case("F47-G02")
def _(ctx):
    # Forced rematch policy: high confidence + integrity ok ⇒ no F11.
    transform = _identity(0.92)
    integrity = check_session_integrity(
        robot_cm=(10.0, 10.0),
        live_chargers_cm=[(10.0, 10.0)],
        golden_chargers_cm=[(10.0, 10.0)],
        transform=transform,
        status_value="docked",
    )
    assert integrity.ok and transform.confidence >= 0.6


@case("F47-G03")
def _(ctx):
    result = check_session_integrity(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[(100.0, 0.0)],
        golden_chargers_cm=[(100.0, 0.0)],
        transform=_identity(),
        status_value="docked",
    )
    assert result.ok is False
    assert result.reason == REASON_DOCKED_AWAY
    assert result.distance_cm is not None and result.distance_cm >= 80.0


@case("F47-G04")
def _(ctx):
    result = check_session_integrity(
        robot_cm=(50.0, 50.0),
        live_chargers_cm=[(50.0, 50.0)],
        golden_chargers_cm=[(50.0, 50.0)],
        transform=_shifted(200.0),
        status_value="idle",
    )
    assert result.ok is False
    assert result.reason == REASON_DOCK_DISAGREE
    assert result.distance_cm is not None and result.distance_cm >= 150.0


@case("F47-G05")
def _(ctx):
    # Contract: recovery clears transform + nonce fields (coordinator helper names).
    src = (ROOT / "custom_components/robots_second_brain/coordinator.py").read_text(
        encoding="utf-8"
    )
    assert "_async_clear_match_state" in src
    assert "self.transform = None" in src
    assert "self._matched_live_nonce = None" in src


@case("F47-G06")
def _(ctx):
    src = (ROOT / "custom_components/robots_second_brain/coordinator.py").read_text(
        encoding="utf-8"
    )
    # Integrity fail path must call existing F11, not a custom wipe waiter.
    assert "async_scan_until_matchable" in src
    assert "async_reset_live_map_via_clean" not in src
    assert "scan_if_needed" in src
    assert "_async_session_integrity" in src


@case("F47-G07")
def _(ctx):
    # No chargers ⇒ rules 1/2 silent.
    result = check_session_integrity(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[],
        golden_chargers_cm=[],
        transform=_shifted(500.0),
        status_value="docked",
    )
    assert result.ok is True


@case("F47-G08")
def _(ctx):
    result = check_session_integrity(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[(200.0, 0.0)],
        golden_chargers_cm=[(200.0, 0.0)],
        transform=_identity(),
        status_value="idle",
    )
    assert result.ok is True
    assert result.reason == REASON_OK


@case("F47-G09")
def _(ctx):
    live = _raw_with_charger(robot_cm=(50.0, 50.0), charger_cm=(50.0, 50.0))
    golden = _raw_with_charger(robot_cm=(50.0, 50.0), charger_cm=(50.0, 50.0))
    out = run_compute(
        "session_integrity",
        {
            "live": live,
            "golden": golden,
            "transform": _identity().to_dict(),
            "status_value": "docked",
        },
    )
    assert out["ok"] is True
    assert out["integrity_ok"] is True
    assert out["reason"] == REASON_OK


@case("F47-G10")
def _(ctx):
    # F11 success path already stores the last match transform (existing contract).
    src = (ROOT / "custom_components/robots_second_brain/coordinator.py").read_text(
        encoding="utf-8"
    )
    assert "async_scan_until_matchable" in src
    scan = (ROOT / "custom_components/robots_second_brain/scan_match.py").read_text(
        encoding="utf-8"
    )
    assert "basic_control" in scan and "start" in scan


@case("F47-S01")
def _(ctx):
    with pytest.raises(ValueError, match="docked_away"):
        check_session_integrity(
            robot_cm=(0.0, 0.0),
            live_chargers_cm=[(0.0, 0.0)],
            golden_chargers_cm=[(0.0, 0.0)],
            transform=_identity(),
            docked_away_cm=-1.0,
        )


@case("F47-S02")
def _(ctx):
    with pytest.raises(ValueError, match="dock_disagree"):
        check_session_integrity(
            robot_cm=(0.0, 0.0),
            live_chargers_cm=[(0.0, 0.0)],
            golden_chargers_cm=[(0.0, 0.0)],
            transform=_identity(),
            dock_disagree_cm=-0.1,
        )


@case("F47-S03")
def _(ctx):
    result = check_session_integrity(
        robot_cm=(50.0, 50.0),
        live_chargers_cm=[(50.0, 50.0)],
        golden_chargers_cm=[(250.0, 50.0)],
        transform=None,
        status_value="idle",
    )
    assert result.ok is True
    assert result.reason != REASON_DOCK_DISAGREE


@case("F47-S04")
def _(ctx):
    result = check_session_integrity(
        robot_cm=None,
        live_chargers_cm=[(0.0, 0.0)],
        golden_chargers_cm=[(0.0, 0.0)],
        transform=_identity(),
        status_value="docked",
    )
    assert result.ok is True


@case("F47-S05")
def _(ctx):
    result = check_session_integrity(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[(80.0, 0.0)],
        golden_chargers_cm=[(80.0, 0.0)],
        transform=_identity(),
        status_value="docked",
    )
    assert result.ok is False
    assert result.reason == REASON_DOCKED_AWAY


@case("F47-S06")
def _(ctx):
    result = check_session_integrity(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[(0.0, 0.0)],
        golden_chargers_cm=[(0.0, 0.0)],
        transform=_shifted(150.0),
        status_value="idle",
    )
    assert result.ok is False
    assert result.reason == REASON_DOCK_DISAGREE


@case("F47-S07")
def _(ctx):
    result = check_session_integrity(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[(79.0, 0.0)],
        golden_chargers_cm=[(79.0, 0.0)],
        transform=_identity(),
        status_value="docked",
    )
    assert result.ok is True


@case("F47-S08")
def _(ctx):
    result = check_session_integrity(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[(0.0, 0.0)],
        golden_chargers_cm=[(0.0, 0.0)],
        transform=_shifted(149.0),
        status_value="idle",
    )
    assert result.ok is True


@case("F47-S09")
def _(ctx):
    # Nearest live charger for docked-away.
    result = check_session_integrity(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[(200.0, 0.0), (50.0, 0.0)],
        golden_chargers_cm=[(50.0, 0.0)],
        transform=_identity(),
        status_value="docked",
    )
    assert result.ok is True


@case("F47-S10")
def _(ctx):
    assert REASON_WEAK_REMATCH == "weak_after_forced_rematch"
    src = (ROOT / "custom_components/robots_second_brain/coordinator.py").read_text(
        encoding="utf-8"
    )
    assert "weak_after_forced_rematch" in src


@case("F47-S11")
def _(ctx):
    src = (ROOT / "custom_components/robots_second_brain/coordinator.py").read_text(
        encoding="utf-8"
    )
    # Lightweight path: without scan_if_needed, cached good match may return early.
    assert "if scan_if_needed:" in src
    ensure = src.split("async def _ensure_match")[1].split("async def ")[0]
    assert "return transform" in ensure


@case("F47-S12")
def _(ctx):
    # Policy: nav timeout alone must not mention F47 integrity escalation.
    missions = (ROOT / "custom_components/robots_second_brain/missions.py").read_text(
        encoding="utf-8"
    )
    assert "session_integrity" not in missions
    assert "weak_after_forced_rematch" not in missions


@case("F47-S13")
def _(ctx):
    nav = (ROOT / "custom_components/robots_second_brain/navigation.py").read_text(
        encoding="utf-8"
    )
    assert "session_integrity" not in nav
    assert "async_scan_until_matchable" not in nav


@case("F47-S14")
def _(ctx):
    scan = (ROOT / "custom_components/robots_second_brain/scan_match.py").read_text(
        encoding="utf-8"
    )
    assert "CancelledError" in scan
    assert 'basic_control("stop")' in scan or "basic_control(\"stop\")" in scan


@case("F47-S15")
def _(ctx):
    src = (ROOT / "custom_components/robots_second_brain/coordinator.py").read_text(
        encoding="utf-8"
    )
    # Clear happens before F11 so a timed-out scan cannot restore the old transform.
    block = src.split("if scan_if_needed:")[1].split("transform = self.transform")[0]
    assert block.index("_async_clear_match_state") < block.index(
        "async_scan_until_matchable"
    )


@case("F47-S16")
def _(ctx):
    assert is_docked_status("moving") is False
    assert is_docked_status("going", "zone") is False


@case("F47-S17")
def _(ctx):
    result = check_session_integrity(
        robot_cm=(12.0, 34.0),
        live_chargers_cm=[(12.0, 34.0)],
        golden_chargers_cm=[(12.0, 34.0)],
        transform=_identity(),
        status_value="docked",
    )
    assert result.ok is True


@case("F47-S18")
def _(ctx):
    assert is_docked_status("charging") is True
    assert is_docked_status("idle", "charging") is True
    result = check_session_integrity(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[(100.0, 0.0)],
        golden_chargers_cm=[(100.0, 0.0)],
        transform=_identity(),
        status_value="idle",
        status_flag="charging",
    )
    assert result.ok is False
    assert result.reason == REASON_DOCKED_AWAY


@case("F47-S19")
def _(ctx):
    with pytest.raises(ComputeError, match="live map"):
        run_compute("session_integrity", {})


@case("F47-S20")
def _(ctx):
    live = _raw_with_charger(robot_cm=(0.0, 0.0), charger_cm=(0.0, 0.0))
    out = run_compute(
        "session_integrity",
        {
            "live": live,
            "transform": _shifted(400.0).to_dict(),
            "status_value": "idle",
        },
    )
    assert out["ok"] is True
    assert out["integrity_ok"] is True


@case("F47-S21")
def _(ctx):
    scan_src = (
        ROOT / "custom_components/robots_second_brain/coordinator.py"
    ).read_text(encoding="utf-8")
    assert "Scan already running" in scan_src or "_scan_task" in scan_src


@case("F47-S22")
def _(ctx):
    assert DEFAULT_SESSION_DOCKED_AWAY_CM == 80.0
    assert DEFAULT_SESSION_DOCK_DISAGREE_CM == 150.0


@case("F47-S23")
def _(ctx):
    assert REASON_DOCKED_AWAY == "docked_pose_away_from_charger"
    assert REASON_DOCK_DISAGREE == "dock_transform_disagree"
    assert REASON_WEAK_REMATCH == "weak_after_forced_rematch"


@case("F47-S24")
def _(ctx):
    # Integrity ok does not override a weak rematch — coordinator checks both.
    integrity = check_session_integrity(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[(0.0, 0.0)],
        golden_chargers_cm=[(0.0, 0.0)],
        transform=_identity(0.2),
        status_value="docked",
    )
    assert integrity.ok is True
    assert _identity(0.2).confidence < 0.6


@case("F47-S25")
def _(ctx):
    katalog = (
        ROOT / "custom_components/robots_second_brain/tests/TESTKATALOG.md"
    ).read_text(encoding="utf-8")
    assert "## F47 —" in katalog
    assert "f47_session_integrity.py" in katalog
    for i in range(1, 11):
        assert f"F47-G{i:02d}" in katalog
    for i in range(1, 26):
        assert f"F47-S{i:02d}" in katalog
