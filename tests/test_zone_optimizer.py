"""F24/F25 — heuristic room zone cover with generous expand and forbidden zones."""

from __future__ import annotations

import math

import pytest

from robots_second_brain.shapes import point_in_polygon
from robots_second_brain.transform import MapTransform
from rsb_core.brain.zone_optimizer import (
    DEFAULT_FORBIDDEN_OVERLAP_CM,
    DEFAULT_MAX_EXPAND_CM,
    DEFAULT_MIN_CORE_AREA_CM2,
    DEFAULT_MIN_CORE_EDGE_CM,
    DEFAULT_MIN_EDGE_CM,
    DEFAULT_SOFT_OVERLAP_CM,
    _rect_overlap_extent_cm,
    optimize_room_zones,
    point_distance_to_polygon,
    polygon_penetration_cm,
    rect_live_to_golden_aabb,
)

IDENTITY = MapTransform(0.0, 0.0, 0.0, 1.0)


def _rect_edges_ok(rects, *, min_edge=DEFAULT_MIN_EDGE_CM):
    for r in rects:
        assert r[2] - r[0] >= min_edge - 1e-6
        assert r[3] - r[1] >= min_edge - 1e-6


def _assert_core_navigable(rect, poly, *, cell=10.0):
    """Sample room cells inside the zone; core bbox and area must meet minima."""
    xs: list[float] = []
    ys: list[float] = []
    y = float(rect[1]) + cell / 2
    while y < float(rect[3]) - 1e-9:
        x = float(rect[0]) + cell / 2
        while x < float(rect[2]) - 1e-9:
            if point_in_polygon(x, y, poly):
                xs.append(x)
                ys.append(y)
            x += cell
        y += cell
    assert xs, "zone has no room core"
    assert (max(xs) - min(xs) + cell) >= DEFAULT_MIN_CORE_EDGE_CM - 1e-3
    assert (max(ys) - min(ys) + cell) >= DEFAULT_MIN_CORE_EDGE_CM - 1e-3
    assert len(xs) * cell * cell >= DEFAULT_MIN_CORE_AREA_CM2 - 1e-3


def _rect_cells_within_expand(rect, poly, *, expand=DEFAULT_MAX_EXPAND_CM, cell=10.0):
    x1, y1, x2, y2 = map(float, rect)
    y = y1 + cell / 2
    while y < y2 - 1e-9:
        x = x1 + cell / 2
        while x < x2 - 1e-9:
            assert point_distance_to_polygon(x, y, poly) <= expand + cell / 2 + 1e-3
            x += cell
        y += cell


def test_f24_g01_single_rectangle_room():
    poly = [[0, 0], [200, 0], [200, 160], [0, 160]]
    result = optimize_room_zones(poly, IDENTITY)
    assert len(result.rects) == 1
    _rect_edges_ok(result.rects)
    live_poly = [(float(p[0]), float(p[1])) for p in poly]
    _rect_cells_within_expand(result.rects[0], live_poly)
    _assert_core_navigable(result.rects[0], live_poly)
    assert result.uncovered_cells == 0


def test_f24_g02_l_shape_two_rects():
    ell = [
        [0, 0],
        [200, 0],
        [200, 100],
        [100, 100],
        [100, 200],
        [0, 200],
    ]
    result = optimize_room_zones(ell, IDENTITY)
    assert 1 <= len(result.rects) <= 2
    _rect_edges_ok(result.rects)
    live_poly = [(float(p[0]), float(p[1])) for p in ell]
    for rect in result.rects:
        _rect_cells_within_expand(rect, live_poly)
        _assert_core_navigable(rect, live_poly)


