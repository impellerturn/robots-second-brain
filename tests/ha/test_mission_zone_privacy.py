"""Mission public payloads hide zone rects (needs HA deps for missions import)."""

from __future__ import annotations

import pytest

from robots_second_brain.missions import Mission, build_room_details

pytestmark = pytest.mark.ha


def test_f24_public_mission_still_hides_zones() -> None:
    class _Room:
        def __init__(self, name, polygon_cm, forbidden=False):
            self.name = name
            self.polygon_cm = polygon_cm
            self.forbidden = forbidden

    class _Coord:
        rooms = [
            _Room("kueche", [[0, 0], [200, 0], [200, 160], [0, 160]]),
            _Room(
                "dusche",
                [[300, 0], [400, 0], [400, 100], [300, 100]],
                forbidden=True,
            ),
        ]

    details = build_room_details(_Coord(), ["kueche", "dusche"])
    assert details == [{"room_id": "kueche", "zones": [], "frame": "live"}]

    mission = Mission(
        id="m1",
        name="Kitchen",
        room_ids=["kueche"],
        primary_entry_id="entry",
        room_details=[
            {
                "room_id": "kueche",
                "frame": "live",
                "zones": [{"rect_cm": [0, 0, 100, 100], "state": "pending"}],
            }
        ],
    )
    public = mission.to_public()
    assert "room_details" not in public
    assert "rect_cm" not in str(public)


def test_public_mission_hides_zones() -> None:
    mission = Mission(
        id="m1",
        name="Kitchen",
        room_ids=["kueche"],
        primary_entry_id="entry",
        room_details=[
            {
                "room_id": "kueche",
                "frame": "live",
                "zones": [{"rect_cm": [0, 0, 50, 50], "state": "pending"}],
            }
        ],
    )
    stored = mission.to_storage()
    assert stored["room_details"][0]["zones"][0]["rect_cm"] == [0, 0, 50, 50]
    public = mission.to_public()
    assert "room_details" not in public
    assert "rect_cm" not in str(public)
    assert public["room_ids"] == ["kueche"]


def test_build_room_details_has_empty_live_shell() -> None:
    class _Room:
        def __init__(self, name):
            self.name = name
            self.polygon_cm = [[0, 0], [100, 0], [100, 100], [0, 100]]

    class _Coord:
        rooms = [_Room("kueche")]

    details = build_room_details(_Coord(), ["kueche"])
    assert details == [{"room_id": "kueche", "zones": [], "frame": "live"}]
