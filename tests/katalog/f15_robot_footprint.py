"""F15 Roboterbreite / Footprint — plan on floor eroded by robot radius."""

from __future__ import annotations

import asyncio
import copy
import time

import pytest

from tests.fakes import FakeValetudoApi
from tests.katalog_registry import case
from robots_second_brain.const import DEFAULT_ROBOT_RADIUS_CM
from robots_second_brain.map_io import parse_map
from robots_second_brain.navigation import NavigationController
from rsb_core.brain.pathfinding import (
    NoPathError,
    cell_has_footprint_clearance,
    erode_freespace,
    plan_goto_waypoints,
    plan_point_goto_sections,
    remaining_route_blocked,
    robot_radius_px,
    segment_on_floor,
)
from robots_second_brain.transform import MapTransform
from robots_second_brain.valetudo_api import ValetudoApiError


def _floor_map(
    floor: set[tuple[int, int]],
    *,
    wall: set[tuple[int, int]] | None = None,
    pixel_size: int = 5,
    robot_px: tuple[int, int] = (10, 10),
) -> dict:
    compressed: list[int] = []
    for x, y in sorted(floor):
        compressed.extend([x, y, 1])
    layers = [
        {
            "type": "floor",
            "compressedPixels": compressed,
            "dimensions": {"pixelCount": len(floor)},
            "metaData": {},
        }
    ]
    if wall:
        wcomp: list[int] = []
        for x, y in sorted(wall):
            wcomp.extend([x, y, 1])
        layers.append(
            {
                "type": "wall",
                "compressedPixels": wcomp,
                "dimensions": {"pixelCount": len(wall)},
                "metaData": {},
            }
        )
    return {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 512, "y": 512},
        "pixelSize": pixel_size,
        "layers": layers,
        "entities": [
            {
                "type": "robot_position",
                "points": [robot_px[0] * pixel_size, robot_px[1] * pixel_size],
                "metaData": {"angle": 0},
            }
        ],
    }


def _wide_room(*, size: int = 30) -> set[tuple[int, int]]:
    return {(x, y) for x in range(size) for y in range(size)}


@case("F15-G01")
def _(ctx):
    assert robot_radius_px(5, 15.0) == 3
    assert robot_radius_px(5, DEFAULT_ROBOT_RADIUS_CM) >= 1


@case("F15-G02")
def _(ctx):
    floor = _wide_room(size=20)
    clear = erode_freespace(floor, radius_px=2)
    assert clear
    assert len(clear) < len(floor)
    # Center survives; rim cells near the edge do not.
    assert (10, 10) in clear
    assert (0, 0) not in clear


@case("F15-G03")
def _(ctx):
    floor = _wide_room(size=24)
    live = parse_map(_floor_map(floor, robot_px=(12, 12)))
    wps = plan_goto_waypoints(
        live,
        (60.0, 60.0),
        (90.0, 60.0),
        spacing_cm=20,
        robot_radius_cm=10.0,
    )
    assert wps
    clear = erode_freespace(floor, radius_px=robot_radius_px(5, 10.0))
    for x_cm, y_cm in wps:
        cell = (int(round(x_cm / 5)), int(round(y_cm / 5)))
        assert cell in clear


@case("F15-G04")
def _(ctx):
    nav = NavigationController(
        FakeValetudoApi(_floor_map({(0, 0)})),
        robot_radius_cm=12.5,
    )
    assert nav.robot_radius_cm == 12.5


@case("F15-G05")
def _(ctx):
    # Zero-width path exists on a 3-cell corridor, but footprint says blocked.
    floor = {(x, y) for x in range(12) for y in range(3)}
    live = parse_map(_floor_map(floor, robot_px=(1, 1)))
    remaining = [(20.0, 5.0), (40.0, 5.0)]
    assert remaining_route_blocked(
        live, (5.0, 5.0), remaining, robot_radius_cm=0
    ) is False
    assert remaining_route_blocked(
        live, (5.0, 5.0), remaining, robot_radius_cm=10.0
    ) is True


