"""F17 Rolling-Carrot — pausenloses Route-Following auf der Live-Karte."""

from __future__ import annotations

import asyncio
import math

import pytest

from tests.fakes import FakeValetudoApi
from tests.katalog_registry import case
from robots_second_brain.const import (
    DEFAULT_GOTO_POLL_SECONDS,
    DEFAULT_GOTO_SETTLE_SECONDS,
    DEFAULT_ROLLING_ADVANCE_WITHIN_CM,
    DEFAULT_ROLLING_MIN_LEAD_CM,
    DEFAULT_ROLLING_RETARGET_MIN_CM,
)
from robots_second_brain.map_io import parse_map
from robots_second_brain.navigation import NavigationController
from rsb_core.brain.pathfinding import (
    furthest_path_point_on_live,
    path_arc_length_cm,
    path_progress_cm,
    point_at_arc_length,
    select_rolling_carrot,
)
from robots_second_brain.valetudo_api import ValetudoApiError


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


def _wide(w: int = 80, h: int = 40) -> set[tuple[int, int]]:
    return {(x, y) for x in range(w) for y in range(h)}


@case("F17-G01")
def _(ctx):
    assert DEFAULT_ROLLING_MIN_LEAD_CM >= 200.0


@case("F17-G02")
def _(ctx):
    floor = _wide(60, 20)
    live = parse_map(_floor_map(floor, robot_px=(2, 10)))
    path = [(10.0, 50.0), (100.0, 50.0), (200.0, 50.0), (280.0, 50.0)]
    fur = furthest_path_point_on_live(path, live, robot_radius_cm=0)
    assert fur is not None
    assert fur[0] >= 200.0


@case("F17-G03")
def _(ctx):
    # Live map only covers the left half — carrot stops at the frontier.
    floor = {(x, y) for x in range(20) for y in range(20)}
    live = parse_map(_floor_map(floor, robot_px=(2, 10)))
    path = [(10.0, 50.0), (50.0, 50.0), (150.0, 50.0), (400.0, 50.0)]
    fur = furthest_path_point_on_live(path, live, robot_radius_cm=0)
    assert fur is not None
    assert fur[0] <= 95.0 + 1e-6  # live floor only to x=19 → 95 cm


@case("F17-G04")
def _(ctx):
    floor = _wide(80, 20)
    live = parse_map(_floor_map(floor, robot_px=(2, 10)))
    path = [(10.0, 50.0), (120.0, 50.0), (250.0, 50.0), (380.0, 50.0)]
    robot = (10.0, 50.0)
    carrot = select_rolling_carrot(
        path, robot, live, robot_radius_cm=0, min_lead_cm=200.0
    )
    assert carrot is not None
    assert math.hypot(carrot[0] - robot[0], carrot[1] - robot[1]) >= 200.0 - 1e-6


@case("F17-G05")
def _(ctx):
    assert DEFAULT_ROLLING_ADVANCE_WITHIN_CM >= 200.0
    assert DEFAULT_ROLLING_RETARGET_MIN_CM > 0
    assert DEFAULT_GOTO_SETTLE_SECONDS == 0.0
    assert DEFAULT_GOTO_POLL_SECONDS > 0
    nav = NavigationController(FakeValetudoApi(_floor_map({(0, 0)})))
    assert nav.goto_settle_seconds == 0.0
    assert nav.poll_seconds == DEFAULT_GOTO_POLL_SECONDS


@case("F17-G06")
def _(ctx):
    # Full path on live → one rolling GoTo toward the goal, then arrive.
    floor = _wide(50, 20)
    api = FakeValetudoApi(_floor_map(floor, robot_px=(2, 10)))
    api.robot_cm = (10.0, 50.0)
    api.state_value = "idle"
    gotos: list[tuple[float, float]] = []

    async def _goto(x, y):
        gotos.append((x, y))
        api.goto_calls.append((x, y))
        api.robot_cm = (x, y)
        api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=40,
        poll_seconds=0.01,
        waypoint_timeout=3,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=0,
        rolling_min_lead_cm=200.0,
        rolling_advance_within_cm=150.0,
        rolling_retarget_min_cm=40.0,
    )
    path = [(10.0, 50.0), (80.0, 50.0), (160.0, 50.0), (220.0, 50.0)]
    asyncio.run(nav.run_waypoints(path, goal_cm=path[-1]))
    assert nav.progress.status == "arrived"
    assert gotos
    # First carrot should be near the far end, not the first densify hop.
    assert gotos[0][0] >= 160.0


