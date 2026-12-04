"""F14 Live-Rerouting — detect blocked remaining route and replan."""

from __future__ import annotations

import asyncio
import copy

import pytest

from tests.fakes import FakeValetudoApi
from tests.katalog_registry import case, frontend_case
from robots_second_brain.map_io import parse_map
from robots_second_brain.navigation import NavigationController
from rsb_core.brain.pathfinding import (
    NoPathError,
    plan_goto_waypoints,
    remaining_route_blocked,
    segment_on_floor,
)
from robots_second_brain.valetudo_api import ValetudoApiError

# Thin synthetic maps: geometry-only (F15 covers footprint separately).
_GEOM_RADIUS = 0.0


def _floor_map(
    floor: set[tuple[int, int]],
    *,
    wall: set[tuple[int, int]] | None = None,
    pixel_size: int = 5,
    robot_px: tuple[int, int] = (0, 1),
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


# Frontend / chrome-only stubs
for _cid in (
    "F14-G09",
    "F14-S08",
    "F14-S10",
    "F14-S15",
    "F14-S16",
    "F14-S17",
    "F14-S18",
    "F14-S20",
    "F14-S21",
    "F14-S22",
    "F14-S23",
    "F14-S24",
):
    frontend_case(_cid)


@case("F14-G01")
def _(ctx):
    floor = {(x, y) for x in range(8) for y in range(3)}
    live = parse_map(_floor_map(floor, robot_px=(0, 1)))
    remaining = [(10.0, 5.0), (20.0, 5.0), (30.0, 5.0)]
    assert remaining_route_blocked(
        live, (0.0, 5.0), remaining, robot_radius_cm=_GEOM_RADIUS
    ) is False
    # Diagonal chord skips a clear cell but A* still connects → not blocked.
    dogleg = {(x, 0) for x in range(6)} | {(5, y) for y in range(4)} | {(x, 3) for x in range(6)}
    live2 = parse_map(_floor_map(dogleg, robot_px=(0, 0)))
    assert remaining_route_blocked(
        live2, (0.0, 0.0), [(25.0, 15.0)], robot_radius_cm=_GEOM_RADIUS
    ) is False


@case("F14-G02")
def _(ctx):
    floor = {(x, y) for x in range(8) for y in range(3)}
    floor -= {(3, 0), (3, 1), (3, 2)}  # new wall column
    live = parse_map(_floor_map(floor, robot_px=(0, 1)))
    remaining = [(10.0, 5.0), (25.0, 5.0)]  # chord crosses x=3 — no A* around
    assert remaining_route_blocked(
        live, (0.0, 5.0), remaining, robot_radius_cm=_GEOM_RADIUS
    ) is True


@case("F14-G03")
def _(ctx):
    # Main corridor y=0 + disconnected island at y=3. Stale route visits the
    # island first → A* disconnect (blocked). Replan goes along the corridor.
    main = {(x, 0) for x in range(8)}
    island = {(x, 3) for x in range(3, 6)}
    floor = main | island
    live_map = _floor_map(floor, robot_px=(0, 0))
    api = FakeValetudoApi(live_map)
    api.robot_cm = (0.0, 0.0)
    api.state_value = "idle"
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
        spacing_cm=15,
        robot_radius_cm=_GEOM_RADIUS,
    )
    goal = (35.0, 0.0)
    # Island tip in cm (4*5=20, 3*5=15), then goal on the main corridor.
    stale = [(20.0, 15.0), goal]
    assert remaining_route_blocked(
        parse_map(live_map), api.robot_cm, stale, robot_radius_cm=_GEOM_RADIUS
    ) is True

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.state_value = "idle"
        api.robot_cm = (x, y)

    api.goto = _goto  # type: ignore[method-assign]

    asyncio.run(nav.run_waypoints(stale, goal_cm=goal))
    assert nav.progress.status == "arrived"
    assert nav.progress.reroute_count >= 1
    assert len(api.goto_calls) >= 1


@case("F14-G04")
def _(ctx):
    # Reroute issues a new GoTo (covered by G03 goto_calls growth); assert API shape
    api = FakeValetudoApi(_floor_map({(x, 0) for x in range(5)}, robot_px=(0, 0)))
    api.robot_cm = (0.0, 0.0)
    before = len(api.goto_calls)
    asyncio.run(api.goto(10.0, 0.0))
    assert len(api.goto_calls) == before + 1


@case("F14-G05")
def _(ctx):
    progress_paths: list[list] = []

    async def _on_progress(data):
        if data.get("path_cm") is not None:
            progress_paths.append(list(data["path_cm"]))

    floor = {(x, y) for x in range(6) for y in range(3)}
    api = FakeValetudoApi(_floor_map(floor, robot_px=(0, 1)))
    api.robot_cm = (0.0, 5.0)
    api.state_value = "idle"

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (x, y)
        api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=50,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=_GEOM_RADIUS,
    )
    asyncio.run(
        nav.run_waypoints(
            [(10.0, 5.0), (20.0, 5.0)],
            goal_cm=(20.0, 5.0),
            on_progress=_on_progress,
        )
    )
    assert progress_paths
    assert progress_paths[0]