@case("F15-G06")
def _(ctx):
    floor = _wide_room(size=40)
    live = parse_map(_floor_map(floor, robot_px=(20, 20)))
    goal = (120.0, 100.0)
    wps, golden, strategy = plan_point_goto_sections(
        live,
        (100.0, 100.0),
        goal,
        golden_map=live,
        transform=MapTransform(0.0, 0.0, 0.0, 0.95),
        goal_golden_cm=goal,
        spacing_cm=40.0,
        robot_radius_cm=10.0,
    )
    assert strategy == "fused_sections"
    assert wps and golden
    clear = erode_freespace(floor, radius_px=robot_radius_px(5, 10.0))
    for x_cm, y_cm in wps:
        assert (int(round(x_cm / 5)), int(round(y_cm / 5))) in clear


@case("F15-G07")
def _(ctx):
    assert DEFAULT_ROBOT_RADIUS_CM > 0


@case("F15-G08")
def _(ctx):
    # Radius 0 keeps the full floor (geometry-only mode for thin test maps).
    floor = {(x, y) for x in range(5) for y in range(3)}
    assert erode_freespace(floor, radius_px=0) == floor
    live = parse_map(_floor_map(floor, robot_px=(0, 1)))
    wps = plan_goto_waypoints(
        live, (0.0, 5.0), (20.0, 5.0), spacing_cm=20, robot_radius_cm=0
    )
    assert wps


@case("F15-G09")
def _(ctx):
    floor = _wide_room(size=16)
    wall = {(8, y) for y in range(6, 10)}  # short wall stub inside room
    clear = erode_freespace(floor, radius_px=2, wall=wall)
    # Cells whose disk overlaps the wall stub are removed.
    assert (8, 8) not in clear
    assert (8, 8) in floor
    assert (2, 2) in clear


@case("F15-G10")
def _(ctx):
    # Wide main corridor (footprint-safe) + large disconnected island that still
    # has clear cells after erosion. Stale island waypoint → A* gap → replan.
    main = {(x, y) for x in range(24) for y in range(0, 6)}
    island = {(x, y) for x in range(8, 16) for y in range(16, 24)}
    floor = main | island
    api = FakeValetudoApi(_floor_map(floor, robot_px=(2, 3)))
    api.robot_cm = (10.0, 15.0)
    api.state_value = "idle"

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (x, y)
        api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=5,
        poll_seconds=0.01,
        waypoint_timeout=3,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=True,
        reroute_min_interval_s=0,
        max_reroutes=5,
        spacing_cm=20,
        robot_radius_cm=10.0,  # 2px — main corridor is 6 cells high
    )
    goal = (100.0, 15.0)
    stale = [(60.0, 100.0), goal]  # island center then goal
    assert remaining_route_blocked(
        parse_map(_floor_map(floor, robot_px=(2, 3))),
        api.robot_cm,
        stale,
        robot_radius_cm=10.0,
    )
    asyncio.run(nav.run_waypoints(stale, goal_cm=goal))
    assert nav.progress.status == "arrived"
    assert nav.progress.reroute_count >= 1


@case("F15-S01")
def _(ctx):
    with pytest.raises(ValueError, match="robot_radius"):
        robot_radius_px(5, -1.0)


@case("F15-S02")
def _(ctx):
    floor = {(x, y) for x in range(10) for y in range(3)}
    live = parse_map(_floor_map(floor, robot_px=(1, 1)))
    with pytest.raises(NoPathError, match="footprint|narrower"):
        plan_goto_waypoints(
            live, (5.0, 5.0), (40.0, 5.0), spacing_cm=20, robot_radius_cm=10.0
        )


@case("F15-S03")
def _(ctx):
    # Tiny start island (no footprint clearance) far from a walkable room —
    # snap cannot reach the far clear floor within max_radius.
    floor = {(x, y) for x in range(3) for y in range(3)}
    floor |= {(x, y) for x in range(80, 100) for y in range(80, 100)}
    live = parse_map(_floor_map(floor, robot_px=(1, 1)))
    with pytest.raises((NoPathError, ValueError)):
        plan_goto_waypoints(
            live, (5.0, 5.0), (450.0, 450.0), spacing_cm=20, robot_radius_cm=10.0
        )