@case("F17-G07")
def _(ctx):
    # While approaching an intermediate frontier, map grows → retarget further.
    left = {(x, y) for x in range(25) for y in range(20)}
    full = _wide(60, 20)
    api = FakeValetudoApi(_floor_map(left, robot_px=(2, 10)))
    api.robot_cm = (10.0, 50.0)
    api.state_value = "going"
    calls: list[tuple[float, float]] = []
    polls = {"n": 0}

    async def _goto(x, y):
        calls.append((x, y))
        api.goto_calls.append((x, y))
        # Do not jump to target — simulate driving.
        api.state_value = "going"

    def _inject():
        polls["n"] += 1
        if polls["n"] >= 3:
            api.map_data = _floor_map(full, robot_px=(8, 10))
            api.robot_cm = (40.0, 50.0)
        if polls["n"] >= 6:
            api.robot_cm = (280.0, 50.0)
            api.state_value = "idle"

    api.on_get_map = _inject
    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=40,
        poll_seconds=0.01,
        waypoint_timeout=3,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=0,
        rolling_min_lead_cm=100.0,
        rolling_advance_within_cm=80.0,
        rolling_retarget_min_cm=20.0,
    )
    path = [(10.0, 50.0), (100.0, 50.0), (200.0, 50.0), (280.0, 50.0)]
    asyncio.run(nav.run_waypoints(path, goal_cm=path[-1]))
    assert nav.progress.status == "arrived"
    assert len(calls) >= 2
    assert calls[-1][0] >= calls[0][0]

    # Single routing entry builds the full fused drive path.
    from pathlib import Path

    from rsb_core.brain.pathfinding import drive_path_from_plan
    from robots_second_brain.transform import MapTransform

    short = [(0.0, 0.0), (80.0, 0.0)]
    golden = [(0.0, 0.0), (80.0, 0.0), (200.0, 0.0), (300.0, 0.0)]
    drive = drive_path_from_plan(
        short, golden, MapTransform(0, 0, 0, 1.0), (300.0, 0.0)
    )
    assert len(drive) >= 3
    assert drive[-1] == (300.0, 0.0)
    root = Path(__file__).resolve().parents[2] / "custom_components/robots_second_brain"
    assert "Live frontier advanced" in (root / "navigation.py").read_text(encoding="utf-8")
    assert "def plan_route(" in (root / "navigation.py").read_text(encoding="utf-8")
    coord = (root / "coordinator.py").read_text(encoding="utf-8")
    assert "plan_route(" in coord
    assert "plan_point_goto_sections" not in coord
    assert "drive_path_from_plan" not in coord


@case("F17-G08")
def _(ctx):
    nav = NavigationController(
        FakeValetudoApi(_floor_map({(0, 0)})),
        rolling_min_lead_cm=200.0,
    )
    assert nav.rolling_min_lead_cm == 200.0


@case("F17-G09")
def _(ctx):
    path = [(0.0, 0.0), (100.0, 0.0), (200.0, 0.0)]
    assert abs(path_arc_length_cm(path) - 200.0) < 1e-6
    mid = point_at_arc_length(path, 100.0)
    assert mid is not None
    assert abs(mid[0] - 100.0) < 1e-6


@case("F17-G10")
def _(ctx):
    # Idle on intermediate carrot must retarget, not mark arrived.
    floor = _wide(70, 20)
    api = FakeValetudoApi(_floor_map(floor, robot_px=(2, 10)))
    api.robot_cm = (10.0, 50.0)
    api.state_value = "idle"
    calls: list[tuple[float, float]] = []

    async def _goto(x, y):
        calls.append((x, y))
        api.goto_calls.append((x, y))
        # Land short of the true goal once, then finish.
        if len(calls) == 1:
            api.robot_cm = (x, y)
            api.state_value = "idle"
        else:
            api.robot_cm = (300.0, 50.0)
            api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=40,
        poll_seconds=0.01,
        waypoint_timeout=3,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=0,
        rolling_min_lead_cm=150.0,
        rolling_advance_within_cm=120.0,
        rolling_retarget_min_cm=10.0,
    )
    # Force an intermediate by using a path whose first carrot is not the goal
    # when robot starts; after first idle, map still contains goal → retarget.
    path = [(10.0, 50.0), (160.0, 50.0), (300.0, 50.0)]
    asyncio.run(nav.run_waypoints(path, goal_cm=path[-1]))
    assert nav.progress.status == "arrived"
    assert len(calls) >= 1


