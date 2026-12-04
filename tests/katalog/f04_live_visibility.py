"""F04 — live→golden confidence gate + multi-dock anchors."""

from __future__ import annotations

from rsb_core.brain.matcher import live_visibility_ok, match_confidence
from robots_second_brain.map_io import parse_map
from robots_second_brain.transform import MapTransform
from tests.katalog.f11_scan_match import _floor_blob, _session_map


def test_f04_g04_tiny_live_fails_visibility_gate() -> None:
    tiny = parse_map(
        _session_map(
            floor_cp=_floor_blob(80, 80, 40, 40),
            wall_cp=[80, 80, 5],
            robot_cm=(500.0, 500.0),
        )
    )
    assert live_visibility_ok(tiny) is False


def test_f04_g04_large_live_passes_size_gate() -> None:
    # 120×120 px × 5 cm = 6×6 m; 2000 wall pixels × 5 cm = 100 m walls.
    wall_cp: list[int] = []
    for y in range(10, 130):
        wall_cp.extend([10, y, 1])
        wall_cp.extend([129, y, 1])
    for x in range(11, 129):
        wall_cp.extend([x, 10, 1])
        wall_cp.extend([x, 129, 1])
    big = parse_map(
        _session_map(
            floor_cp=_floor_blob(10, 10, 120, 120),
            wall_cp=wall_cp,
            robot_cm=(300.0, 300.0),
        )
    )
    assert live_visibility_ok(big) is True


def test_f04_g08_multi_charger_entities_parsed() -> None:
    raw = _session_map(
        floor_cp=_floor_blob(40, 40, 80, 80),
        robot_cm=(400.0, 400.0),
        charger_cm=(200.0, 200.0),
    )
    raw["entities"].append(
        {"type": "charger_location", "points": [800.0, 600.0], "metaData": {}}
    )
    m = parse_map(raw)
    assert m.charger_cm == (200.0, 200.0)
    assert len(m.chargers_cm) == 2
    assert (800.0, 600.0) in m.chargers_cm


def test_engine_anchor_pairs_cartesian() -> None:
    import sys
    from pathlib import Path

    engine_dir = Path(__file__).resolve().parents[2] / "gpu_match_service"
    if str(engine_dir) not in sys.path:
        sys.path.insert(0, str(engine_dir))
    from engine import _anchor_pairs

    pairs = _anchor_pairs(
        [(0, 0)],
        [(0, 0)],
        5.0,
        None,
        None,
        [[0.0, 0.0], [100.0, 0.0]],
        [[10.0, 10.0]],
    )
    assert len(pairs) == 2
    assert pairs[0][1] == (10.0, 10.0)