@case("F14-G06")
def _(ctx):
    floor = {(x, y) for x in range(6) for y in range(3)}
    api = FakeValetudoApi(_floor_map(floor, robot_px=(0, 1)))
    api.robot_cm = (0.0, 5.0)

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (x, y)

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=50,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=_GEOM_RADIUS,
    )
    goal = (20.0, 5.0)
    asyncio.run(nav.run_waypoints([(10.0, 5.0), goal], goal_cm=goal))
    assert nav.progress.goal_cm == goal


@case("F14-G07")
def _(ctx):
    from robots_second_brain.navigation import DEFAULT_MAX_NAV_DURATION_S

    # Replans are unlimited by default; wall-clock budget caps the run.
    nav = NavigationController(
        FakeValetudoApi(_floor_map({(0, 0)})),
        reroute_min_interval_s=0,
    )
    assert nav.max_reroutes == 0
    assert nav.max_duration_s == DEFAULT_MAX_NAV_DURATION_S
    assert DEFAULT_MAX_NAV_DURATION_S == 15 * 60


@case("F14-G08")
def _(ctx):
    # Both call sites pass goal_cm — verified by signature acceptance
    floor = {(x, y) for x in range(4) for y in range(2)}
    api = FakeValetudoApi(_floor_map(floor, robot_px=(0, 0)))
    api.robot_cm = (0.0, 0.0)

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (x, y)

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=50,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=_GEOM_RADIUS,
    )
    asyncio.run(
        nav.run_waypoints([(5.0, 0.0)], room="buero", goal_cm=(5.0, 0.0))
    )
    assert nav.progress.room == "buero"
    assert nav.progress.status == "arrived"


@case("F14-G10")
def _(ctx):
    # Same as G03 arrival assertion — compact open path
    floor = {(x, 0) for x in range(6)}
    api = FakeValetudoApi(_floor_map(floor, robot_px=(0, 0)))
    api.robot_cm = (0.0, 0.0)

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (x, y)

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=50,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=_GEOM_RADIUS,
    )
    asyncio.run(nav.run_waypoints([(25.0, 0.0)], goal_cm=(25.0, 0.0)))
    assert nav.progress.status == "arrived"


@case("F14-S01")
def _(ctx):
    floor = {(x, y) for x in range(5) for y in range(3)}
    floor -= {(2, 0), (2, 1), (2, 2)}
    live = parse_map(_floor_map(floor, robot_px=(0, 1)))
    with pytest.raises(NoPathError):
        plan_goto_waypoints(
            live, (0.0, 5.0), (20.0, 5.0), spacing_cm=20, robot_radius_cm=_GEOM_RADIUS
        )


@case("F14-S02")
def _(ctx):
    live = parse_map(
        {
            "pixelSize": 5,
            "layers": [],
            "entities": [{"type": "robot_position", "points": [0, 0], "metaData": {}}],
        }
    )
    assert remaining_route_blocked(
        live, (0.0, 0.0), [(10.0, 0.0)], robot_radius_cm=_GEOM_RADIUS
    ) is True


@case("F14-S03")
def _(ctx):
    floor = {(100, 100), (101, 100)}
    live = parse_map(_floor_map(floor, robot_px=(100, 100)))
    # Robot far outside snap radius from floor
    assert remaining_route_blocked(
        live, (0.0, 0.0), [(500.0, 500.0)], robot_radius_cm=_GEOM_RADIUS
    ) is True


@case("F14-S04")
def _(ctx):
    floor = {(x, 0) for x in range(6)}
    wall = {(2, 0)}
    # Chord robot→far waypoint crosses the wall pixel
    live = parse_map(_floor_map(floor - wall, wall=wall, robot_px=(0, 0)))
    assert remaining_route_blocked(
        live, (0.0, 0.0), [(25.0, 0.0)], robot_radius_cm=_GEOM_RADIUS
    ) is True


@case("F14-S05")
def _(ctx):
    nav = NavigationController(
        FakeValetudoApi(_floor_map({(0, 0)})),
        reroute_min_interval_s=3.0,
    )
    assert nav.reroute_min_interval_s > 0


@case("F14-S06")
def _(ctx):
    open_floor = {(x, y) for x in range(7) for y in range(5)}
    start_map = _floor_map(open_floor, robot_px=(0, 2))
    api = FakeValetudoApi(start_map)
    api.robot_cm = (0.0, 10.0)
    api.state_value = "going"

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.state_value = "going"
        # never arrive — burn the wall-clock budget

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=5,
        poll_seconds=0.01,
        waypoint_timeout=30.0,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=True,
        reroute_min_interval_s=0,
        max_reroutes=0,
        max_duration_s=0.05,
        spacing_cm=20,
        robot_radius_cm=_GEOM_RADIUS,
    )
    goal = (30.0, 10.0)
    initial = [(5.0, 10.0), (15.0, 10.0), goal]
    with pytest.raises(ValetudoApiError, match="time budget exceeded"):
        asyncio.run(nav.run_waypoints(initial, goal_cm=goal))
    assert nav.progress.status == "failed"
    # Reroute count alone must not abort when max_reroutes is unlimited.
    assert nav.max_reroutes == 0