def test_f24_g02_waist_gap_gets_extra_zone():
    """Mid-height waist left uncovered by two soft-capped bands must be filled.

    F24-G02 / F24-S08: residual soft-aware expand covers navigable interior
    leftovers instead of starving after maximal free-space expands.
    """
    from rsb_core.brain.zone_optimizer import _soft_overlap_extent

    # Tall body with a narrow mid waist (Bad-like), plus foreign rooms that
    # force banded expands rather than one room-filling rect.
    target = [
        [2000, 2200],
        [2600, 2200],
        [2600, 2340],
        [2400, 2340],
        [2400, 2400],
        [2600, 2400],
        [2600, 2620],
        [2080, 2620],
        [2080, 2400],
        [2220, 2400],
        [2220, 2340],
        [2000, 2340],
    ]
    foreign = [
        [[1800, 2000], [2700, 2000], [2700, 2180], [1800, 2180]],
        [[2700, 2200], [3200, 2200], [3200, 2700], [2700, 2700]],
        [[1800, 2400], [2000, 2400], [2000, 2800], [1800, 2800]],
    ]
    forbidden = [[[2300, 2340], [2400, 2340], [2400, 2400], [2300, 2400]]]
    result = optimize_room_zones(
        target,
        IDENTITY,
        foreign_polygons_golden=foreign,
        forbidden_polygons_golden=forbidden,
    )
    assert len(result.rects) >= 3
    assert result.uncovered_cells == 0
    _rect_edges_ok(result.rects)
    room_bbox = [2000.0, 2200.0, 2600.0, 2620.0]
    for i, a in enumerate(result.rects):
        for b in result.rects[i + 1 :]:
            assert (
                _soft_overlap_extent(a, b, room_bbox, DEFAULT_SOFT_OVERLAP_CM)
                <= DEFAULT_SOFT_OVERLAP_CM + 1e-6
            )
    live_poly = [(float(p[0]), float(p[1])) for p in target]
    for rect in result.rects:
        _assert_core_navigable(rect, live_poly)


