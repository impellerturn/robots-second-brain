"""F31 — Live+Golden map fusion for routing and golden update."""

from __future__ import annotations

import copy

import pytest

from rsb_core.brain.golden_update import fused_map_to_raw, plan_golden_rollover
from robots_second_brain.map_io import parse_map
from rsb_core.brain.pathfinding import (
    NoPathError,
    fuse_maps_for_golden_update,
    fuse_maps_for_routing,
    fuse_occupancy_sets,
    map_without_forbidden_polygons,
    plan_goto_waypoints,
    plan_point_goto_sections,
    robot_radius_px,
)
from robots_second_brain.transform import MapTransform
from robots_second_brain.zones import Room
from tests.katalog_registry import case


def _raw_map(
    *,
    floor: set[tuple[int, int]],
    wall: set[tuple[int, int]] | None = None,
    pixel_size: int = 5,
    robot_px: tuple[int, int] = (2, 2),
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


def _corridor(w: int = 40, h: int = 8) -> set[tuple[int, int]]:
    return {(x, y) for x in range(w) for y in range(h)}


@case("F31-G01")
def _(ctx):
    floor = _corridor()
    golden = parse_map(_raw_map(floor=floor, wall={(20, 0)}))
    live = parse_map(_raw_map(floor=floor, wall=set()))
    fused = fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    assert fused.floor and fused.wall is not None


@case("F31-G02")
def _(ctx):
    floor = _corridor()
    golden = parse_map(_raw_map(floor=floor, wall=set()))
    live = parse_map(_raw_map(floor=floor - {(15, 3)}, wall={(15, 3)}))
    fused = fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    assert (15, 3) in set(fused.wall.pixels)
    assert (15, 3) not in set(fused.floor.pixels)


@case("F31-G03")
def _(ctx):
    floor = _corridor()
    golden = parse_map(_raw_map(floor=floor - {(10, 2)}, wall={(10, 2)}))
    live = parse_map(_raw_map(floor=floor, wall=set()))
    fused = fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    assert (10, 2) in set(fused.floor.pixels)
    assert (10, 2) not in set(fused.wall.pixels)


@case("F31-G04")
def _(ctx):
    golden = parse_map(_raw_map(floor=_corridor(w=20), wall=set()))
    live = parse_map(_raw_map(floor=_corridor(w=40), wall=set()))
    fused = fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    assert (35, 2) in set(fused.floor.pixels)


@case("F31-G05")
def _(ctx):
    # Mid corridor blocked only on live → fused path must go around or fail cleanly.
    floor = {(x, y) for x in range(30) for y in range(12)}
    golden = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 6)))
    live_floor = set(floor)
    for y in range(12):
        live_floor.discard((12, y))
    live = parse_map(
        _raw_map(floor=live_floor, wall={(12, y) for y in range(12)}, robot_px=(2, 6))
    )
    fused = fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    with pytest.raises((NoPathError, ValueError)):
        plan_goto_waypoints(
            fused, (10.0, 30.0), (140.0, 30.0), robot_radius_cm=0, spacing_cm=40
        )


