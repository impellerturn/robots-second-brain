"""F45 — dynamic zone coverage on the fusion map."""

from __future__ import annotations

import math
from pathlib import Path

from robots_second_brain.transform import MapTransform
from rsb_core.brain.zone_optimizer import optimize_room_zones
from rsb_core.zone_coverage import (
    CoverageRun,
    FloorWorld,
    RoomShape,
    assign_open_cells,
    build_floor_target,
    connected_from,
    coverage_skip_reason,
    has_solid_core,
    more_work_pending,
    remainder_label,
    significant_open,
)
from tests.katalog_registry import case

ROOT = Path(__file__).resolve().parents[2]
IDENTITY = MapTransform(0.0, 0.0, 0.0, 1.0)
CELL = 10.0


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[list[float]]:
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _cells(x0: float, y0: float, x1: float, y1: float, cell: float = CELL) -> set[tuple[int, int]]:
    out: set[tuple[int, int]] = set()
    ix0 = int(math.floor(x0 / cell))
    iy0 = int(math.floor(y0 / cell))
    ix1 = int(math.floor((x1 - 1e-6) / cell))
    iy1 = int(math.floor((y1 - 1e-6) / cell))
    for ix in range(ix0, ix1 + 1):
        for iy in range(iy0, iy1 + 1):
            out.add((ix, iy))
    return out


def _world(
    walkable: set[tuple[int, int]],
    start: tuple[int, int],
    rooms: list[RoomShape],
    forbidden: list | None = None,
    *,
    cell: float = CELL,
) -> FloorWorld:
    return FloorWorld(
        walkable=set(walkable),
        start=start,
        rooms=rooms,
        forbidden_polygons=list(forbidden or []),
        cell_cm=cell,
    )


@case("F45-G01")
def _(ctx):
    mask_run = CoverageRun(CELL)
    floor = _cells(0, 0, 200, 100)
    added = mask_run.mask.stamp_live_rects([[0, 0, 80, 80]], IDENTITY, floor)
    assert added == len(_cells(0, 0, 80, 80))
    assert (0, 0) in mask_run.mask.cells
    assert (9, 0) not in mask_run.mask.cells  # centre x=95 is outside the rect


@case("F45-G02")
def _(ctx):
    run = CoverageRun(CELL)
    floor = _cells(0, 0, 200, 100)
    rects = [[0, 0, 100, 100]]
    first = run.commit_success(rects, IDENTITY, floor)
    second = run.commit_success(rects, IDENTITY, floor)
    assert first > 0
    assert second == 0
    assert len(run.mask.cells) == first


@case("F45-G03")
def _(ctx):
    held = MapTransform(100.0, 0.0, 0.0, 1.0)
    run = CoverageRun(CELL)
    floor = _cells(0, 0, 300, 100)
    # Live rect sits on golden [0, 80) because live = golden + 100.
    run.commit_success([[100, 0, 180, 80]], held, floor)
    assert (0, 0) in run.mask.cells
    assert (7, 0) in run.mask.cells
    assert (15, 0) not in run.mask.cells


@case("F45-G04")
def _(ctx):
    run = CoverageRun(CELL)
    floor = _cells(0, 0, 200, 100)
    run.arm_zone([[0, 0, 100, 100]])
    assert run.abort_zone() == 0
    assert run.mask.cells == set()
    added = run.commit_success([[0, 0, 80, 80]], IDENTITY, floor)
    assert added > 0
    run.arm_zone([[80, 0, 160, 80]])
    run.abort_zone()
    assert (10, 0) not in run.mask.cells


@case("F45-G05")
def _(ctx):
    room = _cells(0, 0, 200, 200)
    extra = _cells(300, 0, 600, 200)
    hall = _cells(200, 80, 300, 120)
    floor = room | extra | hall
    world = _world(floor, (10, 10), [RoomShape("schlaf", _rect(0, 0, 200, 200))])
    target = build_floor_target(world)
    assert (40, 10) in target.reachable
    assert (40, 10) not in target.target
    assert target.target == target.room_cells["schlaf"]


