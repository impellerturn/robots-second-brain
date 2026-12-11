"""F46 — Golden backbone + live door probe (approach/push, sticky)."""

from __future__ import annotations

import asyncio
import math

import pytest

from rsb_core.brain.pathfinding import (
    NoPathError,
    first_live_block_on_golden_path,
    fuse_maps_for_golden_backbone,
    fuse_maps_for_routing,
    plan_golden_backbone,
    plan_goto_waypoints,
)
from rsb_core.compute import run_compute
from robots_second_brain.map_io import parse_map
from robots_second_brain.navigation import NavigationController
from robots_second_brain.transform import MapTransform
from robots_second_brain.valetudo_api import ValetudoApiError
from tests.fakes import FakeValetudoApi
from tests.katalog_registry import case


def _raw_map(
    *,
    floor: set[tuple[int, int]],
    wall: set[tuple[int, int]] | None = None,
    pixel_size: int = 5,
    robot_px: tuple[int, int] = (2, 4),
) -> dict:
    wall = wall or set()

    def _compress(pixels: set[tuple[int, int]]) -> list[int]:
        out: list[int] = []
        for x, y in sorted(pixels):
            out.extend([x, y, 1])
        return out

    return {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 128, "y": 128},
        "pixelSize": pixel_size,
        "layers": [
            {
                "type": "floor",
                "compressedPixels": _compress(floor),
                "dimensions": {"pixelCount": len(floor)},
                "metaData": {},
            },
            {
                "type": "wall",
                "compressedPixels": _compress(wall),
                "dimensions": {"pixelCount": len(wall)},
                "metaData": {},
            },
        ],
        "entities": [
            {
                "type": "robot_position",
                "points": [robot_px[0] * pixel_size, robot_px[1] * pixel_size],
                "metaData": {"angle": 0},
            }
        ],
    }


def _corridor(w: int = 40, h: int = 10) -> set[tuple[int, int]]:
    return {(x, y) for x in range(w) for y in range(h)}


def _door_wall(x: int = 20, h: int = 10) -> set[tuple[int, int]]:
    return {(x, y) for y in range(h)}


def _identity() -> MapTransform:
    return MapTransform(0, 0, 0, 0.95)


@case("F46-G01")
def _(ctx):
    floor = _corridor()
    door = _door_wall()
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor - door, wall=door, robot_px=(2, 5)))
    # Classic fuse seals the corridor.
    fused = fuse_maps_for_routing(golden, live, _identity())
    with pytest.raises((NoPathError, ValueError)):
        plan_goto_waypoints(
            fused, (10.0, 25.0), (180.0, 25.0), robot_radius_cm=0, spacing_cm=40
        )
    live_wps, golden_wps, strategy = plan_golden_backbone(
        live,
        (10.0, 25.0),
        (180.0, 25.0),
        golden_map=golden,
        transform=_identity(),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    assert strategy == "golden_probe"
    assert golden_wps
    out = run_compute(
        "route",
        {
            "live": live.raw,
            "golden": golden.raw,
            "transform": _identity().to_dict(),
            "start_cm": [10.0, 25.0],
            "goal_cm": [180.0, 25.0],
            "robot_radius_cm": 0,
            "spacing_cm": 40,
        },
    )
    assert out["ok"] is True
    assert out["strategy"] == "golden_probe"
    assert out["drive_live_cm"]


@case("F46-G02")
def _(ctx):
    floor = _corridor()
    door = _door_wall()
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor - door, wall=door, robot_px=(2, 5)))
    _, golden_wps, _ = plan_golden_backbone(
        live,
        (10.0, 25.0),
        (180.0, 25.0),
        golden_map=golden,
        transform=_identity(),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    probe = first_live_block_on_golden_path(
        golden_wps, live, _identity(), robot_radius_cm=0
    )
    assert probe is not None
    assert probe.approach_cm[0] < 20 * 5  # before door at x=20 px
    assert probe.beyond_cm[0] > probe.approach_cm[0]
    assert probe.block_cells_golden


@case("F46-G03")
def _(ctx):
    floor = _corridor(w=50, h=10)
    door = _door_wall(x=18)
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live_raw = _raw_map(floor=floor - door, wall=door, robot_px=(2, 5))
    api = FakeValetudoApi(live_raw)
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"
    phases: list[str] = []

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        # First GoTo = approach; later gotos: open door and follow target.
        if len(api.goto_calls) >= 2:
            api.map_data = _raw_map(floor=floor, wall=set(), robot_px=(25, 5))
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
        robot_radius_cm=0,
        spacing_cm=40,
        probe_push_max=2,
        probe_push_timeout_s=2.0,
        rolling_min_lead_cm=0,
    )
    nav._brain = run_compute
    nav.set_map_fusion_context(golden, _identity())
    route = nav.plan_route(
        parse_map(live_raw), (10.0, 25.0), (220.0, 25.0), goal_golden_cm=(220.0, 25.0)
    )
    assert route.strategy == "golden_probe"

    async def _on_progress(data):
        phases.append(str(data.get("status") or ""))

    asyncio.run(
        nav.run_waypoints(
            route.drive_live_cm,
            goal_cm=route.goal_live_cm,
            goal_golden_cm=route.goal_golden_cm,
            path_golden_cm=route.path_golden_cm,
            on_progress=_on_progress,
        )
    )
    assert any(p == "probe_approach" for p in phases)
    assert any(p == "probe_push" for p in phases)
    assert len(api.goto_calls) >= 2


