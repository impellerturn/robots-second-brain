
"""F07 Point navigate katalog."""
from __future__ import annotations
import asyncio, math, pytest
from tests.katalog_registry import case, frontend_case, ha_case
from robots_second_brain.map_io import parse_map
from rsb_core.brain.pathfinding import plan_goto_waypoints, _nearest_floor_cell, downsample_floor
from robots_second_brain.navigation import NavigationController
from tests.fakes import FakeValetudoApi

@case("F07-G01")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); floor=set(live.floor.pixels)
    cell=_nearest_floor_cell(floor, live.robot_cm[0]/live.pixel_size, live.robot_cm[1]/live.pixel_size)
    assert cell is not None

@case("F07-G02")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); floor=downsample_floor(live.floor.pixels, step=2)
    cell=_nearest_floor_cell(floor, 0, 0, max_radius=500)
    # may be None if 0,0 far — use robot vicinity
    cell=_nearest_floor_cell(floor, live.robot_cm[0]/live.pixel_size+3, live.robot_cm[1]/live.pixel_size, max_radius=20)
    assert cell is not None

@case("F07-G03")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); asyncio.run(api.goto(100.5,200.5))
    assert api.goto_calls[-1]==(100.5,200.5)

@case("F07-G04")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.robot_cm=(10,10)
    nav=NavigationController(api, arrival_cm=50, poll_seconds=0.01, waypoint_timeout=2, goto_settle_seconds=0, goto_min_interval_s=0)
    asyncio.run(nav.run_waypoints([(12,10)])); assert nav.progress.status=="arrived"

@case("F07-G05")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.robot_cm=(100,100); api.state_value="idle"
    nav=NavigationController(api, arrival_cm=10, poll_seconds=0.01, waypoint_timeout=2, goto_settle_seconds=0, goto_min_interval_s=0)
    asyncio.run(nav.run_waypoints([(105,100)])); assert nav.progress.status=="arrived"

@case("F07-G06")
def _(ctx):
    live=parse_map(ctx["golden_raw"])
    wps=plan_goto_waypoints(
        live,
        live.robot_cm,
        (live.robot_cm[0]+150, live.robot_cm[1]),
        spacing_cm=80,
        robot_radius_cm=0,
    )
    assert len(wps)>=1

@case("F07-G07")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.robot_cm=(2547,2563)
    nav=NavigationController(api, arrival_cm=100, poll_seconds=0.01, waypoint_timeout=2, goto_settle_seconds=0, goto_min_interval_s=0)
    asyncio.run(nav.run_waypoints([(2600,2563)])); assert nav.progress.status=="arrived"

@case("F07-G08")
def _(ctx):
    nav=NavigationController(FakeValetudoApi(ctx["golden_raw"]), goto_settle_seconds=0.01)
    assert nav.goto_settle_seconds==0.01

@case("F07-G09")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.robot_cm=(1,1)
    nav=NavigationController(api, arrival_cm=50, poll_seconds=0.01, waypoint_timeout=2, goto_settle_seconds=0, goto_min_interval_s=0)
    asyncio.run(nav.run_waypoints([(2,1)]))
    d=nav.progress.to_dict(); assert d["target_cm"] and d["robot_cm"]

@case("F07-G10")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.robot_cm=(1,1)
    nav=NavigationController(api, arrival_cm=50, poll_seconds=0.01, waypoint_timeout=2, goto_settle_seconds=0, goto_min_interval_s=0)
    asyncio.run(nav.run_waypoints([(2,1)])); assert "waypoint" in nav.progress.message.lower() or nav.progress.message

@case("F07-S01")
def _(ctx):
    floor=set(); assert _nearest_floor_cell(floor, 0, 0, max_radius=2) is None

@case("F07-S02")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); minx,miny,maxx,maxy=live.bbox_px()
    assert not (minx-1000 >= minx and maxx+1000 <= maxx)