@case("F15-S04")
def _(ctx):
    floor = {(x, y) for x in range(5) for y in range(5)}
    clear = erode_freespace(floor, radius_px=5)
    assert clear == set()


@case("F15-S05")
def _(ctx):
    floor = {(x, 0) for x in range(8)}  # 1-cell corridor
    live = parse_map(_floor_map(floor, robot_px=(0, 0)))
    assert remaining_route_blocked(
        live, (0.0, 0.0), [(20.0, 0.0)], robot_radius_cm=10.0
    ) is True


@case("F15-S06")
def _(ctx):
    with pytest.raises(ValueError, match="pixel_size"):
        robot_radius_px(0, 15.0)


@case("F15-S07")
def _(ctx):
    floor = _wide_room(size=10)
    wall = {(5, 5)}
    assert cell_has_footprint_clearance(floor, (5, 5), 1, wall=wall) is False
    assert cell_has_footprint_clearance(floor, (2, 2), 1, wall=wall) is True


@case("F15-S08")
def _(ctx):
    # 1-cell gap in a wall: zero-radius could squeeze; footprint must refuse.
    floor = _wide_room(size=15)
    floor -= {(7, y) for y in range(15) if y != 7}
    live = parse_map(_floor_map(floor, robot_px=(3, 7)))
    with pytest.raises(NoPathError):
        plan_goto_waypoints(
            live, (15.0, 35.0), (55.0, 35.0), spacing_cm=20, robot_radius_cm=10.0
        )


@case("F15-S09")
def _(ctx):
    live = parse_map(
        {
            "pixelSize": 5,
            "layers": [],
            "entities": [{"type": "robot_position", "points": [0, 0], "metaData": {}}],
        }
    )
    with pytest.raises((NoPathError, ValueError)):
        plan_goto_waypoints(
            live, (0.0, 0.0), (10.0, 0.0), spacing_cm=20, robot_radius_cm=15.0
        )


@case("F15-S10")
def _(ctx):
    with pytest.raises(ValueError, match="robot_radius"):
        NavigationController(FakeValetudoApi(_floor_map({(0, 0)})), robot_radius_cm=-3)


@case("F15-S11")
def _(ctx):
    floor = _wide_room(size=20)
    live = parse_map(_floor_map(floor, robot_px=(10, 10)))
    with pytest.raises(NoPathError, match="footprint|narrower|freespace"):
        plan_goto_waypoints(
            live, (50.0, 50.0), (70.0, 50.0), spacing_cm=20, robot_radius_cm=200.0
        )


@case("F15-S12")
def _(ctx):
    floor = _wide_room(size=12)
    clear = erode_freespace(floor, radius_px=2)
    # Chord hugging the outer rim is clear on raw floor but not on eroded.
    assert segment_on_floor(floor, (0, 2), (11, 2)) is True
    assert segment_on_floor(clear, (0, 2), (11, 2)) is False


@case("F15-S13")
def _(ctx):
    floor = {(x, y) for x in range(8) for y in range(3)}
    live = parse_map(_floor_map(floor, robot_px=(1, 1)))
    with pytest.raises(NoPathError):
        plan_point_goto_sections(
            live,
            (5.0, 5.0),
            (30.0, 5.0),
            spacing_cm=20,
            robot_radius_cm=10.0,
        )


@case("F15-S14")
def _(ctx):
    # 5.1 cm at 5 cm/px must ceil to 2 px, not truncate to 1.
    assert robot_radius_px(5, 5.1) == 2
    assert robot_radius_px(5, 5.0) == 1


@case("F15-S15")
def _(ctx):
    floor = _wide_room(size=14)
    wall = {(x, 7) for x in range(3, 11)}
    live = parse_map(_floor_map(floor, wall=wall, robot_px=(2, 2)))
    with pytest.raises(NoPathError):
        plan_goto_waypoints(
            live, (20.0, 20.0), (20.0, 50.0), spacing_cm=20, robot_radius_cm=10.0
        )