@case("F46-G04")
def _(ctx):
    # After push clears the door, nav reaches the goal.
    floor = _corridor(w=50, h=10)
    door = _door_wall(x=18)
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live_raw = _raw_map(floor=floor - door, wall=door, robot_px=(2, 5))
    api = FakeValetudoApi(live_raw)
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        if len(api.goto_calls) >= 2:
            api.map_data = _raw_map(floor=floor, wall=set(), robot_px=(40, 5))
            api.robot_cm = (float(x), float(y))
        else:
            api.robot_cm = (float(x), float(y))
        api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=50,
        poll_seconds=0.01,
        waypoint_timeout=4,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=0,
        spacing_cm=40,
        rolling_min_lead_cm=0,
        probe_push_timeout_s=2.0,
    )
    nav._brain = run_compute
    nav.set_map_fusion_context(golden, _identity())
    route = nav.plan_route(
        parse_map(live_raw), (10.0, 25.0), (220.0, 25.0), goal_golden_cm=(220.0, 25.0)
    )

    async def _drive():
        await nav.run_waypoints(
            route.drive_live_cm,
            goal_cm=(220.0, 25.0),
            goal_golden_cm=(220.0, 25.0),
            path_golden_cm=route.path_golden_cm,
        )

    asyncio.run(_drive())
    assert nav.progress.status == "arrived"


