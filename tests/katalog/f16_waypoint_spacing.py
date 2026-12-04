"""F16 Waypoint-Spacing ≥70 cm und Geraden-Vereinfachung."""

from __future__ import annotations

import math

import pytest

from tests.katalog_registry import case
from robots_second_brain.const import (
    DEFAULT_GOTO_MIN_SPACING_CM,
    DEFAULT_GOTO_SPACING_CM,
    DEFAULT_PATH_SIMPLIFY_EPSILON_CM,
)
from robots_second_brain.map_io import parse_map
from robots_second_brain.navigation import NavigationController, dedupe_waypoints
from rsb_core.brain.pathfinding import (
    NoPathError,
    densify_path_cm,
    enforce_min_spacing_cm,
    path_to_waypoints_cm,
    plan_goto_waypoints,
    simplify_path_px,
    string_pull_path_px,
)
from tests.fakes import FakeValetudoApi


def _floor_map(
    floor: set[tuple[int, int]],
    *,
    pixel_size: int = 5,
    robot_px: tuple[int, int] = (5, 5),
) -> dict:
    compressed: list[int] = []
    for x, y in sorted(floor):
        compressed.extend([x, y, 1])
    return {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 512, "y": 512},
        "pixelSize": pixel_size,
        "layers": [
            {
                "type": "floor",
                "compressedPixels": compressed,
                "dimensions": {"pixelCount": len(floor)},
                "metaData": {},
            }
        ],
        "entities": [
            {
                "type": "robot_position",
                "points": [robot_px[0] * pixel_size, robot_px[1] * pixel_size],
                "metaData": {"angle": 0},
            }
        ],
    }


def _wide(size: int = 40) -> set[tuple[int, int]]:
    return {(x, y) for x in range(size) for y in range(size)}


def _stair_path(n: int = 20) -> list[tuple[int, int]]:
    """A* style stairs along a diagonal."""
    pts: list[tuple[int, int]] = []
    x = y = 0
    for i in range(n):
        pts.append((x, y))
        if i % 2 == 0:
            x += 1
        else:
            y += 1
    pts.append((x, y))
    return pts


@case("F16-G01")
def _(ctx):
    assert DEFAULT_GOTO_MIN_SPACING_CM >= 70.0
    assert DEFAULT_GOTO_SPACING_CM >= DEFAULT_GOTO_MIN_SPACING_CM


@case("F16-G02")
def _(ctx):
    floor = _wide(30)
    stairs = _stair_path(24)
    simplified = simplify_path_px(stairs, epsilon_px=2.0, floor=floor)
    assert len(simplified) < len(stairs)
    assert simplified[0] == stairs[0]
    assert simplified[-1] == stairs[-1]


@case("F16-G03")
def _(ctx):
    floor = _wide(30)
    stairs = _stair_path(24)
    pulled = string_pull_path_px(stairs, floor=floor)
    assert len(pulled) <= 3
    assert pulled[0] == stairs[0]
    assert pulled[-1] == stairs[-1]


@case("F16-G04")
def _(ctx):
    floor = _wide(40)
    live = parse_map(_floor_map(floor, robot_px=(5, 20)))
    wps = plan_goto_waypoints(
        live,
        (25.0, 100.0),
        (180.0, 100.0),
        spacing_cm=120.0,
        min_spacing_cm=70.0,
        robot_radius_cm=0,
    )
    assert len(wps) >= 2
    # Straight clear stretch: consecutive densified points honor min spacing.
    for a, b in zip(wps, wps[1:]):
        assert math.hypot(b[0] - a[0], b[1] - a[1]) >= 70.0 - 1e-6


@case("F16-G05")
def _(ctx):
    # Long clear leg densifies around spacing, not every pixel.
    path = [(0.0, 0.0), (300.0, 0.0)]
    dense = densify_path_cm(path, spacing_cm=120.0, min_spacing_cm=70.0)
    assert 3 <= len(dense) <= 5
    for a, b in zip(dense, dense[1:]):
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        assert d >= 70.0 - 1e-6


@case("F16-G06")
def _(ctx):
    stairs = _stair_path(30)
    floor = _wide(40)
    wps = path_to_waypoints_cm(
        stairs,
        pixel_size=5,
        spacing_cm=120.0,
        floor=floor,
        min_spacing_cm=70.0,
        simplify_epsilon_cm=10.0,
    )
    assert len(wps) < len(stairs) // 2
    assert wps[0] == (stairs[0][0] * 5, stairs[0][1] * 5)
    assert wps[-1] == (stairs[-1][0] * 5, stairs[-1][1] * 5)