@case("F45-G06")
def _(ctx):
    room_a = _cells(0, 0, 200, 200)
    room_b = _cells(400, 0, 600, 200)
    hall = _cells(200, 60, 400, 140)
    floor = room_a | room_b | hall
    world = _world(
        floor,
        (10, 10),
        [
            RoomShape("flur", _rect(0, 0, 200, 200)),
            RoomShape("buero", _rect(400, 0, 600, 200)),
        ],
    )
    target = build_floor_target(world)
    assert (20, 10) in target.target
    assert (20, 10) not in target.room_cells["flur"]
    assert (20, 10) not in target.room_cells["buero"]


@case("F45-G07")
def _(ctx):
    floor = _cells(0, 0, 400, 200)
    world = _world(
        floor,
        (5, 5),
        [RoomShape("og", _rect(0, 0, 400, 200))],
        forbidden=[_rect(200, 0, 400, 200)],
    )
    target = build_floor_target(world)
    assert all(ix < 20 for ix, _iy in target.target)
    assert (25, 5) not in target.reachable


@case("F45-G08")
def _(ctx):
    poly = _rect(0, 0, 400, 400)

    def done(x: float, y: float) -> bool:
        return x < 200.0

    result = optimize_room_zones(poly, IDENTITY, completed_live_cm=done)
    assert result.rects
    for rect in result.rects:
        assert rect[0] >= 170.0
        assert rect[2] - rect[0] >= 80.0


@case("F45-G09")
def _(ctx):
    room_a = _cells(0, 0, 200, 200)
    room_b = _cells(200, 0, 400, 200)
    floor = room_a | room_b
    rooms = [
        RoomShape("a", _rect(0, 0, 200, 200)),
        RoomShape("b", _rect(200, 0, 400, 200)),
    ]
    world = _world(floor, (5, 5), rooms)
    target = build_floor_target(world)
    run = CoverageRun(CELL)
    run.commit_success([[0, 0, 200, 200]], IDENTITY, floor)
    decision = run.follow_up(target, rooms)
    assert decision.needs_more is True
    assert decision.room_ids == ("b",)
    run.commit_success([[200, 0, 400, 200]], IDENTITY, floor)
    done = run.follow_up(target, rooms)
    assert done.needs_more is False
    assert done.reason == "covered"


@case("F45-G10")
def _(ctx):
    floor = _cells(0, 0, 200, 200)
    run = CoverageRun(CELL)
    assert run.gap_if_stamped(floor, [[0, 0, 80, 80]], IDENTITY, floor) is True
    assert more_work_pending(rooms_left=False, gap_remains=True) is True


@case("F45-S01")
def _(ctx):
    run = CoverageRun(CELL)
    run.arm_zone([[0, 0, 500, 500]])
    assert run.abort_zone() == 0
    assert not run.mask.cells


@case("F45-S02")
def _(ctx):
    run = CoverageRun(CELL)
    walkable = _cells(0, 0, 40, 40)
    run.mask.stamp_live_rects([[0, 0, 200, 200]], IDENTITY, walkable)
    assert run.mask.cells == walkable
    assert (10, 10) not in run.mask.cells


@case("F45-S03")
def _(ctx):
    run = CoverageRun(CELL)
    floor = _cells(0, 0, 100, 100)
    run.commit_success([[0, 0, 100, 100]], IDENTITY, floor)
    assert run.mask.stamp_live_rects([[0, 0, 100, 100]], IDENTITY, floor) == 0


@case("F45-S04")
def _(ctx):
    run = CoverageRun(CELL)
    before = set(run.mask.cells)
    run.arm_zone([[0, 0, 300, 300]])
    assert run.inflight is not None
    assert run.mask.cells == before


@case("F45-S05")
def _(ctx):
    near = _cells(0, 0, 200, 200)
    far = _cells(800, 800, 1000, 1000)
    world = _world(
        near | far,
        (5, 5),
        [
            RoomShape("nah", _rect(0, 0, 200, 200)),
            RoomShape("fern", _rect(800, 800, 1000, 1000)),
        ],
    )
    target = build_floor_target(world)
    assert target.room_cells["fern"] == frozenset()
    assert all(cell[0] < 40 for cell in target.target)