@case("F46-G05")
def _(ctx):
    floor = _corridor(w=50, h=12)
    # Door plus a parallel open lane at high y for sticky detour.
    floor |= {(x, y) for x in range(50) for y in range(14, 18)}
    floor |= {(20, y) for y in range(10, 15)}  # connector past door column
    door = {(20, y) for y in range(12)}
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor - door, wall=door, robot_px=(2, 5)))
    sticky = [(20, y) for y in range(12)]
    _, path1, _ = plan_golden_backbone(
        live,
        (10.0, 25.0),
        (230.0, 25.0),
        golden_map=golden,
        transform=_identity(),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    _, path2, _ = plan_golden_backbone(
        live,
        (10.0, 25.0),
        (230.0, 25.0),
        golden_map=golden,
        transform=_identity(),
        robot_radius_cm=0,
        spacing_cm=40,
        sticky_cells_golden=sticky,
    )
    assert path1 and path2
    # Sticky path should avoid the sealed door column when an alternate exists.
    mid_y = [p[1] for p in path2]
    assert max(mid_y) > 40.0 or any(p[1] > 50 for p in path2)


@case("F46-G06")
def _(ctx):
    floor = _corridor()
    door = _door_wall()
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor - door, wall=door, robot_px=(2, 5)))
    _, golden_wps, _ = plan_golden_backbone(
        live,
        (10.0, 25.0),
        (180.0, 25.0),
        golden_map=golden,
        transform=_identity(),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    first = first_live_block_on_golden_path(
        golden_wps, live, _identity(), robot_radius_cm=0
    )
    assert first is not None
    again = first_live_block_on_golden_path(
        golden_wps,
        live,
        _identity(),
        robot_radius_cm=0,
        skip_probed_cells=first.block_cells_golden,
    )
    assert again is None


@case("F46-G07")
def _(ctx):
    from robots_second_brain.session_fsm import AssetSessionController

    api = FakeValetudoApi(_raw_map(floor=_corridor(), wall=set()))
    nav = NavigationController(api, robot_radius_cm=0)
    nav._sticky_blocks_golden = [(20, 5), (20, 6)]
    nav.clear_sticky_blocks()
    assert nav._sticky_blocks_golden == []
    # New run_waypoints clears sticky even if leftover.
    nav._sticky_blocks_golden = [(1, 1)]

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (x, y)
        api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"
    asyncio.run(
        nav.run_waypoints([(10.0, 25.0), (30.0, 25.0)], goal_cm=(30.0, 25.0))
    )
    assert nav._sticky_blocks_golden == []
    # New user GoTo after fail must leave failed and clear last_error.
    sess = AssetSessionController(asset_id="t")
    sess.apply("fail", reason="Durchgang blockiert nach Probe")
    assert sess.phase == "failed"
    assert sess.session_view()["allowed_actions"]["start_navigate"] is True
    assert sess.apply("start_navigate", intent="nav_only") == "navigating"
    assert sess.last_error is None
    assert sess.phase == "navigating"


@case("F46-G08")
def _(ctx):
    from pathlib import Path

    floor = _corridor(w=45, h=10)
    door = _door_wall(x=16)
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live_raw = _raw_map(floor=floor - door, wall=door, robot_px=(2, 5))
    api = FakeValetudoApi(live_raw)
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"
    messages: list[str] = []

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        # Stay before the door so push cannot "arrive" past it.
        api.robot_cm = (min(float(x), 70.0), 25.0)
        api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=30,
        poll_seconds=0.01,
        waypoint_timeout=2,
        max_duration_s=4,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=0,
        spacing_cm=40,
        rolling_min_lead_cm=0,
        probe_push_max=1,
        probe_push_timeout_s=0.05,
        reroute_fail_limit=1,
    )
    nav._brain = run_compute
    nav.set_map_fusion_context(golden, _identity())
    route = nav.plan_route(
        parse_map(live_raw), (10.0, 25.0), (200.0, 25.0), goal_golden_cm=(200.0, 25.0)
    )

    async def _on_progress(data):
        messages.append(str(data.get("message") or ""))
        messages.append(str(data.get("status") or ""))

    with pytest.raises(ValetudoApiError):
        asyncio.run(
            nav.run_waypoints(
                route.drive_live_cm,
                goal_cm=(200.0, 25.0),
                goal_golden_cm=(200.0, 25.0),
                path_golden_cm=route.path_golden_cm,
                on_progress=_on_progress,
            )
        )
    blob = " ".join(messages).lower()
    assert "probe" in blob or "sticky" in blob
    # Card must surface session failed, not look like user pause.
    card = (
        Path(__file__).resolve().parents[2]
        / "custom_components/robots_second_brain/www/robots-second-brain-card.js"
    ).read_text(encoding="utf-8")
    assert "sessionFailed" in card
    assert 'sessionPhase === "failed"' in card


@case("F46-G09")
def _(ctx):
    floor = _corridor(w=40, h=10)
    # Live wall outside golden floor (furniture against outer wall).
    # Do not also mark the cell as live floor — freespace would clear the wall.
    extra_wall = {(5, 15)}  # outside corridor y=0..9
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor, wall=extra_wall, robot_px=(2, 5)))
    backbone = fuse_maps_for_golden_backbone(golden, live, _identity())
    assert (5, 15) in set(backbone.wall.pixels)


@case("F46-G10")
def _(ctx):
    floor = _corridor(w=40, h=10)
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    out = run_compute(
        "route",
        {
            "live": live.raw,
            "golden": golden.raw,
            "transform": _identity().to_dict(),
            "start_cm": [10.0, 25.0],
            "goal_cm": [170.0, 25.0],
            "robot_radius_cm": 0,
            "spacing_cm": 40,
        },
    )
    assert out["ok"] and out["strategy"] == "golden_probe"
    assert out.get("probe") is None  # free path — no probe object


