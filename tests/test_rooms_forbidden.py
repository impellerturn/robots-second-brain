"""F25 — forbidden rooms persist, rename, skip mission details, and nav punch."""

from robots_second_brain.map_io import parse_map
from rsb_core.brain.pathfinding import (
    NoPathError,
    map_without_forbidden_polygons,
    plan_goto_waypoints,
    plan_point_goto_sections,
)
from robots_second_brain.shapes import point_in_polygon
from robots_second_brain.zones import Room, rename_room_in_list


def _corridor_raw(*, w: int = 40, h: int = 10, pixel_size: int = 5) -> dict:
    floor = {(x, y) for x in range(w) for y in range(h)}
    compressed: list[int] = []
    for x, y in sorted(floor):
        compressed.extend([x, y, 1])
    return {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 128, "y": 128},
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
                "points": [5 * pixel_size, 5 * pixel_size],
                "metaData": {"angle": 0},
            }
        ],
    }


def test_f25_g01_forbidden_roundtrip_storage():
    room = Room(
        name="dusche",
        label="Dusche",
        polygon_cm=[[0, 0], [100, 0], [100, 80], [0, 80]],
        forbidden=True,
    )
    stored = room.to_storage()
    assert stored["forbidden"] is True
    loaded = Room.from_storage(stored)
    assert loaded.forbidden is True


def test_f25_s03_s24_legacy_without_flag_is_false():
    loaded = Room.from_storage(
        {
            "name": "bad",
            "label": "Bad",
            "polygon_cm": [[0, 0], [100, 0], [100, 100], [0, 100]],
        }
    )
    assert loaded.forbidden is False


def test_f25_s04_explicit_false():
    loaded = Room.from_storage(
        {
            "name": "bad",
            "label": "Bad",
            "polygon_cm": [[0, 0], [100, 0], [100, 100], [0, 100]],
            "forbidden": False,
        }
    )
    assert loaded.forbidden is False


def test_f25_g09_rename_keeps_forbidden():
    rooms = [
        Room(
            name="dusche",
            label="Dusche",
            polygon_cm=[[0, 0], [80, 0], [80, 80], [0, 80]],
            forbidden=True,
        )
    ]
    updated, room = rename_room_in_list(rooms, "dusche", new_label="Dusche EG")
    assert room.forbidden is True
    assert updated[0].forbidden is True
    assert updated[0].label == "Dusche EG"


def test_f25_neighbor_context_splits_foreign_and_forbidden():
    from rsb_core.brain.zone_optimizer import neighbor_polygons_for_room

    class R:
        def __init__(self, name, poly, forbidden=False):
            self.name = name
            self.polygon_cm = poly
            self.forbidden = forbidden

    rooms = [
        R("kueche", [[0, 0], [100, 0], [100, 100], [0, 100]]),
        R("flur", [[100, 0], [200, 0], [200, 100], [100, 100]]),
        R("dusche", [[50, 120], [90, 120], [90, 160], [50, 160]], forbidden=True),
        R("peer", [[200, 0], [300, 0], [300, 100], [200, 100]]),
    ]
    foreign, forbidden = neighbor_polygons_for_room(
        rooms, "kueche", peer_room_ids={"kueche", "peer"}
    )
    assert len(forbidden) == 1
    assert foreign == [rooms[1].polygon_cm]


def test_f25_g08_map_without_forbidden_punches_floor():
    live = parse_map(_corridor_raw())
    # Mid-corridor "stairs" band in cm (pixel_size=5 → cell centres at *.5*5).
    stairs = [[80.0, 0.0], [120.0, 0.0], [120.0, 50.0], [80.0, 50.0]]
    punched = map_without_forbidden_polygons(live, [stairs])
    assert punched.floor is not None
    assert len(punched.floor.pixels) < len(live.floor.pixels)
    ps = punched.pixel_size
    for x, y in punched.floor.pixels:
        cx, cy = (x + 0.5) * ps, (y + 0.5) * ps
        assert not point_in_polygon(cx, cy, stairs)


def test_f25_s05_goto_waypoints_avoid_forbidden():
    live = parse_map(_corridor_raw(w=50, h=12))
    # Partial mid-corridor block (stairs): path must go around, never through.
    stairs = [[90.0, 15.0], [110.0, 15.0], [110.0, 40.0], [90.0, 40.0]]
    punched = map_without_forbidden_polygons(live, [stairs], keep_cm=[(25.0, 25.0)])
    wps = plan_goto_waypoints(
        punched,
        (25.0, 25.0),
        (220.0, 25.0),
        robot_radius_cm=0,
        spacing_cm=80.0,
        min_spacing_cm=40.0,
    )
    assert wps
    for x, y in wps:
        assert not point_in_polygon(x, y, stairs), f"waypoint inside forbidden: {(x, y)}"

    # Full-height stairs cut the only corridor → no path.
    wall = [[90.0, -10.0], [110.0, -10.0], [110.0, 80.0], [90.0, 80.0]]
    blocked = map_without_forbidden_polygons(live, [wall], keep_cm=[(25.0, 25.0)])
    try:
        plan_goto_waypoints(
            blocked,
            (25.0, 25.0),
            (220.0, 25.0),
            robot_radius_cm=0,
        )
        raise AssertionError("expected NoPathError through full forbidden band")
    except (NoPathError, ValueError):
        pass


def test_f25_g08_plan_point_goto_sections_respects_forbidden():
    live = parse_map(_corridor_raw(w=50, h=12))
    stairs = [[90.0, 15.0], [110.0, 15.0], [110.0, 40.0], [90.0, 40.0]]
    wps, _golden, strategy = plan_point_goto_sections(
        live,
        (25.0, 25.0),
        (220.0, 25.0),
        robot_radius_cm=0,
        spacing_cm=80.0,
        min_spacing_cm=40.0,
        forbidden_live_cm=[stairs],
    )
    assert strategy == "direct_live"
    assert wps
    for x, y in wps:
        assert not point_in_polygon(x, y, stairs)