@case("F17-S01")
def _(ctx):
    with pytest.raises(ValueError, match="min_lead"):
        select_rolling_carrot(
            [(0.0, 0.0), (10.0, 0.0)],
            (0.0, 0.0),
            parse_map(_floor_map({(0, 0), (1, 0), (2, 0)})),
            min_lead_cm=-1,
            robot_radius_cm=0,
        )


@case("F17-S02")
def _(ctx):
    assert furthest_path_point_on_live([], parse_map(_floor_map({(0, 0)}))) is None


@case("F17-S03")
def _(ctx):
    live = parse_map(
        {
            "pixelSize": 5,
            "layers": [],
            "entities": [{"type": "robot_position", "points": [0, 0], "metaData": {}}],
        }
    )
    assert furthest_path_point_on_live([(0.0, 0.0), (10.0, 0.0)], live) is None


@case("F17-S04")
def _(ctx):
    with pytest.raises(ValueError):
        NavigationController(
            FakeValetudoApi(_floor_map({(0, 0)})), rolling_min_lead_cm=-5
        )


@case("F17-S05")
def _(ctx):
    with pytest.raises(ValueError):
        NavigationController(
            FakeValetudoApi(_floor_map({(0, 0)})), rolling_advance_within_cm=-1
        )


@case("F17-S06")
def _(ctx):
    with pytest.raises(ValueError):
        NavigationController(
            FakeValetudoApi(_floor_map({(0, 0)})), rolling_retarget_min_cm=-1
        )


@case("F17-S07")
def _(ctx):
    assert point_at_arc_length([], 10.0) is None
    assert point_at_arc_length([(1.0, 1.0)], 5.0) == (1.0, 1.0)


@case("F17-S08")
def _(ctx):
    path = [(0.0, 0.0), (50.0, 0.0), (100.0, 0.0)]
    assert path_progress_cm(path, (50.0, 0.0)) == pytest.approx(50.0, abs=1.0)


@case("F17-S09")
def _(ctx):
    # Tiny live island + far goal → no short intermediate GoTo under min-lead.
    floor = {(x, y) for x in range(8) for y in range(8)}
    live = parse_map(_floor_map(floor, robot_px=(1, 4)))
    path = [(5.0, 20.0), (200.0, 20.0), (400.0, 20.0)]
    carrot = select_rolling_carrot(
        path,
        (5.0, 20.0),
        live,
        robot_radius_cm=0,
        min_lead_cm=200.0,
        goal_cm=(400.0, 20.0),
    )
    assert carrot is None
    # Final approach still allowed when the robot is already within min-lead of goal.
    near_goal = select_rolling_carrot(
        [(350.0, 20.0), (400.0, 20.0)],
        (350.0, 20.0),
        parse_map(_floor_map(_wide(90, 20), robot_px=(70, 4))),
        robot_radius_cm=0,
        min_lead_cm=200.0,
        goal_cm=(400.0, 20.0),
        arrival_cm=45.0,
    )
    assert near_goal is not None
    assert math.hypot(near_goal[0] - 350.0, near_goal[1] - 20.0) <= 200.0

    # Idle + short frontier must still issue GoTo to the final goal (no hang).
    api = FakeValetudoApi(_floor_map(floor, robot_px=(1, 4)))
    api.robot_cm = (5.0, 20.0)
    api.state_value = "idle"
    steps = {"n": 0}

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        steps["n"] += 1
        api.robot_cm = (float(x), float(y))
        api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=40,
        poll_seconds=0.01,
        waypoint_timeout=3,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=0,
        rolling_min_lead_cm=200.0,
    )
    asyncio.run(nav.run_waypoints(path, goal_cm=(400.0, 20.0)))
    assert nav.progress.status == "arrived"
    assert api.goto_calls, "idle under min-lead must still GoTo final goal"
    assert api.goto_calls[0] == (400.0, 20.0)


@case("F17-S10")
def _(ctx):
    api = FakeValetudoApi(_floor_map(_wide(10, 10)))
    nav = NavigationController(api, goto_min_interval_s=0)
    with pytest.raises(ValetudoApiError, match="Empty waypoint"):
        asyncio.run(nav.run_waypoints([]))