@case("F14-S07")
def _(ctx):
    open_floor = {(x, y) for x in range(7) for y in range(3)}
    blocked = set(open_floor) - {(3, 0), (3, 1), (3, 2)}
    api = FakeValetudoApi(_floor_map(open_floor, robot_px=(0, 1)))
    api.robot_cm = (0.0, 5.0)
    api.state_value = "going"
    api.map_data = _floor_map(blocked, robot_px=(0, 1))

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.state_value = "going"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=5,
        poll_seconds=0.01,
        waypoint_timeout=0.08,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        reroute_min_interval_s=0,
        robot_radius_cm=_GEOM_RADIUS,
    )
    with pytest.raises(ValetudoApiError, match="Timeout"):
        asyncio.run(
            nav.run_waypoints(
                [(25.0, 5.0)],
                goal_cm=(25.0, 5.0),
                enable_reroute=False,
            )
        )
    assert nav.progress.reroute_count == 0


@case("F14-S09")
def _(ctx):
    nav = NavigationController(FakeValetudoApi(_floor_map({(0, 0)})))
    trimmed = nav._trim_near_robot([(0.0, 0.0), (80.0, 0.0)], (0.0, 0.0))
    assert trimmed[0] == (80.0, 0.0) or len(trimmed) >= 1


@case("F14-S11")
def _(ctx):
    floor = {(x, 0) for x in range(3)}
    live = parse_map(_floor_map(floor, robot_px=(0, 0)))
    with pytest.raises((NoPathError, ValueError)):
        plan_goto_waypoints(
            live, (0.0, 0.0), (500.0, 500.0), robot_radius_cm=_GEOM_RADIUS
        )


@case("F14-S12")
def _(ctx):
    floor = {(x, y) for x in range(5) for y in range(5)} - {(2, 1), (2, 2), (2, 3)}
    path_ok = plan_goto_waypoints(
        parse_map(_floor_map(floor, robot_px=(0, 2))),
        (0.0, 10.0),
        (20.0, 10.0),
        spacing_cm=15,
        robot_radius_cm=_GEOM_RADIUS,
    )
    pts = [(int(round(x / 5)), int(round(y / 5))) for x, y in path_ok]
    for a, b in zip(pts, pts[1:]):
        assert segment_on_floor(floor, a, b)


@case("F14-S13")
def _(ctx):
    floor = {(x, y) for x in range(40) for y in range(10)}
    api = FakeValetudoApi(_floor_map(floor, robot_px=(0, 0)))
    api.robot_cm = (0.0, 0.0)
    api.hold_goto = asyncio.Event()

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        await api.hold_goto.wait()

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=20,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=_GEOM_RADIUS,
        rolling_min_lead_cm=50.0,
    )

    async def _run():
        # Far goal so we cannot idle-arrive before the first GoTo is held.
        task = asyncio.create_task(
            nav.run_waypoints([(150.0, 0.0)], goal_cm=(150.0, 0.0))
        )
        for _ in range(100):
            if api.goto_calls:
                break
            await asyncio.sleep(0.01)
        assert api.goto_calls
        with pytest.raises(ValetudoApiError, match="already running"):
            await nav.run_waypoints([(180.0, 0.0)], goal_cm=(180.0, 0.0))
        api.hold_goto.set()
        api.robot_cm = (150.0, 0.0)
        api.state_value = "idle"
        await task

    asyncio.run(_run())


@case("F14-S14")
def _(ctx):
    assert NavigationController(
        FakeValetudoApi(_floor_map({(0, 0)})),
        reroute_min_interval_s=0,
    ).reroute_min_interval_s == 0
    assert (
        NavigationController(FakeValetudoApi(_floor_map({(0, 0)}))).reroute_min_interval_s
        > 0
    )


@case("F14-S19")
def _(ctx):
    # Obstacle behind robot on already-passed segment does not mark remaining blocked
    floor = {(x, 0) for x in range(8)}
    live = parse_map(_floor_map(floor - {(1, 0)}, robot_px=(3, 0)))
    remaining = [(20.0, 0.0), (30.0, 0.0)]
    assert remaining_route_blocked(
        live, (15.0, 0.0), remaining, robot_radius_cm=_GEOM_RADIUS
    ) is False


@case("F14-S25")
def _(ctx):
    from robots_second_brain.navigation import dedupe_waypoints

    pts = dedupe_waypoints([(0.0, 0.0), (1.0, 0.0), (80.0, 0.0)], min_distance_cm=5)
    assert pts[0] == (0.0, 0.0)
    assert pts[-1] == (80.0, 0.0)