@case("F31-G06")
def _(ctx):
    from pathlib import Path

    from rsb_core.brain.pathfinding import goal_approach_live
    from robots_second_brain.shapes import point_in_polygon, transform_polygon

    floor = _corridor(w=30, h=10)
    # Golden wall plugs the corridor; live has opened it as floor.
    plug = {(12, y) for y in range(10)}
    golden = parse_map(_raw_map(floor=floor - plug, wall=plug, robot_px=(2, 5)))
    live = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    fused = fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    wps = plan_goto_waypoints(
        fused, (10.0, 25.0), (140.0, 25.0), robot_radius_cm=0, spacing_cm=40
    )
    assert wps

    # Fixture: Live does not cover room_b; fused Golden does.
    from tests.fixture_paths import fixture_dir

    snap = fixture_dir("room_b_absent", required=False)
    if snap is None or not (snap / "golden_map.json").is_file():
        return
    import json

    golden_raw = json.loads((snap / "golden_map.json").read_text())
    live_raw = json.loads((snap / "live_map.json").read_text())
    rooms = json.loads((snap / "rooms.json").read_text())
    tdict = json.loads((snap / "transform.json").read_text())
    transform = MapTransform(
        float(tdict["dx_cm"]),
        float(tdict["dy_cm"]),
        float(tdict["theta_rad"]),
        float(tdict["confidence"]),
    )
    golden_m = parse_map(golden_raw)
    live_m = parse_map(live_raw)
    room = next(
        r
        for r in rooms
        if r.get("name") == "room_b"
        or str(r.get("label") or "").lower() == "room_b"
    )
    poly_g = room["polygon_cm"]
    poly_live = transform_polygon(poly_g, transform)
    forbidden_g = [
        r["polygon_cm"]
        for r in rooms
        if r.get("forbidden") and r.get("polygon_cm")
    ]
    # Approach goal: fused floor near robot/door — not a deep geometric centre.
    goal_live = goal_approach_live(
        live_m,
        golden_map=golden_m,
        transform=transform,
        room_polygon_golden=poly_g,
        forbidden_golden_cm=forbidden_g,
        robot_live_cm=live_m.robot_cm,
    )
    assert point_in_polygon(
        goal_live[0], goal_live[1], [(p[0], p[1]) for p in poly_live]
    )
    for fpoly in forbidden_g:
        f_live = transform_polygon(fpoly, transform)
        assert not point_in_polygon(
            goal_live[0], goal_live[1], [(p[0], p[1]) for p in f_live]
        ), "approach goal must not sit in a forbidden zone"
    goal_g = transform.invert_cm(goal_live[0], goal_live[1])
    assert point_in_polygon(goal_g[0], goal_g[1], [(p[0], p[1]) for p in poly_g])
    # Closer to robot than room centroid (doorway preference).
    cx = sum(p[0] for p in poly_live) / len(poly_live)
    cy = sum(p[1] for p in poly_live) / len(poly_live)
    robot = live_m.robot_cm
    d_goal = (goal_live[0] - robot[0]) ** 2 + (goal_live[1] - robot[1]) ** 2
    d_cent = (cx - robot[0]) ** 2 + (cy - robot[1]) ** 2
    assert d_goal <= d_cent * 1.05, "approach should prefer entrance near robot"
    live_wps, golden_wps, strategy = plan_point_goto_sections(
        live_m,
        live_m.robot_cm,
        goal_live,
        golden_map=golden_m,
        transform=transform,
        goal_golden_cm=goal_g,
        spacing_cm=80,
        forbidden_golden_cm=forbidden_g,
        robot_radius_cm=0,
    )
    assert strategy == "fused_sections"
    assert golden_wps, "fused golden path must reach toward bedroom"
    assert live_wps, "live frontier prefix must be non-empty"
    # No golden waypoint inside forbidden polys.
    for gp in golden_wps:
        for fpoly in forbidden_g:
            assert not point_in_polygon(
                gp[0], gp[1], [(p[0], p[1]) for p in fpoly]
            ), f"fused waypoint {gp} inside forbidden"


