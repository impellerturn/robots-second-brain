from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

from tests.fixture_paths import fixture_dir

import pytest

from rsb_core.brain import golden_update as gu
from rsb_core.brain import map_io, matcher, transform, zones

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = fixture_dir("full_map") / "golden_map.json"


def _shift_map(raw: dict, dx_px: int, dy_px: int) -> dict:
    """Shift compressed layer runs and entity cm points (pixelSize 5 → cm = px*5)."""
    data = copy.deepcopy(raw)
    ps = int(data.get("pixelSize") or 5)
    for layer in data.get("layers") or []:
        cp = layer.get("compressedPixels")
        if not cp:
            continue
        out = []
        for i in range(0, len(cp), 3):
            out.extend([cp[i] + dx_px, cp[i + 1] + dy_px, cp[i + 2]])
        layer["compressedPixels"] = out
    for entity in data.get("entities") or []:
        pts = entity.get("points") or []
        if len(pts) >= 2:
            entity["points"] = [pts[0] + dx_px * ps, pts[1] + dy_px * ps, *pts[2:]]
    return data


def test_transform_room_applies_translation():
    room = zones.Room(
        name="buero",
        label="Büro",
        polygon_cm=[[100, 200], [150, 200], [150, 260], [100, 260]],
    )
    t = transform.MapTransform(dx_cm=30, dy_cm=-10, theta_rad=0.0, confidence=1.0)
    migrated = gu.transform_room(room, t)
    assert migrated.polygon_cm[0] == [130, 190]
    assert migrated.name == "buero"


def test_plan_rollover_identity_keeps_room_geometry():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    room = zones.Room(
        name="r1",
        label="R1",
        polygon_cm=[[1800, 2100], [2100, 2100], [2100, 2400], [1800, 2400]],
    )
    old_to_new, rooms, nav, cleaned = gu.plan_golden_rollover(
        old_golden_raw=raw,
        new_golden_raw=raw,
        rooms=[room],
        nav_path_golden_cm=[[1800, 2100], [1900, 2200]],
        keep_rooms=True,
        min_confidence=0.5,
    )
    assert old_to_new.confidence > 0.9
    assert abs(rooms[0].polygon_cm[0][0] - 1800) < 1e-6
    assert len(nav) == 2
    assert cleaned is not None
    # F31: rollover commits a fused map marked for golden update.
    floor_meta = next(
        (
            (layer.get("metaData") or {})
            for layer in (cleaned.get("layers") or [])
            if layer.get("type") == "floor"
        ),
        {},
    )
    assert floor_meta.get("fused_for_golden_update") is True


def test_plan_rollover_translates_rooms_with_shifted_map():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    shifted = _shift_map(raw, dx_px=4, dy_px=0)  # +20 cm in x
    room = zones.Room(
        name="r1",
        label="R1",
        polygon_cm=[[1800, 2100], [2100, 2100], [2100, 2400], [1800, 2400]],
    )
    old_to_new, rooms, _, _ = gu.plan_golden_rollover(
        old_golden_raw=raw,
        new_golden_raw=shifted,
        rooms=[room],
        nav_path_golden_cm=[],
        keep_rooms=True,
        min_confidence=0.5,
    )
    # Charger-anchored baseline should pick up ~+20 cm dx
    assert abs(old_to_new.dx_cm - 20) < 1.0
    assert abs(rooms[0].polygon_cm[0][0] - (1800 + old_to_new.dx_cm)) < 1e-6


def test_plan_rollover_aborts_on_low_confidence():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    # Empty-ish map → bad match
    bad = {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 5120, "y": 5120},
        "pixelSize": 5,
        "layers": [
            {
                "type": "floor",
                "compressedPixels": [10, 10, 1],
                "dimensions": {"pixelCount": 1},
                "metaData": {"area": 25},
            }
        ],
        "entities": [],
    }
    with pytest.raises(gu.GoldenUpdateAbort):
        gu.plan_golden_rollover(
            old_golden_raw=raw,
            new_golden_raw=bad,
            rooms=[],
            nav_path_golden_cm=[],
            keep_rooms=True,
            min_confidence=0.75,
        )


def test_plan_rollover_keep_rooms_false_clears_assets():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    room = zones.Room(
        name="r1",
        label="R1",
        polygon_cm=[[1800, 2100], [2100, 2100], [2100, 2400]],
    )
    _, rooms, nav, _ = gu.plan_golden_rollover(
        old_golden_raw=raw,
        new_golden_raw=raw,
        rooms=[room],
        nav_path_golden_cm=[[1, 2]],
        keep_rooms=False,
        min_confidence=0.5,
    )
    assert rooms == []
    assert nav == []


def test_prune_drops_walls_on_former_floor():
    """F01 — ghost walls sitting on old free floor are deleted; real walls kept."""
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    map_io = sys.modules["rsb_core.brain.map_io"]
    matcher = sys.modules["rsb_core.brain.matcher"]
    old = map_io.parse_map(raw)
    assert old.floor and old.wall
    # Inject a clutter wall pixel deep inside floor, away from existing walls.
    floor_set = set(old.floor.pixels)
    wall_set = set(old.wall.pixels)
    clutter = None
    for cell in floor_set:
        x, y = cell
        if all((x + dx, y + dy) not in wall_set for dx in range(-3, 4) for dy in range(-3, 4)):
            clutter = cell
            break
    assert clutter is not None
    live = copy.deepcopy(raw)
    for layer in live.get("layers") or []:
        if layer.get("type") != "wall":
            continue
        cp = list(layer.get("compressedPixels") or [])
        cp.extend([clutter[0], clutter[1], 1])
        layer["compressedPixels"] = cp
    identity = matcher.match_maps(old, old)
    cleaned = gu.prune_live_map_clutter(live, raw, identity)
    cleaned_walls = set(map_io.parse_map(cleaned).wall.pixels)
    assert clutter not in cleaned_walls
    # Original walls largely preserved
    kept = len(wall_set & cleaned_walls)
    assert kept / max(1, len(wall_set)) > 0.9


def test_match_reports_honest_confidence_on_shifted_walls():
    """F04 — identity transform must not claim ~100% when walls disagree."""
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    matcher = sys.modules["rsb_core.brain.matcher"]
    map_io = sys.modules["rsb_core.brain.map_io"]
    shifted = _shift_map(raw, dx_px=4, dy_px=0)
    t = matcher.match_maps(map_io.parse_map(raw), map_io.parse_map(shifted))
    assert abs(t.dx_cm - 20) < 5.0
    # Perfect self-match stays high; mismatched identity-ish maps stay below 1.0
    self_t = matcher.match_maps(map_io.parse_map(raw), map_io.parse_map(raw))
    assert self_t.confidence > 0.95
    assert t.confidence <= self_t.confidence + 1e-9