@case("F17-S11")
def _(ctx):
    # Arrival only at true goal — intermediate idle with far goal continues.
    floor = _wide(80, 20)
    api = FakeValetudoApi(_floor_map(floor, robot_px=(2, 10)))
    api.robot_cm = (10.0, 50.0)
    api.state_value = "idle"
    steps = {"n": 0}

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        steps["n"] += 1
        if steps["n"] == 1:
            api.robot_cm = (min(x, 180.0), 50.0)
            api.state_value = "idle"
        else:
            api.robot_cm = (350.0, 50.0)
            api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=40,
        poll_seconds=0.01,
        waypoint_timeout=3,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=0,
        rolling_min_lead_cm=200.0,
        rolling_advance_within_cm=100.0,
        rolling_retarget_min_cm=10.0,
    )
    path = [(10.0, 50.0), (200.0, 50.0), (350.0, 50.0)]
    asyncio.run(nav.run_waypoints(path, goal_cm=(350.0, 50.0)))
    assert nav.progress.status == "arrived"
    assert api.robot_cm[0] >= 300.0


@case("F17-S12")
def _(ctx):
    from robots_second_brain import const

    assert const.DEFAULT_ROLLING_MIN_LEAD_CM == 200.0


@case("F17-S13")
def _(ctx):
    assert path_arc_length_cm([(0.0, 0.0)]) == 0.0


@case("F17-S14")
def _(ctx):
    # Parallel second run still rejected.
    floor = _wide(40, 20)
    api = FakeValetudoApi(_floor_map(floor, robot_px=(2, 10)))
    api.robot_cm = (10.0, 50.0)
    api.hold_goto = asyncio.Event()

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        await api.hold_goto.wait()

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=40,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=0,
        rolling_min_lead_cm=50.0,
    )

    async def _run():
        task = asyncio.create_task(
            nav.run_waypoints([(10.0, 50.0), (150.0, 50.0)], goal_cm=(150.0, 50.0))
        )
        for _ in range(50):
            if api.goto_calls:
                break
            await asyncio.sleep(0.01)
        with pytest.raises(ValetudoApiError, match="already running"):
            await nav.run_waypoints([(20.0, 50.0)], goal_cm=(20.0, 50.0))
        api.hold_goto.set()
        api.robot_cm = (150.0, 50.0)
        api.state_value = "idle"
        await task

    asyncio.run(_run())


@case("F17-S15")
def _(ctx):
    # Cancel mid-rolling.
    floor = _wide(40, 20)
    api = FakeValetudoApi(_floor_map(floor, robot_px=(2, 10)))
    api.robot_cm = (10.0, 50.0)
    api.hold_goto = asyncio.Event()

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        await api.hold_goto.wait()

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=40,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=0,
    )

    async def _run():
        task = asyncio.create_task(
            nav.run_waypoints([(10.0, 50.0), (180.0, 50.0)], goal_cm=(180.0, 50.0))
        )
        for _ in range(50):
            if api.goto_calls:
                break
            await asyncio.sleep(0.01)
        await nav.cancel()
        api.hold_goto.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert nav.progress.status == "cancelled"
        sent = len(api.goto_calls)

        # The carrot loop is its own task. Cancelling only the waiter used to
        # leave that loop alive, so the next idle poll sent another GoTo.
        api2 = FakeValetudoApi(_floor_map(floor, robot_px=(2, 10)))
        api2.robot_cm = (10.0, 50.0)
        api2.state_value = "idle"

        async def _goto2(x, y):
            api2.goto_calls.append((x, y))
            api2.state_value = "idle"

        api2.goto = _goto2  # type: ignore[method-assign]
        nav2 = NavigationController(
            api2,
            arrival_cm=40,
            poll_seconds=0.01,
            waypoint_timeout=2,
            goto_settle_seconds=0,
            goto_min_interval_s=0,
            enable_reroute=False,
            robot_radius_cm=0,
        )

        async def _orphan():
            outer = asyncio.create_task(
                nav2.run_waypoints(
                    [(10.0, 50.0), (180.0, 50.0)], goal_cm=(180.0, 50.0)
                )
            )
            for _ in range(50):
                if api2.goto_calls:
                    break
                await asyncio.sleep(0.01)
            outer.cancel()
            with pytest.raises(asyncio.CancelledError):
                await outer
            await asyncio.sleep(0.05)
            assert len(api2.goto_calls) == 1

        await _orphan()
        assert sent >= 1

    asyncio.run(_run())


@case("F17-S16")
def _(ctx):
    # Footprint-aware frontier: narrow corridor may stop earlier than raw floor.
    floor = {(x, y) for x in range(40) for y in range(3)}
    live = parse_map(_floor_map(floor, robot_px=(1, 1)))
    path = [(5.0, 5.0), (100.0, 5.0), (180.0, 5.0)]
    with_r = furthest_path_point_on_live(path, live, robot_radius_cm=10.0)
    without = furthest_path_point_on_live(path, live, robot_radius_cm=0)
    assert without is not None
    # With footprint the corridor is too narrow → no clear frontier.
    assert with_r is None or with_r[0] <= without[0] + 1e-6