@case("F46-S01")
def _(ctx):
    floor = _corridor(w=30, h=8)
    door = _door_wall(x=12, h=8)
    # No alternate lane — sticky replan must fail cleanly.
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(1, 4)))
    live_raw = _raw_map(floor=floor - door, wall=door, robot_px=(1, 4))
    api = FakeValetudoApi(live_raw)
    api.robot_cm = (5.0, 20.0)
    api.state_value = "idle"

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (min(float(x), 50.0), 20.0)
        api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=25,
        poll_seconds=0.01,
        waypoint_timeout=2,
        max_duration_s=5,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=0,
        spacing_cm=30,
        rolling_min_lead_cm=0,
        probe_push_max=1,
        probe_push_timeout_s=0.05,
        reroute_fail_limit=1,
    )
    nav._brain = run_compute
    nav.set_map_fusion_context(golden, _identity())
    route = nav.plan_route(
        parse_map(live_raw), (5.0, 20.0), (130.0, 20.0), goal_golden_cm=(130.0, 20.0)
    )
    with pytest.raises(ValetudoApiError) as ei:
        asyncio.run(
            nav.run_waypoints(
                route.drive_live_cm,
                goal_cm=(130.0, 20.0),
                path_golden_cm=route.path_golden_cm,
            )
        )
    msg = str(ei.value).lower()
    assert (
        "blockiert" in msg
        or "probe" in msg
        or "no path" in msg
        or "freespace" in msg
        or "budget" in msg
        or "timeout" in msg
    )
    # No unbounded GoTo spam.
    assert len(api.goto_calls) <= 10


@case("F46-S02")
def _(ctx):
    nav = NavigationController(FakeValetudoApi(_raw_map(floor=_corridor())), robot_radius_cm=0)
    nav._sticky_blocks_golden = [(9, 9)]
    # Mid-run helper must not clear sticky.
    nav.update_planning_transform(_identity())
    assert nav._sticky_blocks_golden == [(9, 9)]


@case("F46-S03")
def _(ctx):
    floor = _corridor(w=40, h=10)
    door = _door_wall(x=15)
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live_raw = _raw_map(floor=floor - door, wall=door, robot_px=(2, 5))
    api = FakeValetudoApi(live_raw)
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        # Stay before door; never clear.
        api.robot_cm = (min(x, 70.0), 25.0)
        api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=25,
        poll_seconds=0.01,
        waypoint_timeout=2,
        max_duration_s=3,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=0,
        spacing_cm=40,
        rolling_min_lead_cm=0,
        probe_push_max=2,
        probe_push_timeout_s=0.08,
    )
    nav._brain = run_compute
    nav.set_map_fusion_context(golden, _identity())
    route = nav.plan_route(
        parse_map(live_raw), (10.0, 25.0), (180.0, 25.0), goal_golden_cm=(180.0, 25.0)
    )
    with pytest.raises(ValetudoApiError):
        asyncio.run(
            nav.run_waypoints(
                route.drive_live_cm,
                goal_cm=(180.0, 25.0),
                path_golden_cm=route.path_golden_cm,
            )
        )
    # Push targets should not flood: approach + limited pushes + maybe sticky.
    assert len(api.goto_calls) <= 12


@case("F46-S04")
def _(ctx):
    floor = _corridor()
    door = _door_wall()
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live_raw = _raw_map(floor=floor - door, wall=door, robot_px=(2, 5))
    api = FakeValetudoApi(live_raw)
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (x, y)

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=30,
        poll_seconds=0.05,
        waypoint_timeout=5,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=0,
        spacing_cm=40,
        rolling_min_lead_cm=0,
    )
    nav._brain = run_compute
    nav.set_map_fusion_context(golden, _identity())
    route = nav.plan_route(
        parse_map(live_raw), (10.0, 25.0), (180.0, 25.0), goal_golden_cm=(180.0, 25.0)
    )

    async def _run():
        task = asyncio.create_task(
            nav.run_waypoints(
                route.drive_live_cm,
                goal_cm=(180.0, 25.0),
                path_golden_cm=route.path_golden_cm,
            )
        )
        await asyncio.sleep(0.05)
        await nav.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(_run())
    assert nav.progress.status == "cancelled"