@case("F45-S06")
def _(ctx):
    bedroom = _cells(0, 0, 200, 200)
    office = _cells(400, 0, 600, 200)
    hall = _cells(200, 80, 400, 120)
    world = _world(
        bedroom | office | hall,
        (8, 8),
        [RoomShape("schlaf", _rect(0, 0, 200, 200))],
    )
    target = build_floor_target(world)
    assert (45, 10) in target.reachable
    assert (45, 10) not in target.target
    assert target.target.isdisjoint(office)


@case("F45-S07")
def _(ctx):
    floor = _cells(0, 0, 300, 200)
    world = _world(
        floor,
        (2, 2),
        [RoomShape("alles", _rect(0, 0, 300, 200))],
        forbidden=[_rect(0, 0, 80, 80)],
    )
    target = build_floor_target(world)
    assert (2, 2) not in target.target
    assigned = assign_open_cells(target.target, world.rooms, target.reachable, CELL)
    assert all(ix >= 8 or iy >= 8 for ix, iy in assigned.get("alles", []))


@case("F45-S08")
def _(ctx):
    crumb = _cells(0, 0, 40, 200)  # 40 cm wide, no 80 cm square
    assert has_solid_core(crumb, CELL) is False
    assert significant_open(crumb, set(), CELL) == set()


@case("F45-S09")
def _(ctx):
    core = _cells(0, 0, 80, 80)
    assert has_solid_core(core, CELL) is True
    assert significant_open(core, set(), CELL) == core


@case("F45-S10")
def _(ctx):
    poly = _rect(0, 0, 300, 300)
    result = optimize_room_zones(poly, IDENTITY, completed_live_cm=lambda _x, _y: True)
    assert result.rects == []
    assert result.uncovered_cells == 0


@case("F45-S11")
def _(ctx):
    poly = _rect(0, 0, 400, 300)

    def done(x: float, y: float) -> bool:
        return x < 200.0

    result = optimize_room_zones(poly, IDENTITY, completed_live_cm=done)
    assert result.rects
    for rect in result.rects:
        assert 170.0 <= rect[0] <= 220.0


@case("F45-S12")
def _(ctx):
    floor = _cells(0, 0, 200, 200)
    rooms = [RoomShape("a", _rect(0, 0, 200, 200))]
    world = _world(floor, (1, 1), rooms)
    target = build_floor_target(world)
    run = CoverageRun(CELL, max_rounds=8)
    first = run.follow_up(target, rooms)
    assert first.needs_more is True
    second = run.follow_up(target, rooms)
    assert second.needs_more is False
    assert second.reason == "no_progress"
    assert second.open_count > 0


@case("F45-S13")
def _(ctx):
    floor = _cells(0, 0, 300, 200)
    rooms = [RoomShape("a", _rect(0, 0, 300, 200))]
    target = build_floor_target(_world(floor, (1, 1), rooms))
    run = CoverageRun(CELL, max_rounds=1)
    assert run.follow_up(target, rooms).needs_more is True
    # Shrink a little so the stop is the cap, not "no progress".
    run.mask.cells.add(next(iter(floor)))
    limited = run.follow_up(target, rooms)
    assert limited.needs_more is False
    assert limited.reason == "limit"
    assert "a" in limited.room_ids


@case("F45-S14")
def _(ctx):
    floor = _cells(0, 0, 200, 200)
    # Open floor with a core, but no mission room left that could own it.
    decision = CoverageRun(CELL).follow_up(floor, [], reachable=floor)
    assert decision.needs_more is False
    assert decision.reason == "no_rect"
    assert decision.room_ids == ()


@case("F45-S15")
def _(ctx):
    rooms = [
        RoomShape("nah", _rect(0, 0, 100, 100)),
        RoomShape("fern", _rect(400, 0, 500, 100)),
    ]
    reachable = _cells(0, 0, 500, 100)
    cell = (12, 2)  # centre x=125, closer to the near room
    assigned = assign_open_cells([cell], rooms, reachable, CELL)
    assert cell in assigned["nah"]
    assert "fern" not in assigned