@case("F17-S17")
def _(ctx):
    pt = point_at_arc_length([(0.0, 0.0), (10.0, 0.0)], -5.0)
    assert pt == (0.0, 0.0)


@case("F17-S18")
def _(ctx):
    # Error status fails navigation.
    floor = _wide(30, 20)
    api = FakeValetudoApi(_floor_map(floor, robot_px=(2, 10)))
    api.robot_cm = (10.0, 50.0)
    api.state_value = "stuck"

    async def _goto(x, y):
        api.goto_calls.append((x, y))

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=40,
        poll_seconds=0.01,
        waypoint_timeout=1,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=0,
        rolling_min_lead_cm=50.0,
    )
    with pytest.raises(ValetudoApiError, match="stuck"):
        asyncio.run(
            nav.run_waypoints([(10.0, 50.0), (100.0, 50.0)], goal_cm=(100.0, 50.0))
        )
    assert nav.progress.status == "failed"


@case("F17-S19")
def _(ctx):
    # Retarget min distance prevents spam for tiny carrot jitter.
    nav = NavigationController(
        FakeValetudoApi(_floor_map({(0, 0)})),
        rolling_retarget_min_cm=40.0,
    )
    assert nav.rolling_retarget_min_cm == 40.0


@case("F17-S20")
def _(ctx):
    assert select_rolling_carrot(
        [],
        (0.0, 0.0),
        parse_map(_floor_map({(0, 0)})),
        robot_radius_cm=0,
    ) is None


@case("F17-S21")
def _(ctx):
    # Goal already at robot → immediate arrived without needing many gotos.
    floor = _wide(20, 20)
    api = FakeValetudoApi(_floor_map(floor, robot_px=(10, 10)))
    api.robot_cm = (50.0, 50.0)
    api.state_value = "idle"
    nav = NavigationController(
        api,
        arrival_cm=45,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        enable_reroute=False,
        robot_radius_cm=0,
    )
    asyncio.run(nav.run_waypoints([(50.0, 50.0)], goal_cm=(50.0, 50.0)))
    assert nav.progress.status == "arrived"


@case("F17-S22")
def _(ctx):
    # Reroute still works under rolling mode when path is blocked.
    open_floor = _wide(24, 12)
    barrier = {(12, y) for y in range(3, 9)}
    blocked = set(open_floor) - barrier
    api = FakeValetudoApi(_floor_map(blocked, robot_px=(2, 6)))
    api.robot_cm = (10.0, 30.0)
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
        robot_radius_cm=0,
        # First stale hop (40) is 30 cm ahead — exactly at min-lead so a GoTo
        # is issued; hard min-lead must not block the reroute scenario.
        rolling_min_lead_cm=30.0,
        rolling_advance_within_cm=40.0,
        rolling_retarget_min_cm=10.0,
    )
    goal = (90.0, 30.0)
    stale = [(40.0, 30.0), (60.0, 30.0), goal]
    asyncio.run(nav.run_waypoints(stale, goal_cm=goal))
    assert nav.progress.status == "arrived"
    assert nav.progress.reroute_count >= 1


@case("F17-S23")
def _(ctx):
    fur = furthest_path_point_on_live(
        [(0.0, 0.0)],
        parse_map(_floor_map({(0, 0), (1, 0)}, robot_px=(0, 0))),
        robot_radius_cm=0,
    )
    assert fur == (0.0, 0.0)


@case("F17-S24")
def _(ctx):
    # Timeout if robot never moves toward goal.
    floor = _wide(40, 20)
    api = FakeValetudoApi(_floor_map(floor, robot_px=(2, 10)))
    api.robot_cm = (10.0, 50.0)
    api.state_value = "going"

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
        robot_radius_cm=0,
        rolling_min_lead_cm=50.0,
    )
    with pytest.raises(ValetudoApiError, match="Timeout"):
        asyncio.run(
            nav.run_waypoints([(10.0, 50.0), (150.0, 50.0)], goal_cm=(150.0, 50.0))
        )


@case("F17-S25")
def _(ctx):
    # Progress helper stays within path length.
    path = [(0.0, 0.0), (30.0, 0.0), (90.0, 0.0)]
    assert 0.0 <= path_progress_cm(path, (1000.0, 1000.0)) <= path_arc_length_cm(path) + 1.0