@case("F15-S16")
def _(ctx):
    floor = _wide_room(size=80)
    t0 = time.perf_counter()
    clear = erode_freespace(floor, radius_px=3)
    live = parse_map(_floor_map(floor, robot_px=(40, 40)))
    plan_goto_waypoints(
        live, (200.0, 200.0), (250.0, 200.0), spacing_cm=40, robot_radius_cm=15.0
    )
    assert clear
    assert time.perf_counter() - t0 < 5.0


@case("F15-S17")
def _(ctx):
    assert robot_radius_px(5, 0.0) == 0


@case("F15-S18")
def _(ctx):
    floor = {(1, 1), (2, 1)}
    assert cell_has_footprint_clearance(floor, (1, 1), 0) is True
    assert cell_has_footprint_clearance(floor, (0, 0), 0) is False


@case("F15-S19")
def _(ctx):
    # Only a zero-width corridor remains → reroute fails under footprint.
    floor = {(x, y) for x in range(10) for y in range(3)}
    api = FakeValetudoApi(_floor_map(floor, robot_px=(1, 1)))
    api.robot_cm = (5.0, 5.0)
    api.state_value = "idle"

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.state_value = "idle"
        api.robot_cm = (x, y)

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=5,
        poll_seconds=0.01,
        waypoint_timeout=0.2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=True,
        reroute_min_interval_s=0,
        max_reroutes=2,
        spacing_cm=15,
        robot_radius_cm=10.0,
        reroute_fail_limit=1,
    )
    with pytest.raises(ValetudoApiError, match="Re-route failed|footprint|freespace"):
        asyncio.run(
            nav.run_waypoints([(20.0, 5.0), (40.0, 5.0)], goal_cm=(40.0, 5.0))
        )
    assert nav.progress.status == "failed"


@case("F15-S20")
def _(ctx):
    floor = _wide_room(size=22)
    live = parse_map(_floor_map(floor, robot_px=(11, 11)))
    wps = plan_goto_waypoints(
        live, (55.0, 55.0), (85.0, 55.0), spacing_cm=15, robot_radius_cm=10.0
    )
    clear = erode_freespace(floor, radius_px=robot_radius_px(5, 10.0))
    assert all(
        (int(round(x / 5)), int(round(y / 5))) in clear for x, y in wps
    )


@case("F15-S21")
def _(ctx):
    from robots_second_brain import const

    assert const.DEFAULT_ROBOT_RADIUS_CM == DEFAULT_ROBOT_RADIUS_CM
    assert DEFAULT_ROBOT_RADIUS_CM == 15.0


@case("F15-S22")
def _(ctx):
    floor = _wide_room(size=10)
    before = copy.copy(floor)
    _ = erode_freespace(floor, radius_px=2)
    assert floor == before


@case("F15-S23")
def _(ctx):
    # Diagonal-only stepping stones: zero-width A* might zigzag; footprint refuses.
    floor = {(i, i) for i in range(8)} | {(i + 1, i) for i in range(7)}
    live = parse_map(_floor_map(floor, robot_px=(0, 0)))
    with pytest.raises(NoPathError):
        plan_goto_waypoints(
            live, (0.0, 0.0), (35.0, 35.0), spacing_cm=20, robot_radius_cm=10.0
        )


@case("F15-S24")
def _(ctx):
    floor = _wide_room(size=16)
    live = parse_map(_floor_map(floor, robot_px=(8, 8)))
    # Goal far outside the map — no cleared cell within snap radius.
    with pytest.raises((NoPathError, ValueError)):
        plan_goto_waypoints(
            live, (40.0, 40.0), (5000.0, 5000.0), spacing_cm=20, robot_radius_cm=15.0
        )


@case("F15-S25")
def _(ctx):
    from robots_second_brain.navigation import dedupe_waypoints

    floor = _wide_room(size=24)
    live = parse_map(_floor_map(floor, robot_px=(12, 12)))
    wps = plan_goto_waypoints(
        live, (60.0, 60.0), (100.0, 60.0), spacing_cm=10, robot_radius_cm=10.0
    )
    deduped = dedupe_waypoints(wps, min_distance_cm=5)
    assert deduped
    assert deduped[-1] == wps[-1]