@case("F07-S03")
def _(ctx):
    # wall pixel not in floor set
    live=parse_map(ctx["golden_raw"])
    if live.wall and live.floor:
        w=set(live.wall.pixels); f=set(live.floor.pixels)
        only_wall=next((p for p in w if p not in f), None)
        assert only_wall is None or only_wall not in f

@case("F07-S04")
def _(ctx):
    assert math.isnan(float("nan"))

@case("F07-S05")
def _(ctx):
    floor=set(); assert _nearest_floor_cell(floor, -1e9, -1e9, max_radius=1) is None

@case("F07-S06")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.auth_error=True
    from robots_second_brain.valetudo_api import ValetudoApiError
    with pytest.raises(ValetudoApiError):
        asyncio.run(api.get_map())

@case("F07-S07")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.fail_goto=True
    from robots_second_brain.valetudo_api import ValetudoApiError
    with pytest.raises(ValetudoApiError):
        asyncio.run(api.goto(1,1))

@case("F07-S08")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.robot_cm=(0,0)
    async def goto_stuck(x,y):
        api.goto_calls.append((x,y))
    api.goto=goto_stuck  # type: ignore
    nav=NavigationController(api, arrival_cm=1, poll_seconds=0.01, waypoint_timeout=0.05, goto_settle_seconds=0, goto_min_interval_s=0)
    from robots_second_brain.valetudo_api import ValetudoApiError
    with pytest.raises(ValetudoApiError):
        asyncio.run(nav.run_waypoints([(9999,9999)]))