@case("F31-G07")
def _(ctx):
    from robots_second_brain.navigation import NavigationController
    from tests.fakes import FakeValetudoApi

    floor = _corridor(w=40, h=10)
    live = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    wps, gpath, strategy = plan_point_goto_sections(
        live,
        live.robot_cm,
        (150.0, 25.0),
        golden_map=live,
        transform=MapTransform(0, 0, 0, 0.95),
        goal_golden_cm=(150.0, 25.0),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    assert strategy == "fused_sections"
    assert wps and gpath
    # Encapsulated nav entry uses F46 golden_probe by default (soft door walls).
    nav = NavigationController(FakeValetudoApi(), robot_radius_cm=0, spacing_cm=40)
    nav.set_map_fusion_context(live, MapTransform(0, 0, 0, 0.95))
    route = nav.plan_route(
        live, live.robot_cm, (150.0, 25.0), goal_golden_cm=(150.0, 25.0)
    )
    assert route.strategy == "golden_probe"
    assert route.drive_live_cm
    assert len(route.drive_live_cm) >= len(wps)


@case("F31-G08")
def _(ctx):
    live = parse_map(_raw_map(floor=_corridor(w=20, h=8), wall=set(), robot_px=(2, 4)))
    golden = parse_map(_raw_map(floor=_corridor(w=50, h=8), wall=set(), robot_px=(2, 4)))
    wps, gpath, strategy = plan_point_goto_sections(
        live,
        live.robot_cm,
        (200.0, 20.0),
        golden_map=golden,
        transform=MapTransform(0, 0, 0, 0.95),
        goal_golden_cm=(200.0, 20.0),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    assert strategy == "fused_sections"
    assert len(gpath) >= len(wps)
    from rsb_core.brain.pathfinding import point_near_floor

    for pt in wps:
        assert point_near_floor(live, pt)


@case("F31-G09")
def _(ctx):
    # Real golden fixture self-rollover → fusion commit meta (F01/F31).
    raw = copy.deepcopy(ctx["golden_raw"])
    t, rooms, nav, cleaned = plan_golden_rollover(
        old_golden_raw=raw,
        new_golden_raw=copy.deepcopy(raw),
        rooms=[Room("r", "r", [[1800, 2100], [2100, 2100], [2100, 2400], [1800, 2400]])],
        nav_path_golden_cm=[[1800.0, 2100.0]],
        keep_rooms=True,
        min_confidence=0.5,
        prune_clutter=False,
    )
    assert t.confidence >= 0.5
    assert rooms and nav
    cleaned_map = parse_map(cleaned)
    assert cleaned_map.floor and cleaned_map.wall
    meta = None
    for layer in cleaned.get("layers") or []:
        if layer.get("type") == "floor":
            meta = (layer.get("metaData") or {}).get("fused_for_golden_update")
    assert meta is True


@case("F31-G10")
def _(ctx):
    live = parse_map(_raw_map(floor=_corridor(), wall=set(), robot_px=(2, 2)))
    wps, gpath, strategy = plan_point_goto_sections(
        live,
        live.robot_cm,
        (80.0, 10.0),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    assert strategy == "direct_live"
    assert wps and gpath == []


@case("F31-S01")
def _(ctx):
    empty = parse_map(
        {
            "__class": "ValetudoMap",
            "metaData": {},
            "size": {"x": 10, "y": 10},
            "pixelSize": 5,
            "layers": [],
            "entities": [],
        }
    )
    live = parse_map(_raw_map(floor=_corridor(), wall=set()))
    with pytest.raises(ValueError, match="floor"):
        fuse_maps_for_routing(empty, live, MapTransform(0, 0, 0, 1.0))


@case("F31-S02")
def _(ctx):
    golden = parse_map(_raw_map(floor=_corridor(), wall=set()))
    empty = parse_map(
        {
            "__class": "ValetudoMap",
            "metaData": {},
            "size": {"x": 10, "y": 10},
            "pixelSize": 5,
            "layers": [],
            "entities": [],
        }
    )
    with pytest.raises(ValueError, match="floor"):
        fuse_maps_for_routing(golden, empty, MapTransform(0, 0, 0, 1.0))


@case("F31-S03")
def _(ctx):
    live = parse_map(_raw_map(floor=_corridor(), wall=set(), robot_px=(2, 2)))
    wps, _, strategy = plan_point_goto_sections(
        live, live.robot_cm, (50.0, 10.0), robot_radius_cm=0, spacing_cm=40
    )
    assert strategy == "direct_live"
    assert wps


@case("F31-S04")
def _(ctx):
    # Live has no walls and no floor on the golden wall cell → wall stays.
    floor = _corridor()
    golden = parse_map(_raw_map(floor=floor - {(8, 1)}, wall={(8, 1)}))
    live = parse_map(_raw_map(floor=floor - {(8, 1)}, wall=set()))
    fused = fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    assert (8, 1) in set(fused.wall.pixels)


@case("F31-S05")
def _(ctx):
    # Live with walls only on a tiny floor island — no clearing of distant golden wall.
    golden = parse_map(_raw_map(floor=_corridor(), wall={(25, 2)}))
    live = parse_map(_raw_map(floor={(0, 0), (1, 0)}, wall=set(), robot_px=(0, 0)))
    fused = fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    assert (25, 2) in set(fused.wall.pixels)


@case("F31-S06")
def _(ctx):
    floor, wall = fuse_occupancy_sets(
        base_floor={(0, 0)},
        base_wall=set(),
        overlay_floor={(1, 1)},
        overlay_wall={(1, 1)},
    )
    assert (1, 1) in floor
    assert (1, 1) not in wall


@case("F31-S07")
def _(ctx):
    bad = _raw_map(floor=_corridor(), wall=set())
    bad["pixelSize"] = 0
    with pytest.raises(ValueError):
        parse_map(bad)


@case("F31-S08")
def _(ctx):
    floor = _corridor()
    live = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 2)))
    with pytest.raises((ValueError, NoPathError)):
        plan_point_goto_sections(
            live,
            (-1000.0, -1000.0),
            (50.0, 10.0),
            golden_map=live,
            transform=MapTransform(0, 0, 0, 1.0),
            robot_radius_cm=0,
        )