@case("F16-G07")
def _(ctx):
    assert DEFAULT_PATH_SIMPLIFY_EPSILON_CM > 0


@case("F16-G08")
def _(ctx):
    # Bend around a full-height barrier still keeps a corner waypoint.
    floor = _wide(25)
    floor -= {(12, y) for y in range(25)}
    # Opening only at the top so the path must detour.
    floor |= {(12, y) for y in range(0, 4)}
    live = parse_map(_floor_map(floor, robot_px=(5, 20)))
    wps = plan_goto_waypoints(
        live,
        (25.0, 100.0),
        (100.0, 100.0),
        spacing_cm=120.0,
        min_spacing_cm=70.0,
        robot_radius_cm=0,
    )
    assert len(wps) >= 3  # approach, corner/detour, goal side


@case("F16-G09")
def _(ctx):
    pts = [(0.0, 0.0), (10.0, 0.0), (80.0, 0.0), (160.0, 0.0)]
    out = enforce_min_spacing_cm(pts, min_spacing_cm=70.0)
    assert out[0] == (0.0, 0.0)
    assert out[-1] == (160.0, 0.0)
    assert all(
        math.hypot(b[0] - a[0], b[1] - a[1]) >= 70.0 - 1e-6
        for a, b in zip(out, out[1:-1])
    ) or len(out) <= 3


@case("F16-G10")
def _(ctx):
    # After arriving near wp1, trim skips wp2 if already close — next GoTo is far.
    api = FakeValetudoApi(_floor_map(_wide(20), robot_px=(0, 0)))
    api.robot_cm = (0.0, 0.0)
    nav = NavigationController(api, arrival_cm=45, robot_radius_cm=0)
    remaining = [(20.0, 0.0), (40.0, 0.0), (150.0, 0.0)]
    trimmed = nav._trim_near_robot(remaining, (30.0, 0.0))
    assert trimmed[0] == (150.0, 0.0) or trimmed[0][0] >= 100.0


@case("F16-S01")
def _(ctx):
    with pytest.raises(ValueError):
        simplify_path_px([(0, 0), (1, 0), (2, 0)], epsilon_px=-1)


@case("F16-S02")
def _(ctx):
    with pytest.raises(ValueError):
        densify_path_cm([(0.0, 0.0), (100.0, 0.0)], spacing_cm=0, min_spacing_cm=70)


@case("F16-S03")
def _(ctx):
    with pytest.raises(ValueError):
        densify_path_cm([(0.0, 0.0), (100.0, 0.0)], spacing_cm=80, min_spacing_cm=-5)


@case("F16-S04")
def _(ctx):
    # Chord through a hole must not be simplified away.
    floor = _wide(20) - {(5, 1), (5, 2), (5, 3)}
    path = [(0, 2), (1, 2), (2, 2), (3, 2), (4, 2), (6, 2), (7, 2), (8, 2)]
    simplified = simplify_path_px(path, epsilon_px=5.0, floor=floor)
    assert len(simplified) >= 3


@case("F16-S05")
def _(ctx):
    assert path_to_waypoints_cm([], pixel_size=5) == []


@case("F16-S06")
def _(ctx):
    assert path_to_waypoints_cm([(3, 4)], pixel_size=5) == [(15.0, 20.0)]


@case("F16-S07")
def _(ctx):
    with pytest.raises(ValueError):
        path_to_waypoints_cm([(0, 0), (1, 0)], pixel_size=0)


@case("F16-S08")
def _(ctx):
    # Very short total path may be under min_spacing — still returns ends.
    wps = path_to_waypoints_cm(
        [(0, 0), (1, 0), (2, 0)],
        pixel_size=5,
        spacing_cm=120.0,
        min_spacing_cm=70.0,
        floor={(0, 0), (1, 0), (2, 0)},
    )
    assert wps[0] == (0.0, 0.0)
    assert wps[-1] == (10.0, 0.0)


@case("F16-S09")
def _(ctx):
    pts = [(0.0, 0.0), (5.0, 0.0), (10.0, 0.0), (200.0, 0.0)]
    out = enforce_min_spacing_cm(pts, min_spacing_cm=70.0)
    assert (5.0, 0.0) not in out
    assert (10.0, 0.0) not in out
    assert out[-1] == (200.0, 0.0)


@case("F16-S10")
def _(ctx):
    assert enforce_min_spacing_cm([(1.0, 1.0)], min_spacing_cm=70.0) == [(1.0, 1.0)]


@case("F16-S11")
def _(ctx):
    # densify must not invent points off the chord ends
    dense = densify_path_cm([(0.0, 0.0), (0.0, 240.0)], spacing_cm=120.0, min_spacing_cm=70.0)
    assert dense[0] == (0.0, 0.0)
    assert dense[-1] == (0.0, 240.0)
    assert all(abs(p[0]) < 1e-9 for p in dense)


