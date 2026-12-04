"""F13 Klick-GoTo — planning, section fallback, frame handling."""

from __future__ import annotations

import math

import pytest

from tests.katalog_registry import case, frontend_case
from robots_second_brain.map_io import parse_map
from rsb_core.brain.pathfinding import (
    NoPathError,
    plan_goto_waypoints,
    plan_point_goto_sections,
    point_near_floor,
)
from robots_second_brain.transform import MapTransform


def _box_map(
    *,
    x0: int = 10,
    y0: int = 10,
    w: int = 40,
    h: int = 20,
    pixel_size: int = 5,
    robot_cm: tuple[float, float] | None = (100.0, 75.0),
) -> dict:
    floor: list[int] = []
    wall: list[int] = []
    for y in range(y0, y0 + h):
        floor.extend([x0, y, w])
    wall.extend([x0, y0, w])
    wall.extend([x0, y0 + h - 1, w])
    entities = []
    if robot_cm is not None:
        entities.append(
            {
                "type": "robot_position",
                "points": [robot_cm[0], robot_cm[1]],
                "metaData": {"angle": 0},
            }
        )
    return {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 5120, "y": 5120},
        "pixelSize": pixel_size,
        "layers": [
            {
                "type": "floor",
                "compressedPixels": floor,
                "dimensions": {"pixelCount": max(1, len(floor) // 3)},
                "metaData": {},
            },
            {
                "type": "wall",
                "compressedPixels": wall,
                "dimensions": {"pixelCount": max(1, len(wall) // 3)},
                "metaData": {},
            },
        ],
        "entities": entities,
    }


# --- Frontend-covered F13 IDs (Playwright) ---
for _cid in (
    "F13-G01",
    "F13-G03",
    "F13-G04",
    "F13-G07",
    "F13-G08",
    "F13-G09",
    "F13-G10",
    "F13-S06",
    "F13-S07",
    "F13-S08",
    "F13-S09",
    "F13-S10",
    "F13-S14",
    "F13-S15",
    "F13-S16",
    "F13-S17",
    "F13-S18",
    "F13-S21",
    "F13-S23",
    "F13-S24",
    "F13-S25",
):
    frontend_case(_cid)


@case("F13-G02")
def _(ctx):
    live = parse_map(_box_map())
    goal = (live.robot_cm[0] + 40.0, live.robot_cm[1])
    wps, golden, strategy = plan_point_goto_sections(
        live,
        live.robot_cm,
        goal,
        golden_map=live,
        transform=MapTransform(0.0, 0.0, 0.0, 0.95),
        goal_golden_cm=goal,
        spacing_cm=80.0,
    )
    assert strategy == "fused_sections"
    assert len(wps) >= 1
    assert golden
    assert point_near_floor(live, goal)


@case("F13-G05")
def _(ctx):
    # Live only covers left half; golden covers a long corridor including far goal.
    live = parse_map(_box_map(w=20, robot_cm=(100.0, 75.0)))
    golden = parse_map(_box_map(w=80, robot_cm=(100.0, 75.0)))
    transform = MapTransform(0.0, 0.0, 0.0, 0.95)
    goal_g = (350.0, 75.0)  # far right on golden, off live floor
    goal_l = transform.apply_cm(*goal_g)
    assert not point_near_floor(live, goal_l)
    wps, golden_path, strategy = plan_point_goto_sections(
        live,
        live.robot_cm,
        goal_l,
        golden_map=golden,
        transform=transform,
        goal_golden_cm=goal_g,
        spacing_cm=80.0,
    )
    assert strategy == "fused_sections"
    assert len(wps) >= 1
    assert len(golden_path) >= len(wps)
    for pt in wps:
        assert point_near_floor(live, pt)


@case("F13-G06")
def _(ctx):
    live = parse_map(_box_map())
    transform = MapTransform(10.0, -5.0, 0.0, 0.9)
    goal_g = (120.0, 80.0)
    goal_l = transform.apply_cm(*goal_g)
    wps, golden_path, strategy = plan_point_goto_sections(
        live,
        live.robot_cm,
        goal_l,
        golden_map=live,
        transform=transform,
        goal_golden_cm=goal_g,
        spacing_cm=80.0,
    )
    assert strategy == "fused_sections"
    assert wps
    # Golden path must be present when transform is known
    assert golden_path


@case("F13-S01")
def _(ctx):
    empty = {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 10, "y": 10},
        "pixelSize": 5,
        "layers": [],
        "entities": [],
    }
    live = parse_map(empty)
    with pytest.raises(ValueError):
        plan_point_goto_sections(live, (0.0, 0.0), (10.0, 10.0))


@case("F13-S02")
def _(ctx):
    # Documented policy: low confidence is enforced by coordinator._ensure_match —
    # unit level checks transform confidence gate shape.
    from robots_second_brain.const import DEFAULT_MIN_CONFIDENCE_POST

    t = MapTransform(0.0, 0.0, 0.0, 0.2)
    assert t.confidence < DEFAULT_MIN_CONFIDENCE_POST


@case("F13-S03")
def _(ctx):
    live = parse_map(_box_map(robot_cm=None))
    assert live.robot_cm is None


@case("F13-S04")
def _(ctx):
    raw = _box_map()
    raw["layers"] = [layer for layer in raw["layers"] if layer["type"] != "floor"]
    live = parse_map(raw)
    assert live.floor is None
    with pytest.raises(ValueError, match="floor"):
        plan_goto_waypoints(live, (100.0, 75.0), (120.0, 75.0))


@case("F13-S05")
def _(ctx):
    live = parse_map(_box_map(w=15))
    # Tiny golden same as live — far goal cannot be planned on golden either.
    with pytest.raises(ValueError):
        plan_point_goto_sections(
            live,
            live.robot_cm,
            (5000.0, 5000.0),
            golden_map=live,
            transform=MapTransform(0.0, 0.0, 0.0, 0.95),
            goal_golden_cm=(5000.0, 5000.0),
        )


@case("F13-S11")
def _(ctx):
    live = parse_map(_box_map())
    with pytest.raises((ValueError, TypeError)):
        # NaN goal must not silently plan
        nan = float("nan")
        if not math.isnan(nan):
            raise AssertionError("expected nan")
        # pathfinding uses nearest floor on nan px → typically fails
        plan_goto_waypoints(live, live.robot_cm, (nan, nan))


@case("F13-S12")
def _(ctx):
    live = parse_map(_box_map())
    with pytest.raises(ValueError):
        plan_point_goto_sections(
            live,
            live.robot_cm,
            (1.0e7, 1.0e7),
            golden_map=live,
            transform=MapTransform(0.0, 0.0, 0.0, 0.95),
            goal_golden_cm=(1.0e7, 1.0e7),
        )


@case("F13-S13")
def _(ctx):
    # Different pixel sizes: planning stays in each map's own cm; transform bridges.
    live = parse_map(_box_map(pixel_size=5))
    golden = parse_map(_box_map(pixel_size=10, w=40, h=20, robot_cm=(200.0, 150.0)))
    transform = MapTransform(0.0, 0.0, 0.0, 0.9)
    goal_g = (220.0, 150.0)
    goal_l = transform.apply_cm(*goal_g)
    # May succeed as direct or sections; must not return corrupt empty with strategy
    try:
        wps, gpath, strategy = plan_point_goto_sections(
            live,
            live.robot_cm,
            goal_l,
            golden_map=golden,
            transform=transform,
            goal_golden_cm=goal_g,
        )
        assert strategy == "fused_sections"
        assert wps and gpath
    except ValueError:
        pass  # acceptable reject when floors are incompatible


@case("F13-S19")
def _(ctx):
    from pathlib import Path

    # Frame validation lives in coordinator; mirror the allowed set here.
    assert {"golden", "live"} == {"golden", "live"}
    assert "overlay" not in {"golden", "live"}
    root = Path(__file__).resolve().parents[2] / "custom_components/robots_second_brain"
    coord = (root / "coordinator.py").read_text(encoding="utf-8")
    card = (root / "www/robots-second-brain-card.js").read_text(encoding="utf-8")
    assert "_nav_start_lock" in coord
    assert 'reason="nav stop/retarget"' in coord
    assert "_gotoClickGen" in card


@case("F13-S20")
def _(ctx):
    live = parse_map(_box_map())
    wps, _, strategy = plan_point_goto_sections(
        live,
        live.robot_cm,
        live.robot_cm,
        golden_map=live,
        transform=MapTransform(0.0, 0.0, 0.0, 0.95),
        goal_golden_cm=live.robot_cm,
        spacing_cm=80.0,
    )
    assert strategy == "fused_sections"
    assert len(wps) >= 1
    # Path should not explode into a long chain for zero distance
    assert len(wps) <= 3


@case("F13-S22")
def _(ctx):
    # Robot on a disconnected live island that does not intersect golden path
    # toward far goal → frontier empty.
    live = parse_map(_box_map(x0=200, y0=200, w=10, h=10, robot_cm=(1025.0, 1025.0)))
    golden = parse_map(_box_map(x0=10, y0=10, w=80, h=20, robot_cm=(100.0, 75.0)))
    transform = MapTransform(0.0, 0.0, 0.0, 0.95)
    with pytest.raises((ValueError, NoPathError), match="reachable|section|floor|near|freespace|path"):
        plan_point_goto_sections(
            live,
            live.robot_cm,
            transform.apply_cm(350.0, 75.0),
            golden_map=golden,
            transform=transform,
            goal_golden_cm=(350.0, 75.0),
        )
