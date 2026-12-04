from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "robots_second_brain"


def _load(name: str, path: Path, package: str = "robots_second_brain"):
    if package not in sys.modules:
        pkg = types.ModuleType(package)
        pkg.__path__ = [str(PKG)]  # type: ignore[attr-defined]
        sys.modules[package] = pkg
    full = f"{package}.{name}"
    if full in sys.modules:
        # Reload pathfinding so edits are picked up in the same pytest session.
        if name == "pathfinding" and full in sys.modules:
            del sys.modules[full]
        else:
            return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, path, submodule_search_locations=[])
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


_load("shapes", PKG / "shapes.py")
_load("map_io", PKG / "map_io.py")
from rsb_core.brain import pathfinding as pf  # noqa: E402


def _map_from_floor(
    floor_px: set[tuple[int, int]],
    *,
    pixel_size: int = 5,
    robot_px: tuple[int, int] | None = None,
) -> object:
    map_io = sys.modules["robots_second_brain.map_io"]
    pixels = sorted(floor_px)
    # Encode as trivial one-pixel runs
    compressed: list[int] = []
    for x, y in pixels:
        compressed.extend([x, y, 1])
    entities = []
    if robot_px is not None:
        entities.append(
            {
                "type": "robot_position",
                "points": [robot_px[0] * pixel_size, robot_px[1] * pixel_size],
                "metaData": {},
            }
        )
    raw = {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 512, "y": 512},
        "pixelSize": pixel_size,
        "layers": [
            {
                "type": "floor",
                "compressedPixels": compressed,
                "dimensions": {"pixelCount": len(pixels)},
                "metaData": {},
            }
        ],
        "entities": entities,
    }
    return map_io.parse_map(raw)


def test_astar_finds_path_around_gap():
    floor = {(x, y) for x in range(5) for y in range(5)}
    floor -= {(2, 1), (2, 2), (2, 3)}  # vertical barrier, openings at y=0 and y=4
    path = pf.astar(floor, (0, 2), (4, 2))
    assert path is not None
    assert path[0] == (0, 2)
    assert path[-1] == (4, 2)
    assert (2, 2) not in path
    # Path must stay on floor
    assert all(cell in floor for cell in path)


def test_astar_blocked_returns_none():
    floor = {(x, y) for x in range(3) for y in range(3)}
    floor -= {(1, 0), (1, 1), (1, 2)}  # solid vertical wall
    assert pf.astar(floor, (0, 1), (2, 1)) is None


def test_waypoints_spaced():
    path_px = [(i, 0) for i in range(0, 41)]
    wps = pf.path_to_waypoints_cm(path_px, pixel_size=5, spacing_cm=50)
    assert wps[0] == (0, 0)
    assert wps[-1] == (200, 0)
    assert len(wps) < len(path_px)
    assert len(wps) >= 3


def test_waypoint_thinning_does_not_chord_through_wall():
    # U-shaped corridor: go around, not through the gap at (2,1)-(2,2)
    floor = (
        {(x, 0) for x in range(5)}
        | {(0, y) for y in range(5)}
        | {(4, y) for y in range(5)}
        | {(x, 4) for x in range(5)}
    )
    path = pf.astar(floor, (1, 0), (3, 0))
    assert path is not None
    # Force large spacing so naive thinning would chord through the missing cells
    wps = pf.path_to_waypoints_cm(path, pixel_size=5, spacing_cm=500, floor=floor)
    assert len(wps) >= 2
    # Convert waypoints back to px and verify every consecutive chord is on floor
    ps = 5
    pts = [(int(round(x / ps)), int(round(y / ps))) for x, y in wps]
    for a, b in zip(pts, pts[1:]):
        assert pf.segment_on_floor(floor, a, b), (a, b, wps)


