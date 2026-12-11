"""Unit tests for room rename (F02-G04 / F02-S11) — no Home Assistant import."""

from __future__ import annotations

import pytest

from robots_second_brain.zones import Room, rename_room_in_list


def _room(name: str, label: str | None = None) -> Room:
    return Room(
        name=name,
        label=label or name,
        polygon_cm=[[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
        iterations=1,
    )


def test_f02_g04_rename_label_and_id_keeps_geometry():
    rooms, updated = rename_room_in_list(
        [_room("buero", "Office")],
        "buero",
        new_name="wohnzimmer",
        new_label="Wohnzimmer",
    )
    assert updated.name == "wohnzimmer"
    assert updated.label == "Wohnzimmer"
    assert updated.polygon_cm == [
        [0.0, 0.0],
        [10.0, 0.0],
        [10.0, 10.0],
        [0.0, 10.0],
    ]
    assert [r.name for r in rooms] == ["wohnzimmer"]


def test_f02_s11_rename_collision_rejects():
    with pytest.raises(LookupError, match="kueche"):
        rename_room_in_list(
            [_room("buero"), _room("kueche")],
            "buero",
            new_name="kueche",
        )


def test_rename_label_only():
    rooms, updated = rename_room_in_list(
        [_room("buero", "Office")],
        "buero",
        new_label="Arbeitszimmer",
    )
    assert updated.name == "buero"
    assert updated.label == "Arbeitszimmer"
    assert rooms[0].label == "Arbeitszimmer"


def test_rename_unknown_room():
    with pytest.raises(KeyError):
        rename_room_in_list([_room("buero")], "missing", new_label="X")


def test_rename_empty_new_name():
    with pytest.raises(ValueError, match="new_name"):
        rename_room_in_list([_room("buero")], "buero", new_name="  ")