@case("F16-S12")
def _(ctx):
    floor = {(x, 0) for x in range(3)}
    live = parse_map(_floor_map(floor, robot_px=(0, 0)))
    with pytest.raises(Exception):
        plan_goto_waypoints(
            live, (0.0, 0.0), (500.0, 0.0), robot_radius_cm=0, min_spacing_cm=70.0
        )


@case("F16-S13")
def _(ctx):
    assert string_pull_path_px([(0, 0)], floor=None) == [(0, 0)]


@case("F16-S14")
def _(ctx):
    # Dedupe at 20 cm still keeps far goal.
    pts = dedupe_waypoints(
        [(0.0, 0.0), (5.0, 0.0), (15.0, 0.0), (200.0, 0.0)], min_distance_cm=20.0
    )
    assert pts[0] == (0.0, 0.0)
    assert pts[-1] == (200.0, 0.0)


@case("F16-S15")
def _(ctx):
    nav = NavigationController(FakeValetudoApi(_floor_map({(0, 0)})))
    assert nav.spacing_cm >= 70.0


@case("F16-S16")
def _(ctx):
    # Collinear densify intermediates stay >= min_spacing from previous.
    dense = densify_path_cm([(0.0, 0.0), (350.0, 0.0)], spacing_cm=100.0, min_spacing_cm=70.0)
    for a, b in zip(dense, dense[1:]):
        assert math.hypot(b[0] - a[0], b[1] - a[1]) >= 70.0 - 1e-6


@case("F16-S17")
def _(ctx):
    assert simplify_path_px([(0, 0), (10, 0)], epsilon_px=1.0) == [(0, 0), (10, 0)]


@case("F16-S18")
def _(ctx):
    # epsilon 0 still removes only exact-collinear with clear chord via DP rule
    path = [(0, 0), (1, 0), (2, 0), (3, 0)]
    out = simplify_path_px(path, epsilon_px=0.0, floor=set(path))
    assert out[0] == (0, 0) and out[-1] == (3, 0)
    assert len(out) == 2


@case("F16-S19")
def _(ctx):
    floor = _wide(15)
    barrier = {(7, y) for y in range(15)}
    floor -= barrier
    path = [(0, 7), (1, 7), (2, 7), (3, 7), (4, 7), (5, 7), (6, 7), (8, 7), (9, 7)]
    pulled = string_pull_path_px(path, floor=floor)
    # Cannot jump the missing column.
    assert any(p[0] <= 6 for p in pulled) and any(p[0] >= 8 for p in pulled)


@case("F16-S20")
def _(ctx):
    pts = [(0.0, 0.0), (80.0, 0.0), (80.5, 0.0), (160.0, 0.0)]
    out = enforce_min_spacing_cm(pts, min_spacing_cm=70.0)
    assert len(out) <= 3


@case("F16-S21")
def _(ctx):
    from robots_second_brain import const

    assert const.DEFAULT_GOTO_MIN_SPACING_CM == 70.0


@case("F16-S22")
def _(ctx):
    # Planning start≈goal → single waypoint, no fake densify chain.
    floor = _wide(20)
    live = parse_map(_floor_map(floor, robot_px=(10, 10)))
    wps = plan_goto_waypoints(
        live, (50.0, 50.0), (51.0, 50.0), robot_radius_cm=0, min_spacing_cm=70.0
    )
    assert len(wps) == 1


@case("F16-S23")
def _(ctx):
    nav = NavigationController(FakeValetudoApi(_floor_map({(0, 0)})), arrival_cm=45)
    # Only one point left — trim must not drop the last target.
    assert nav._trim_near_robot([(10.0, 0.0)], (0.0, 0.0)) == [(10.0, 0.0)]


@case("F16-S24")
def _(ctx):
    dense = densify_path_cm([(0.0, 0.0)], spacing_cm=120.0, min_spacing_cm=70.0)
    assert dense == [(0.0, 0.0)]


@case("F16-S25")
def _(ctx):
    # Wall-cutting still forbidden after simplify/pull.
    floor = {(x, y) for x in range(5) for y in range(3)}
    floor -= {(2, 0), (2, 1), (2, 2)}
    live = parse_map(_floor_map(floor, robot_px=(0, 1)))
    with pytest.raises(NoPathError):
        plan_goto_waypoints(
            live,
            (0.0, 5.0),
            (20.0, 5.0),
            robot_radius_cm=0,
            min_spacing_cm=70.0,
            spacing_cm=120.0,
        )