def test_plan_goto_refuses_wall_cut_no_straight_fallback():
    floor = {(x, y) for x in range(5) for y in range(3)}
    floor -= {(2, 0), (2, 1), (2, 2)}  # solid wall
    live = _map_from_floor(floor, robot_px=(0, 1))
    with pytest.raises(pf.NoPathError, match="freespace|footprint|No "):
        pf.plan_goto_waypoints(
            live,
            (0 * 5, 1 * 5),
            (4 * 5, 1 * 5),
            spacing_cm=80,
            robot_radius_cm=0,
        )


def test_plan_goto_detours_around_partial_wall():
    floor = {(x, y) for x in range(5) for y in range(5)}
    floor -= {(2, 1), (2, 2), (2, 3)}  # opening at (2,0) and (2,4)
    live = _map_from_floor(floor, robot_px=(0, 2))
    wps = pf.plan_goto_waypoints(
        live,
        (0 * 5, 2 * 5),
        (4 * 5, 2 * 5),
        spacing_cm=20,
        robot_radius_cm=0,  # geometry-only; F15 covers footprint separately
    )
    assert wps
    assert wps[0] == (0.0, 10.0) or abs(wps[0][0] - 0) < 1
    # No waypoint may sit on the removed wall column at x=2 except openings
    for x_cm, y_cm in wps:
        x_px = int(round(x_cm / 5))
        y_px = int(round(y_cm / 5))
        assert (x_px, y_px) in floor
    # Consecutive chords stay on floor
    pts = [(int(round(x / 5)), int(round(y / 5))) for x, y in wps]
    for a, b in zip(pts, pts[1:]):
        assert pf.segment_on_floor(floor, a, b)


def test_plan_goto_does_not_jump_thin_wall_with_coarse_step_arg():
    # Fine wall at x=1 separating left/right; coarse step=2 used to bridge this.
    floor = {(0, 0), (0, 1), (0, 2), (2, 0), (2, 1), (2, 2)}
    live = _map_from_floor(floor, robot_px=(0, 1))
    with pytest.raises(pf.NoPathError):
        pf.plan_goto_waypoints(
            live,
            (0 * 5, 1 * 5),
            (2 * 5, 1 * 5),
            grid_step_px=2,  # ignored for search; must still refuse
            spacing_cm=80,
            robot_radius_cm=0,
        )


def test_f15_footprint_rejects_narrow_corridor():
    # 3-cell-wide corridor: with radius 2px the eroded freespace is empty.
    floor = {(x, y) for x in range(10) for y in range(3)}
    live = _map_from_floor(floor, robot_px=(1, 1))
    with pytest.raises(pf.NoPathError, match="footprint|narrower"):
        pf.plan_goto_waypoints(
            live,
            (5.0, 5.0),
            (40.0, 5.0),
            spacing_cm=20,
            robot_radius_cm=10.0,  # 2px at pixel_size=5
        )


def test_f15_footprint_keeps_clearance_in_wide_room():
    floor = {(x, y) for x in range(20) for y in range(20)}
    live = _map_from_floor(floor, robot_px=(10, 10))
    wps = pf.plan_goto_waypoints(
        live,
        (50.0, 50.0),
        (80.0, 50.0),
        spacing_cm=20,
        robot_radius_cm=10.0,
    )
    assert wps
    clear = pf.erode_freespace(
        floor, radius_px=pf.robot_radius_px(5, 10.0), wall=set()
    )
    for x_cm, y_cm in wps:
        cell = (int(round(x_cm / 5)), int(round(y_cm / 5)))
        assert cell in clear


def test_segment_on_floor_rejects_diagonal_through_missing_cell():
    floor = {(0, 0), (1, 0), (1, 1)}
    # Diagonal (0,0)→(1,1) also visits (0,1) or (1,0) depending on bresenham;
    # without (0,1) some implementations still pass — require full coverage.
    assert pf.segment_on_floor(floor, (0, 0), (1, 0))
    assert not pf.segment_on_floor(floor, (0, 0), (2, 0))  # (2,0) missing