@case("F46-S05")
def _(ctx):
    # Cancel during push: force approach arrival then cancel.
    floor = _corridor(w=45, h=10)
    door = _door_wall(x=16)
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live_raw = _raw_map(floor=floor - door, wall=door, robot_px=(2, 5))
    api = FakeValetudoApi(live_raw)
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"
    saw_push = False

    async def _goto(x, y):
        nonlocal saw_push
        api.goto_calls.append((x, y))
        api.robot_cm = (x, y)
        api.state_value = "idle"
        if len(api.goto_calls) >= 2:
            saw_push = True

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=35,
        poll_seconds=0.02,
        waypoint_timeout=5,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=0,
        spacing_cm=40,
        rolling_min_lead_cm=0,
        probe_push_timeout_s=30.0,
    )
    nav._brain = run_compute
    nav.set_map_fusion_context(golden, _identity())
    route = nav.plan_route(
        parse_map(live_raw), (10.0, 25.0), (200.0, 25.0), goal_golden_cm=(200.0, 25.0)
    )

    async def _run():
        task = asyncio.create_task(
            nav.run_waypoints(
                route.drive_live_cm,
                goal_cm=(200.0, 25.0),
                path_golden_cm=route.path_golden_cm,
            )
        )
        for _ in range(40):
            await asyncio.sleep(0.02)
            if saw_push or nav.progress.status == "probe_push":
                break
        await nav.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(_run())
    assert nav.progress.status == "cancelled"


@case("F46-S06")
def _(ctx):
    floor = _corridor()
    door = _door_wall()
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live_raw = _raw_map(floor=floor - door, wall=door, robot_px=(2, 5))
    api = FakeValetudoApi(live_raw)
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (min(x, 60.0), 25.0)

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=30,
        poll_seconds=0.01,
        waypoint_timeout=10,
        max_duration_s=0.15,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=0,
        spacing_cm=40,
        rolling_min_lead_cm=0,
        probe_push_timeout_s=30.0,
    )
    nav._brain = run_compute
    nav.set_map_fusion_context(golden, _identity())
    route = nav.plan_route(
        parse_map(live_raw), (10.0, 25.0), (180.0, 25.0), goal_golden_cm=(180.0, 25.0)
    )
    with pytest.raises(ValetudoApiError) as ei:
        asyncio.run(
            nav.run_waypoints(
                route.drive_live_cm,
                goal_cm=(180.0, 25.0),
                path_golden_cm=route.path_golden_cm,
            )
        )
    assert "budget" in str(ei.value).lower() or "time" in str(ei.value).lower()


@case("F46-S07")
def _(ctx):
    # Sticky lives only on the controller — never written into route storage keys.
    out = run_compute(
        "route",
        {
            "live": _raw_map(floor=_corridor()),
            "golden": _raw_map(floor=_corridor()),
            "transform": _identity().to_dict(),
            "start_cm": [10.0, 25.0],
            "goal_cm": [100.0, 25.0],
            "robot_radius_cm": 0,
            "sticky_cells_golden": [[20, 5]],
        },
    )
    assert out["ok"]
    assert "sticky_cells_golden" in out
    # Response echoes sticky for the request; nothing implies addon asset write.
    assert out["sticky_cells_golden"] == [[20, 5]]


@case("F46-S08")
def _(ctx):
    floor = _corridor()
    door = _door_wall()
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor - door, wall=door, robot_px=(2, 5)))
    _, golden_wps, _ = plan_golden_backbone(
        live,
        (10.0, 25.0),
        (180.0, 25.0),
        golden_map=golden,
        transform=_identity(),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    probe = first_live_block_on_golden_path(
        golden_wps, live, _identity(), robot_radius_cm=0
    )
    assert probe is not None
    door_x_cm = 20 * 5
    assert probe.beyond_cm[0] > door_x_cm


@case("F46-S09")
def _(ctx):
    floor = _corridor()
    door = _door_wall()
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor - door, wall=door, robot_px=(2, 5)))
    _, golden_wps, _ = plan_golden_backbone(
        live,
        (10.0, 25.0),
        (180.0, 25.0),
        golden_map=golden,
        transform=_identity(),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    probe = first_live_block_on_golden_path(
        golden_wps, live, _identity(), robot_radius_cm=0
    )
    assert probe is not None
    door_x_cm = 20 * 5
    assert probe.approach_cm[0] < door_x_cm


@case("F46-S10")
def _(ctx):
    floor = _corridor(w=25, h=6)
    door = _door_wall(x=10, h=6)
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(1, 3)))
    live = parse_map(_raw_map(floor=floor - door, wall=door, robot_px=(1, 3)))
    sticky = [(10, y) for y in range(6)]
    with pytest.raises(NoPathError):
        plan_golden_backbone(
            live,
            (5.0, 15.0),
            (110.0, 15.0),
            golden_map=golden,
            transform=_identity(),
            robot_radius_cm=0,
            spacing_cm=30,
            sticky_cells_golden=sticky,
        )