def test_f24_synthetic_wet_room_fixture():
    """Pinned cover of a synthetic L-shaped wet room with a keep-out and a neighbour."""
    import json
    from pathlib import Path

    from robots_second_brain.shapes import bounding_box
    from rsb_core.brain.zone_optimizer import _soft_overlap_extent

    path = (
        Path(__file__).resolve().parent
        / "fixtures"
        / "zone_optimizer"
        / "wet_room_synthetic.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    tdict = data["transform"]
    transform = MapTransform(
        float(tdict["dx_cm"]),
        float(tdict["dy_cm"]),
        float(tdict["theta_rad"]),
        float(tdict["confidence"]),
    )
    result = optimize_room_zones(
        data["target"]["polygon_cm"],
        transform,
        foreign_polygons_golden=data["foreign_polygons_golden"],
        forbidden_polygons_golden=data["forbidden_polygons_golden"],
    )
    expected = data["expected"]
    assert result.uncovered_cells == expected["uncovered_cells"]
    assert len(result.rects) >= expected["min_zones"]
    assert len(result.rects) == len(expected["rects_live_cm"])
    for got, want in zip(result.rects, expected["rects_live_cm"], strict=True):
        assert [round(v, 1) for v in got] == [round(v, 1) for v in want]
    live_poly = [
        transform.apply_cm(float(p[0]), float(p[1]))
        for p in data["target"]["polygon_cm"]
    ]
    room_bbox = list(bounding_box(live_poly))
    soft = float(expected["max_soft_overlap_cm"])
    for i, a in enumerate(result.rects):
        for b in result.rects[i + 1 :]:
            assert _soft_overlap_extent(a, b, room_bbox, soft) <= soft + 1e-6
    _rect_edges_ok(result.rects)


def test_f24_g03_narrow_strip_has_no_navigable_core():
    strip = [[0, 0], [200, 0], [200, 40], [0, 40]]
    result = optimize_room_zones(strip, IDENTITY)
    assert result.rects == []
    assert result.uncovered_cells > 0


def test_f24_g04_deterministic():
    poly = [[10, 20], [210, 20], [210, 180], [10, 180]]
    a = optimize_room_zones(poly, IDENTITY)
    b = optimize_room_zones(poly, IDENTITY)
    assert a.rects == b.rects
    assert a.uncovered_cells == b.uncovered_cells


def test_f24_g05_rotated_transform_live_axis_aligned():
    poly = [[0, 0], [200, 0], [200, 160], [0, 160]]
    t = MapTransform(dx_cm=50.0, dy_cm=-20.0, theta_rad=math.pi / 2, confidence=1.0)
    result = optimize_room_zones(poly, t)
    assert result.frame == "live"
    assert len(result.rects) >= 1
    _rect_edges_ok(result.rects)
    live_poly = [t.apply_cm(float(p[0]), float(p[1])) for p in poly]
    for rect in result.rects:
        _rect_cells_within_expand(rect, live_poly)
        assert rect[2] > rect[0] and rect[3] > rect[1]
    assert result.rects[0] != [0, 0, 200, 160]


def test_f24_s01_core_edges_at_least_80():
    poly = [[0, 0], [300, 0], [300, 250], [120, 250], [120, 90], [0, 90]]
    result = optimize_room_zones(poly, IDENTITY)
    live_poly = [(float(p[0]), float(p[1])) for p in poly]
    _rect_edges_ok(result.rects)
    for rect in result.rects:
        _assert_core_navigable(rect, live_poly)


def test_f24_s02_no_cell_beyond_max_expand():
    poly = [[0, 0], [180, 0], [180, 140], [0, 140]]
    result = optimize_room_zones(poly, IDENTITY)
    live_poly = [(float(p[0]), float(p[1])) for p in poly]
    for rect in result.rects:
        _rect_cells_within_expand(rect, live_poly)


def test_f24_s03_foreign_room_blocks_deep_expand():
    target = [[0, 0], [200, 0], [200, 160], [0, 160]]
    foreign = [[250, 0], [450, 0], [450, 160], [250, 160]]
    result = optimize_room_zones(
        target,
        IDENTITY,
        foreign_polygons_golden=[foreign],
    )
    # A cell deep inside the foreign room must not appear in any zone.
    probe = (350.0, 80.0)
    assert polygon_penetration_cm(*probe, [(float(p[0]), float(p[1])) for p in foreign]) > 50
    for rect in result.rects:
        assert not (rect[0] <= probe[0] <= rect[2] and rect[1] <= probe[1] <= rect[3])


def test_f24_s04_invalid_polygon():
    with pytest.raises(ValueError):
        optimize_room_zones([[0, 0], [10, 0]], IDENTITY)


def test_f24_s10_bad_params():
    poly = [[0, 0], [100, 0], [100, 100], [0, 100]]
    with pytest.raises(ValueError):
        optimize_room_zones(poly, IDENTITY, cell_cm=0)
    with pytest.raises(ValueError):
        optimize_room_zones(poly, IDENTITY, min_edge_cm=-1)
    with pytest.raises(ValueError):
        optimize_room_zones(poly, IDENTITY, max_expand_cm=0)


def test_f24_s11_max_expand_capped():
    poly = [[0, 0], [200, 0], [200, 160], [0, 160]]
    a = optimize_room_zones(poly, IDENTITY, max_expand_cm=500)
    b = optimize_room_zones(poly, IDENTITY, max_expand_cm=5000)
    assert a.rects == b.rects


def test_f24_s18_identity_stays_near_room():
    poly = [[40, 40], [240, 40], [240, 200], [40, 200]]
    result = optimize_room_zones(poly, IDENTITY)
    for rect in result.rects:
        assert rect[0] >= 40 - DEFAULT_MAX_EXPAND_CM - 1e-3
        assert rect[1] >= 40 - DEFAULT_MAX_EXPAND_CM - 1e-3
        assert rect[2] <= 240 + DEFAULT_MAX_EXPAND_CM + 1e-3
        assert rect[3] <= 200 + DEFAULT_MAX_EXPAND_CM + 1e-3


def test_f24_g08_live_to_golden_overlay():
    t = MapTransform(dx_cm=10.0, dy_cm=5.0, theta_rad=0.0, confidence=1.0)
    live = [10.0, 5.0, 110.0, 85.0]
    golden = rect_live_to_golden_aabb(live, t)
    assert golden == pytest.approx([0.0, 0.0, 100.0, 80.0])


# Mission public-zone hiding lives under tests/ha/test_mission_zone_privacy.py
# (needs Home Assistant import graph; run via ./scripts/run_ha_tests.sh).


def test_f24_s21_optimize_returns_live_not_golden_copy_under_rotation():
    poly = [[0, 0], [150, 0], [150, 150], [0, 150]]
    t = MapTransform(0.0, 0.0, math.pi / 2, 1.0)
    result = optimize_room_zones(poly, t)
    for rect in result.rects:
        assert not (
            rect[0] >= -1e-3
            and rect[1] >= -1e-3
            and rect[2] <= 150 + 1e-3
            and rect[3] <= 150 + 1e-3
            and rect[0] >= 0
        )


def test_f24_s22_core_area_at_least_half_square_meter():
    poly = [[0, 0], [300, 0], [300, 120], [0, 120]]
    result = optimize_room_zones(poly, IDENTITY)
    assert len(result.rects) >= 1
    live_poly = [(float(p[0]), float(p[1])) for p in poly]
    for rect in result.rects:
        _assert_core_navigable(rect, live_poly)


def test_f24_s08_own_zone_soft_overlap_hard_cap():
    # Wide room that free-space expand used to cover with heavily stacked rects.
    from rsb_core.brain.zone_optimizer import _clip_rect_to_bbox

    poly = [
        [0, 0],
        [500, 0],
        [500, 200],
        [200, 200],
        [200, 400],
        [0, 400],
    ]
    result = optimize_room_zones(poly, IDENTITY)
    assert len(result.rects) >= 1
    room_bbox = [0.0, 0.0, 500.0, 400.0]
    for i, a in enumerate(result.rects):
        for b in result.rects[i + 1 :]:
            ca = _clip_rect_to_bbox(a, room_bbox, DEFAULT_SOFT_OVERLAP_CM)
            cb = _clip_rect_to_bbox(b, room_bbox, DEFAULT_SOFT_OVERLAP_CM)
            if ca is None or cb is None:
                continue
            assert _rect_overlap_extent_cm(ca, cb) <= DEFAULT_SOFT_OVERLAP_CM + 1e-6
    assert result.uncovered_cells == 0


def test_f25_g04_forbidden_overlap_at_most_10cm():
    target = [[0, 0], [300, 0], [300, 200], [0, 200]]
    shower = [[120, 60], [180, 60], [180, 140], [120, 140]]
    result = optimize_room_zones(
        target,
        IDENTITY,
        forbidden_polygons_golden=[shower],
    )
    shower_pts = [(float(p[0]), float(p[1])) for p in shower]
    deep = (150.0, 100.0)
    assert polygon_penetration_cm(*deep, shower_pts) > DEFAULT_FORBIDDEN_OVERLAP_CM
    for rect in result.rects:
        assert not (rect[0] <= deep[0] <= rect[2] and rect[1] <= deep[1] <= rect[3])


def test_f25_g05_expand_helps_fat_room_not_thin_core():
    # Fat enough for a navigable core; expand may still grow the outer rect.
    room = [[0, 0], [200, 0], [200, 120], [0, 120]]
    result = optimize_room_zones(room, IDENTITY)
    assert len(result.rects) >= 1
    live_poly = [(float(p[0]), float(p[1])) for p in room]
    for rect in result.rects:
        _assert_core_navigable(rect, live_poly)
        # Outer may exceed the tight room thanks to free-space expand.
        assert (rect[2] - rect[0]) >= 80 - 1e-6
        assert (rect[3] - rect[1]) >= 80 - 1e-6


def test_f25_s01_forbidden_budget_capped():
    target = [[0, 0], [200, 0], [200, 160], [0, 160]]
    shower = [[80, 40], [140, 40], [140, 120], [80, 120]]
    a = optimize_room_zones(
        target, IDENTITY, forbidden_polygons_golden=[shower], forbidden_overlap_cm=10
    )
    b = optimize_room_zones(
        target, IDENTITY, forbidden_polygons_golden=[shower], forbidden_overlap_cm=100
    )
    assert a.rects == b.rects


def test_f25_s02_foreign_budget_capped():
    target = [[0, 0], [200, 0], [200, 160], [0, 160]]
    foreign = [[180, 0], [400, 0], [400, 160], [180, 160]]
    a = optimize_room_zones(
        target, IDENTITY, foreign_polygons_golden=[foreign], foreign_overlap_cm=50
    )
    b = optimize_room_zones(
        target, IDENTITY, foreign_polygons_golden=[foreign], foreign_overlap_cm=500
    )
    assert a.rects == b.rects


def test_f25_s07_peer_rooms_are_not_foreign():
    # Without peer exclusion, the neighbour would be foreign and block deep expand.
    # Peers are simply omitted from foreign_polygons by the mission helper.
    target = [[0, 0], [150, 0], [150, 150], [0, 150]]
    peer = [[140, 0], [300, 0], [300, 150], [140, 150]]
    with_peer_as_foreign = optimize_room_zones(
        target, IDENTITY, foreign_polygons_golden=[peer]
    )
    without_foreign = optimize_room_zones(target, IDENTITY)
    # Peer treated as free: at least as generous as / not blocked by foreign mask.
    assert len(without_foreign.rects) <= len(with_peer_as_foreign.rects) + 1


def test_f25_s09_empty_forbidden_ignored():
    poly = [[0, 0], [200, 0], [200, 160], [0, 160]]
    result = optimize_room_zones(poly, IDENTITY, forbidden_polygons_golden=[[], [[0, 0]]])
    assert len(result.rects) >= 1


def test_sample_polygon_zones_still_exists_for_legacy():
    from robots_second_brain.shapes import sample_polygon_zones

    zones = sample_polygon_zones([[0, 0], [100, 0], [100, 100], [0, 100]], step_cm=50)
    assert len(zones) == 4