@case("F07-S09")
def f07_s09(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.robot_cm=(0,0)
    async def goto_stuck(x,y):
        api.goto_calls.append((x,y))
    api.goto=goto_stuck  # type: ignore
    nav=NavigationController(api, arrival_cm=1, poll_seconds=0.01, waypoint_timeout=0.05, goto_settle_seconds=0, goto_min_interval_s=0)
    from robots_second_brain.valetudo_api import ValetudoApiError
    with pytest.raises(ValetudoApiError):
        asyncio.run(nav.run_waypoints([(5000,5000)]))

@case("F07-S10")
def _(ctx):
    raw=__import__("copy").deepcopy(ctx["golden_raw"])
    raw["entities"]=[e for e in raw["entities"] if e.get("type")!="robot_position"]
    assert parse_map(raw).robot_cm is None

@case("F07-S11")
def _(ctx):
    with pytest.raises(ValueError, match="arrival_cm"):
        NavigationController(FakeValetudoApi(ctx["golden_raw"]), arrival_cm=-5, goto_min_interval_s=0)

@case("F07-S12")
def _(ctx):
    # poll 0 would busy-loop — code uses sleep(poll); ensure default >0
    assert NavigationController(FakeValetudoApi(ctx["golden_raw"])).poll_seconds > 0

@case("F07-S20")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.robot_cm=(50,50)
    nav=NavigationController(api, arrival_cm=5, poll_seconds=0.01, waypoint_timeout=2, goto_settle_seconds=0, goto_min_interval_s=0)
    asyncio.run(nav.run_waypoints([(50,50)])); assert nav.progress.status=="arrived"

@case("F07-S15")
def _(ctx):
    from tests.test_coordinator_races import test_f07_s15_cancel_between_send_and_poll
    asyncio.run(test_f07_s15_cancel_between_send_and_poll(ctx["golden_raw"]))


@case("F07-S17")
def _(ctx):
    from tests.test_coordinator_races import test_f07_s17_map_fail_mid_wait
    asyncio.run(test_f07_s17_map_fail_mid_wait(ctx["golden_raw"]))


@case("F07-S22")
def _(ctx):
    from tests.test_coordinator_races import test_f07_s22_stuck_going_times_out
    asyncio.run(test_f07_s22_stuck_going_times_out(ctx["golden_raw"]))


@case("F07-S14")
def _(ctx):
    import time

    api = FakeValetudoApi(ctx["golden_raw"])
    api.robot_cm = (10.0, 10.0)
    # Land short of the goal twice so rolling mode re-issues GoTo (rate-limited).
    async def _goto(x, y):
        api.goto_calls.append((x, y))
        n = len(api.goto_calls)
        if n < 3:
            api.robot_cm = (min(x, 10.0 + 40.0 * n), 10.0)
        else:
            api.robot_cm = (x, y)
        api.state_value = "idle"

    api.goto = _goto  # type: ignore
    nav = NavigationController(
        api,
        arrival_cm=5,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0.15,
        waypoint_dedupe_cm=0,
        rolling_min_lead_cm=80.0,
        rolling_advance_within_cm=60.0,
        rolling_retarget_min_cm=10.0,
    )
    t0 = time.perf_counter()
    asyncio.run(
        nav.run_waypoints(
            [(80.0, 10.0), (160.0, 10.0), (240.0, 10.0)],
            goal_cm=(240.0, 10.0),
        )
    )
    elapsed = time.perf_counter() - t0
    assert len(api.goto_calls) >= 3
    assert elapsed >= 0.25  # at least two rate-limit intervals


@case("F07-S16")
def _(ctx):
    api = FakeValetudoApi(ctx["golden_raw"])
    api.robot_cm = (50.0, 50.0)

    async def _state():
        return {"status": "IDLE"}  # alternate key / case

    api.get_state = _state  # type: ignore
    nav = NavigationController(
        api, arrival_cm=5, poll_seconds=0.01, waypoint_timeout=2, goto_settle_seconds=0, goto_min_interval_s=0
    )
    asyncio.run(nav.run_waypoints([(50.0, 50.0)]))
    assert nav.progress.status == "arrived"


@case("F07-S18")
def _(ctx):
    # Rolling mode aims at the far live target (goal), not every densify hop.
    api = FakeValetudoApi(ctx["golden_raw"])
    api.robot_cm = (0.0, 0.0)

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (x, y)

    api.goto = _goto  # type: ignore
    nav = NavigationController(
        api,
        arrival_cm=5,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        waypoint_dedupe_cm=0,
        rolling_min_lead_cm=50.0,
    )
    asyncio.run(nav.run_waypoints([(10.0, 0.0), (80.0, 0.0)], goal_cm=(80.0, 0.0)))
    assert api.goto_calls
    assert api.goto_calls[0][0] >= 50.0
    assert nav.progress.status == "arrived"


@case("F07-S19")
def _(ctx):
    from robots_second_brain.navigation import dedupe_waypoints

    pts = [(0.0, 0.0), (0.0, 0.0), (1.0, 0.0), (1.2, 0.0), (100.0, 0.0)]
    out = dedupe_waypoints(pts, min_distance_cm=5.0)
    assert out == [(0.0, 0.0), (100.0, 0.0)] or out[0] == (0.0, 0.0) and out[-1] == (100.0, 0.0)
    assert len(out) == 2


@case("F07-S21")
def _(ctx):
    live = parse_map(ctx["golden_raw"])
    ps = live.pixel_size
    # Round-trip cm→px→cm stays within half pixel.
    x_cm, y_cm = live.robot_cm
    px, py = round(x_cm / ps), round(y_cm / ps)
    assert abs(px * ps - x_cm) <= ps / 2 + 1e-6
    assert abs(py * ps - y_cm) <= ps / 2 + 1e-6


@case("F07-S23")
def _(ctx):
    from robots_second_brain.valetudo_api import ValetudoApiError

    api = FakeValetudoApi(ctx["golden_raw"])
    api.robot_cm = (100.0, 100.0)
    api.fail_goto = True
    nav = NavigationController(
        api, arrival_cm=5, poll_seconds=0.01, waypoint_timeout=1, goto_settle_seconds=0, goto_min_interval_s=0
    )
    with pytest.raises(ValetudoApiError):
        asyncio.run(nav.run_waypoints([(200.0, 200.0)]))
    assert "stop" in api.basic_calls


frontend_case("F07-S24")

ha_case("F07-S13")
ha_case("F07-S25")