@case("F46-S11")
def _(ctx):
    floor = _corridor()
    door = _door_wall()
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor - door, wall=door, robot_px=(2, 5)))
    _, golden_wps, _ = plan_golden_backbone(
        live,
        (10.0, 25.0),
        (180.0, 25.0),
        golden_map=golden,
        transform=_identity(),
        robot_radius_cm=15.0,
        spacing_cm=40,
    )
    probe = first_live_block_on_golden_path(
        golden_wps, live, _identity(), robot_radius_cm=15.0
    )
    assert probe is not None


@case("F46-S12")
def _(ctx):
    floor = _corridor(w=40, h=10)
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    # Forbidden band across the corridor mid — backbone must not cross.
    forbidden = [[[90.0, 0.0], [110.0, 0.0], [110.0, 50.0], [90.0, 50.0]]]
    with pytest.raises((NoPathError, ValueError)):
        plan_golden_backbone(
            live,
            (10.0, 25.0),
            (180.0, 25.0),
            golden_map=golden,
            transform=_identity(),
            robot_radius_cm=0,
            spacing_cm=40,
            forbidden_golden_cm=forbidden,
        )


@case("F46-S13")
def _(ctx):
    live = parse_map(_raw_map(floor=_corridor(w=20), wall=set(), robot_px=(2, 5)))
    out = run_compute(
        "route",
        {
            "live": live.raw,
            "start_cm": [10.0, 25.0],
            "goal_cm": [80.0, 25.0],
            "robot_radius_cm": 0,
            "spacing_cm": 40,
        },
    )
    assert out["ok"]
    assert out["strategy"] == "direct_live"
    assert out.get("probe") is None


@case("F46-S14")
def _(ctx):
    floor = _corridor()
    door = _door_wall()
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live_raw = _raw_map(floor=floor - door, wall=door, robot_px=(2, 5))
    api = FakeValetudoApi(live_raw)
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"
    ticks = 0

    async def _goto(x, y):
        nonlocal ticks
        api.goto_calls.append((x, y))
        ticks += 1
        if ticks >= 2:
            api.state_value = "stuck"
        else:
            api.robot_cm = (x, y)
            api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=30,
        poll_seconds=0.01,
        waypoint_timeout=3,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=0,
        spacing_cm=40,
        rolling_min_lead_cm=0,
        probe_push_timeout_s=5.0,
    )
    nav._brain = run_compute
    nav.set_map_fusion_context(golden, _identity())
    route = nav.plan_route(
        parse_map(live_raw), (10.0, 25.0), (180.0, 25.0), goal_golden_cm=(180.0, 25.0)
    )
    with pytest.raises(ValetudoApiError) as ei:
        asyncio.run(
            nav.run_waypoints(
                route.drive_live_cm,
                goal_cm=(180.0, 25.0),
                path_golden_cm=route.path_golden_cm,
            )
        )
    assert "stuck" in str(ei.value).lower()

    # Onboard "can't reach": after settle time, idle/paused without door clear
    # spends the probe budget (not an immediate fail on the first paused poll).
    api2 = FakeValetudoApi(live_raw)
    api2.robot_cm = (10.0, 25.0)
    api2.state_value = "idle"

    async def _goto2(x, y):
        api2.goto_calls.append((x, y))
        api2.robot_cm = (min(float(x), 70.0), 25.0)
        if len(api2.goto_calls) >= 2:
            api2.state_value = "paused"
        else:
            api2.state_value = "idle"

    api2.goto = _goto2  # type: ignore[method-assign]
    nav2 = NavigationController(
        api2,
        arrival_cm=30,
        poll_seconds=0.01,
        waypoint_timeout=4,
        max_duration_s=6,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=0,
        spacing_cm=40,
        rolling_min_lead_cm=0,
        probe_push_max=2,
        probe_push_timeout_s=30.0,
        probe_onboard_settle_s=0.05,
    )
    nav2._brain = run_compute
    nav2.set_map_fusion_context(golden, _identity())
    route2 = nav2.plan_route(
        parse_map(live_raw), (10.0, 25.0), (180.0, 25.0), goal_golden_cm=(180.0, 25.0)
    )
    with pytest.raises(ValetudoApiError) as ei2:
        asyncio.run(
            nav2.run_waypoints(
                route2.drive_live_cm,
                goal_cm=(180.0, 25.0),
                path_golden_cm=route2.path_golden_cm,
            )
        )
    msg2 = str(ei2.value).lower()
    assert (
        "blockiert" in msg2
        or "probe" in msg2
        or "no path" in msg2
        or "freespace" in msg2
    )
    assert nav2.progress.status == "failed"
    # Immediate paused after push must NOT skip probing (settle > 0 required).
    assert len(api2.goto_calls) >= 2