@case("F45-S16")
def _(ctx):
    rooms = [
        RoomShape("innen", _rect(0, 0, 200, 200)),
        RoomShape("neben", _rect(210, 0, 400, 200)),
    ]
    cell = (1, 1)  # clearly inside the first polygon
    assigned = assign_open_cells([cell], rooms, _cells(0, 0, 400, 200), CELL)
    assert assigned == {"innen": [cell]}


@case("F45-S17")
def _(ctx):
    floor = _cells(0, 0, 160, 160)
    run = CoverageRun(CELL)
    assert run.gap_if_stamped(floor, [[0, 0, 160, 160]], IDENTITY, floor) is False
    assert run.mask.cells == set()


@case("F45-S18")
def _(ctx):
    floor = _cells(0, 0, 300, 200)
    run = CoverageRun(CELL)
    assert run.gap_if_stamped(floor, [[0, 0, 100, 100]], IDENTITY, floor) is True


@case("F45-S19")
def _(ctx):
    assert more_work_pending(rooms_left=False, gap_remains=False) is False


@case("F45-S20")
def _(ctx):
    floor = _cells(0, 0, 200, 200)
    rooms = [RoomShape("flur", _rect(0, 0, 200, 200))]
    target = build_floor_target(_world(floor, (1, 1), rooms))
    run = CoverageRun(CELL, max_rounds=8)
    run.follow_up(target, rooms)
    decision = run.follow_up(target, rooms)
    text = remainder_label(decision)
    assert decision.reason == "no_progress"
    assert "no_progress" in text
    assert "flur" in text
    assert str(decision.open_count) in text


@case("F45-S21")
def _(ctx):
    floor = _cells(0, 0, 50, 50)
    seen = connected_from(floor, (6, 0))
    assert seen == floor


@case("F45-S22")
def _(ctx):
    thin = _cells(0, 0, 400, 10)  # one cell row, body does not fit
    world = _world(thin, (0, 0), [RoomShape("steg", _rect(0, 0, 400, 10))])
    target = build_floor_target(world, robot_radius_cm=10.0)
    assert target.reachable == frozenset()
    assert target.target == frozenset()


@case("F45-S23")
def _(ctx):
    first = MapTransform(0.0, 0.0, 0.0, 1.0)
    later = MapTransform(50.0, 40.0, 0.2, 1.0)
    floor = _cells(0, 0, 200, 200)
    run = CoverageRun(CELL)
    run.commit_success([[0, 0, 80, 80]], first, floor)
    frozen = set(run.mask.cells)
    run.commit_success([[0, 0, 40, 40]], later, floor)
    assert frozen <= run.mask.cells
    assert (0, 0) in run.mask.cells


@case("F45-S24")
def _(ctx):
    result = optimize_room_zones(
        _rect(0, 0, 300, 300),
        IDENTITY,
        completed_live_cm=lambda _x, _y: True,
    )
    assert result.rects == []
    assert coverage_skip_reason(len(result.rects), result.uncovered_cells) == "covered"
    assert coverage_skip_reason(0, 12) == "below_min"
    assert coverage_skip_reason(1, 0) is None
    missions = (
        ROOT / "custom_components" / "robots_second_brain" / "missions.py"
    ).read_text(encoding="utf-8")
    assert "coverage_skip" in missions


@case("F45-S25")
def _(ctx):
    brain = ROOT / "rsb_core" / "zone_coverage.py"
    bundled = ROOT / "custom_components" / "robots_second_brain" / "zone_coverage.py"
    assert brain.is_file()
    assert not bundled.exists()
    missions = (
        ROOT / "custom_components" / "robots_second_brain" / "missions.py"
    ).read_text(encoding="utf-8")
    assert "commit_success" in missions
    assert "gap_if_stamped" in missions
    assert '"coverage"' in missions