@case("F31-S09")
def _(ctx):
    floor = _corridor()
    live = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 2)))
    with pytest.raises((ValueError, NoPathError)):
        plan_point_goto_sections(
            live,
            live.robot_cm,
            (1.0e7, 1.0e7),
            golden_map=live,
            transform=MapTransform(0, 0, 0, 1.0),
            goal_golden_cm=(1.0e7, 1.0e7),
            robot_radius_cm=0,
        )


@case("F31-S10")
def _(ctx):
    floor = {(x, y) for x in range(20) for y in range(6)}
    wall = {(10, y) for y in range(6)}
    golden = parse_map(_raw_map(floor=floor - wall, wall=wall, robot_px=(2, 3)))
    live = parse_map(_raw_map(floor=floor - wall, wall=wall, robot_px=(2, 3)))
    fused = fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    with pytest.raises((NoPathError, ValueError)):
        plan_goto_waypoints(
            fused, (10.0, 15.0), (90.0, 15.0), robot_radius_cm=0, spacing_cm=30
        )


@case("F31-S11")
def _(ctx):
    live = parse_map(
        _raw_map(floor={(x, y) for x in range(8) for y in range(8)}, wall=set(), robot_px=(2, 2))
    )
    golden = parse_map(
        _raw_map(floor={(x, y) for x in range(60) for y in range(8)}, wall=set(), robot_px=(2, 2))
    )
    # Disconnected: live island far from golden start projection still may error.
    live2 = parse_map(
        _raw_map(
            floor={(x, y) for x in range(80, 90) for y in range(80, 90)},
            wall=set(),
            robot_px=(82, 82),
        )
    )
    with pytest.raises((NoPathError, ValueError)):
        plan_point_goto_sections(
            live2,
            live2.robot_cm,
            (50.0, 20.0),
            golden_map=golden,
            transform=MapTransform(0, 0, 0, 1.0),
            goal_golden_cm=(50.0, 20.0),
            robot_radius_cm=0,
        )


@case("F31-S12")
def _(ctx):
    floor = _corridor(w=20, h=10)
    live = parse_map(_raw_map(floor=floor, wall=set(), robot_px=(2, 5)))
    forbidden = [[[40.0, 0.0], [60.0, 0.0], [60.0, 50.0], [40.0, 50.0]]]
    punched = map_without_forbidden_polygons(live, forbidden)
    assert len(punched.floor.pixels) < len(live.floor.pixels)


@case("F31-S13")
def _(ctx):
    # Documented: NavigationController without fusion context uses live plan_route.
    from pathlib import Path

    from robots_second_brain.map_io import parse_map as _pm
    from robots_second_brain.navigation import NavigationController, PlannedRoute
    from tests.fakes import FakeValetudoApi

    raw = _raw_map(floor=_corridor(), wall=set(), robot_px=(2, 2))
    nav = NavigationController(FakeValetudoApi(raw))
    assert nav.planning_golden is None
    path = nav.plan_path(raw, (10.0, 10.0), (40.0, 10.0), spacing_cm=30)
    assert path
    route = nav.plan_route(_pm(raw), (10.0, 10.0), (40.0, 10.0), spacing_cm=30)
    assert isinstance(route, PlannedRoute)
    assert route.strategy == "direct_live"
    # Production callers must go through NavigationController.plan_route.
    coord = (
        Path(__file__).resolve().parents[2]
        / "custom_components/robots_second_brain/coordinator.py"
    ).read_text(encoding="utf-8")
    scan = (
        Path(__file__).resolve().parents[2]
        / "custom_components/robots_second_brain/scan_match.py"
    ).read_text(encoding="utf-8")
    assert "plan_point_goto_sections" not in coord
    assert "plan_goto_waypoints" not in scan
    assert "plan_route_async" in scan


@case("F31-S14")
def _(ctx):
    floor = _corridor()
    golden = parse_map(_raw_map(floor=floor, wall=set()))
    live = parse_map(_raw_map(floor=floor - {(7, 2)}, wall={(7, 2)}))
    fused = fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    assert (7, 2) in set(fused.wall.pixels)