@case("F46-S15")
def _(ctx):
    out = run_compute(
        "route",
        {
            "live": _raw_map(floor=_corridor()),
            "golden": _raw_map(floor=_corridor()),
            "transform": _identity().to_dict(),
            "start_cm": [10.0, 25.0],
            "goal_cm": [100.0, 25.0],
            "robot_radius_cm": 0,
            "sticky_cells_golden": [[20, 5], [20, 5], [21, 5]],
        },
    )
    assert out["ok"]
    cells = [tuple(c) for c in out["sticky_cells_golden"]]
    assert cells == [(20, 5), (21, 5)]


@case("F46-S16")
def _(ctx):
    floor = _corridor()
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    _, golden_wps, _ = plan_golden_backbone(
        live,
        (10.0, 25.0),
        (180.0, 25.0),
        golden_map=golden,
        transform=_identity(),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    assert (
        first_live_block_on_golden_path(
            golden_wps, live, _identity(), robot_radius_cm=0
        )
        is None
    )


@case("F46-S17")
def _(ctx):
    floor = _corridor()
    golden = parse_map(_raw_map(floor=floor, wall=set()))
    live = parse_map(_raw_map(floor=floor, wall=set()))
    with pytest.raises(ValueError):
        plan_golden_backbone(
            live,
            (10.0, 25.0),
            (80.0, 25.0),
            golden_map=golden,
            transform=_identity(),
            robot_radius_cm=-1,
        )
    with pytest.raises(ValueError):
        first_live_block_on_golden_path(
            [(10.0, 25.0), (80.0, 25.0)], live, _identity(), robot_radius_cm=-1
        )


@case("F46-S18")
def _(ctx):
    live = parse_map(_raw_map(floor=_corridor(), wall=set()))
    assert (
        first_live_block_on_golden_path([], live, _identity(), robot_radius_cm=0)
        is None
    )


@case("F46-S19")
def _(ctx):
    floor = _corridor()
    door = _door_wall(x=10)
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor - door, wall=door, robot_px=(2, 5)))
    _, golden_wps, _ = plan_golden_backbone(
        live,
        (10.0, 25.0),
        (180.0, 25.0),
        golden_map=golden,
        transform=_identity(),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    # Robot already past the door column — no probe behind.
    probe = first_live_block_on_golden_path(
        golden_wps,
        live,
        _identity(),
        robot_radius_cm=0,
        robot_golden_cm=(120.0, 25.0),
    )
    assert probe is None


@case("F46-S20")
def _(ctx):
    api = FakeValetudoApi(_raw_map(floor=_corridor(), wall=set()))
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"
    nav = NavigationController(
        api,
        arrival_cm=40,
        poll_seconds=0.05,
        waypoint_timeout=5,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=0,
        rolling_min_lead_cm=0,
    )

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        await asyncio.sleep(0.2)
        api.robot_cm = (x, y)

    api.goto = _goto  # type: ignore[method-assign]

    async def _run():
        t1 = asyncio.create_task(
            nav.run_waypoints([(10.0, 25.0), (80.0, 25.0)], goal_cm=(80.0, 25.0))
        )
        await asyncio.sleep(0.02)
        with pytest.raises(ValetudoApiError) as ei:
            await nav.run_waypoints([(20.0, 25.0)], goal_cm=(20.0, 25.0))
        assert "already running" in str(ei.value).lower()
        await nav.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t1

    asyncio.run(_run())


@case("F46-S21")
def _(ctx):
    nav = NavigationController(FakeValetudoApi(_raw_map(floor=_corridor())), robot_radius_cm=0)
    nav._sticky_blocks_golden = [(3, 3)]
    # Dock/GoTo new run clears sticky via run_waypoints(clear_sticky=True).
    api = nav._api
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (x, y)
        api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    asyncio.run(nav.run_waypoints([(10.0, 25.0)], goal_cm=(10.0, 25.0)))
    assert nav._sticky_blocks_golden == []


@case("F46-S22")
def _(ctx):
    live = parse_map(_raw_map(floor=_corridor(), wall=set()))
    golden = parse_map(_raw_map(floor=_corridor(), wall=set()))
    out = run_compute(
        "route",
        {
            "live": live.raw,
            "golden": golden.raw,
            "transform": _identity().to_dict(),
            "start_cm": [10.0, 25.0],
            "goal_cm": [100.0, 25.0],
            "robot_radius_cm": 0,
        },
    )
    assert out["strategy"] == "golden_probe"


@case("F46-S23")
def _(ctx):
    # Sticky replan increments reroute_count rather than endless push.
    floor = _corridor(w=50, h=12)
    floor |= {(x, y) for x in range(50) for y in range(14, 18)}
    floor |= {(20, y) for y in range(10, 15)}
    door = {(20, y) for y in range(12)}
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live_raw = _raw_map(floor=floor - door, wall=door, robot_px=(2, 5))
    api = FakeValetudoApi(live_raw)
    api.robot_cm = (10.0, 25.0)
    api.state_value = "idle"

    async def _goto(x, y):
        api.goto_calls.append((x, y))
        api.robot_cm = (min(float(x), 70.0), 25.0)
        # After sticky replan message, follow targets / open map.
        if nav.progress.reroute_count >= 1:
            api.map_data = _raw_map(floor=floor, wall=set(), robot_px=(45, 16))
            api.robot_cm = (float(x), float(y))
        api.state_value = "idle"

    api.goto = _goto  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=40,
        poll_seconds=0.01,
        waypoint_timeout=4,
        max_duration_s=8,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        robot_radius_cm=0,
        spacing_cm=40,
        rolling_min_lead_cm=0,
        probe_push_max=1,
        probe_push_timeout_s=0.05,
    )
    nav._brain = run_compute
    nav.set_map_fusion_context(golden, _identity())
    route = nav.plan_route(
        parse_map(live_raw), (10.0, 25.0), (220.0, 25.0), goal_golden_cm=(220.0, 25.0)
    )
    asyncio.run(
        nav.run_waypoints(
            route.drive_live_cm,
            goal_cm=(220.0, 25.0),
            path_golden_cm=route.path_golden_cm,
        )
    )
    assert nav.progress.status == "arrived"
    assert nav.progress.reroute_count >= 1


@case("F46-S24")
def _(ctx):
    floor = _corridor()
    door = _door_wall()
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor - door, wall=door, robot_px=(2, 5)))
    _, golden_wps, _ = plan_golden_backbone(
        live,
        (10.0, 25.0),
        (180.0, 25.0),
        golden_map=golden,
        transform=_identity(),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    probe = first_live_block_on_golden_path(
        golden_wps, live, _identity(), robot_radius_cm=0
    )
    assert probe is not None
    assert math.hypot(
        probe.approach_cm[0] - probe.beyond_cm[0],
        probe.approach_cm[1] - probe.beyond_cm[1],
    ) > 5.0


@case("F46-S25")
def _(ctx):
    from pathlib import Path

    katalog = (
        Path(__file__).resolve().parents[2]
        / "custom_components/robots_second_brain/tests/TESTKATALOG.md"
    ).read_text(encoding="utf-8")
    assert "## F46 —" in katalog
    for i in range(1, 11):
        assert f"F46-G{i:02d}" in katalog
    for i in range(1, 26):
        assert f"F46-S{i:02d}" in katalog
    assert "f46_golden_probe.py" in katalog