@case("F31-S15")
def _(ctx):
    floor = _corridor(w=25, h=6)
    old = parse_map(_raw_map(floor=floor - {(12, 2)}, wall={(12, 2)}, robot_px=(2, 3)))
    # Live has no floor at the wall cell → wall stays after update fusion.
    live = parse_map(_raw_map(floor=floor - {(12, 2)}, wall=set(), robot_px=(2, 3)))
    fused = fuse_maps_for_golden_update(old, live, MapTransform(0, 0, 0, 1.0))
    assert (12, 2) in set(fused.wall.pixels)


@case("F31-S16")
def _(ctx):
    floor = _corridor()
    g_raw = _raw_map(floor=floor, wall={(3, 1)})
    l_raw = _raw_map(floor=floor, wall={(9, 1)})
    golden = parse_map(g_raw)
    live = parse_map(l_raw)
    before_g = set(golden.wall.pixels)
    before_l = set(live.wall.pixels)
    fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    assert set(golden.wall.pixels) == before_g
    assert set(live.wall.pixels) == before_l


@case("F31-S17")
def _(ctx):
    old = parse_map(_raw_map(floor=_corridor(), wall=set()))
    empty = parse_map(
        {
            "__class": "ValetudoMap",
            "metaData": {},
            "size": {"x": 10, "y": 10},
            "pixelSize": 5,
            "layers": [],
            "entities": [],
        }
    )
    with pytest.raises(ValueError, match="floor"):
        fuse_maps_for_golden_update(old, empty, MapTransform(0, 0, 0, 1.0))


@case("F31-S18")
def _(ctx):
    # Coordinator rejects goals in forbidden; unit checks polygon helper presence.
    from robots_second_brain.shapes import point_in_polygon

    poly = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    assert point_in_polygon(5.0, 5.0, poly)


@case("F31-S19")
def _(ctx):
    live = parse_map(_raw_map(floor=_corridor(), wall=set(), robot_px=(2, 2)))
    _, _, strategy = plan_point_goto_sections(
        live, live.robot_cm, (60.0, 10.0), robot_radius_cm=0, spacing_cm=40
    )
    assert strategy == "direct_live"


@case("F31-S20")
def _(ctx):
    big = {(x, y) for x in range(120) for y in range(40)}
    golden = parse_map(_raw_map(floor=big, wall=set()))
    live = parse_map(_raw_map(floor=big, wall={(50, 10)}))
    fused = fuse_maps_for_routing(golden, live, MapTransform(0, 0, 0, 1.0))
    assert fused.floor and len(fused.floor.pixels) > 1000


@case("F31-S21")
def _(ctx):
    floor, wall = fuse_occupancy_sets(
        base_floor=set(),
        base_wall=set(),
        overlay_floor=set(),
        overlay_wall={(1, 1), (1, 1)},
    )
    assert wall == {(1, 1)}


@case("F31-S22")
def _(ctx):
    assert robot_radius_px(5, 15.0) >= 3


@case("F31-S23")
def _(ctx):
    with pytest.raises(ValueError):
        robot_radius_px(5, -1.0)


@case("F31-S24")
def _(ctx):
    live = parse_map(_raw_map(floor=_corridor(), wall=set(), robot_px=(2, 2)))
    _, _, strategy = plan_point_goto_sections(
        live,
        live.robot_cm,
        (70.0, 10.0),
        golden_map=live,
        transform=MapTransform(0, 0, 0, 1.0),
        robot_radius_cm=0,
        spacing_cm=40,
    )
    assert strategy == "fused_sections"


@case("F31-S25")
def _(ctx):
    floor = _corridor()
    old = _raw_map(floor=floor - {(4, 1)}, wall=set())
    live = _raw_map(floor=floor - {(4, 1)}, wall={(4, 1)})
    fused = fuse_maps_for_golden_update(
        parse_map(old), parse_map(live), MapTransform(0, 0, 0, 1.0)
    )
    raw = fused_map_to_raw(
        live,
        set(fused.floor.pixels),
        set(fused.wall.pixels),
        fusion_meta={"fused_for_golden_update": True},
    )
    assert parse_map(raw).wall is not None
    assert (4, 1) in set(parse_map(raw).wall.pixels)
