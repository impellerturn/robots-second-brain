"""F18 Previous Golden / Revert — one-slot backup after golden update."""

from __future__ import annotations

import copy

import pytest

from tests.katalog_registry import case, frontend_case, ha_case
from robots_second_brain.previous_golden import (
    pack_previous_snapshot,
    unpack_rooms,
    validate_previous_snapshot,
)
from robots_second_brain.zones import Room


def _room(name: str = "buero", x0: float = 1800.0) -> Room:
    return Room(
        name=name,
        label=name.title(),
        polygon_cm=[[x0, 2100], [x0 + 300, 2100], [x0 + 300, 2400], [x0, 2400]],
    )


def _snap(raw, rooms, *, stashed_at: str = "2026-11-12T12:00:00+00:00"):
    return pack_previous_snapshot(
        golden_raw=raw,
        golden_updated_at="2026-11-11T10:00:00+00:00",
        rooms=rooms,
        nav_path_golden_cm=[[1.0, 2.0], [3.0, 4.0]],
        transform={"dx_cm": 0.0, "dy_cm": 0.0, "theta_rad": 0.0, "confidence": 1.0},
        matched_live_nonce="nonce-old",
        stashed_at=stashed_at,
    )


@case("F18-G01")
def _(ctx):
    raw = ctx["golden_raw"]
    snap = _snap(raw, [_room()])
    assert snap["golden_map"] is not raw
    assert snap["golden_map"] == raw
    assert unpack_rooms(snap)[0].name == "buero"


@case("F18-G02")
def _(ctx):
    snap = _snap(ctx["golden_raw"], [_room()])
    validated = validate_previous_snapshot(snap)
    assert validated["stashed_at"]


@case("F18-G03")
def _(ctx):
    old = ctx["golden_raw"]
    new = copy.deepcopy(old)
    new.setdefault("metaData", {})["nonce"] = "new-nonce"
    prev = _snap(old, [_room("alt")])
    current_as_prev = _snap(new, [_room("neu")], stashed_at="2026-11-12T13:00:00+00:00")
    restored = unpack_rooms(prev)
    assert restored[0].name == "alt"
    assert current_as_prev["rooms"][0]["name"] == "neu"


@case("F18-G04")
def _(ctx):
    snap = _snap(ctx["golden_raw"], [_room()])
    assert snap["last_nav_path_golden_cm"] == [[1.0, 2.0], [3.0, 4.0]]


@case("F18-G05")
def _(ctx):
    room = _room()
    snap = _snap(ctx["golden_raw"], [room])
    out = unpack_rooms(snap)[0]
    assert out.polygon_cm == room.polygon_cm


@case("F18-G06")
def _(ctx):
    a = _snap(ctx["golden_raw"], [_room("a")], stashed_at="t1")
    b = _snap(ctx["tiny_map"], [_room("b")], stashed_at="t2")
    slot = a
    slot = b
    assert slot["stashed_at"] == "t2"
    assert unpack_rooms(slot)[0].name == "b"


@case("F18-G07")
def _(ctx):
    snap = _snap(ctx["golden_raw"], [])
    assert unpack_rooms(snap) == []


@case("F18-G08")
def _(ctx):
    snap = _snap(ctx["golden_raw"], [_room()])
    assert snap["zones"] == snap["rooms"]


@case("F18-G09")
def _(ctx):
    snap = _snap(ctx["golden_raw"], [_room()])
    assert snap["transform"] is not None
    assert "matched_live_nonce" in snap


@case("F18-G10")
def _(ctx):
    snap = _snap(ctx["golden_raw"], [_room("x")])
    mutated = copy.deepcopy(snap)
    mutated["rooms"][0]["name"] = "y"
    assert unpack_rooms(snap)[0].name == "x"


@case("F18-S01")
def _(ctx):
    with pytest.raises(ValueError):
        validate_previous_snapshot(None)


@case("F18-S02")
def _(ctx):
    with pytest.raises(ValueError):
        validate_previous_snapshot("not-a-dict")


@case("F18-S03")
def _(ctx):
    with pytest.raises(ValueError):
        validate_previous_snapshot({})


@case("F18-S04")
def _(ctx):
    with pytest.raises(ValueError):
        validate_previous_snapshot({"golden_map": None})


@case("F18-S05")
def _(ctx):
    with pytest.raises(ValueError):
        validate_previous_snapshot({"golden_map": []})


@case("F18-S06")
def _(ctx):
    snap = _snap(ctx["golden_raw"], [])
    assert unpack_rooms(snap) == []


@case("F18-S07")
def _(ctx):
    snap = {
        "golden_map": ctx["tiny_map"],
        "zones": [_room("legacy").to_storage()],
    }
    assert unpack_rooms(snap)[0].name == "legacy"


@case("F18-S08")
def _(ctx):
    room = _room()
    before = copy.deepcopy(room.polygon_cm)
    _snap(ctx["golden_raw"], [room])
    assert room.polygon_cm == before


@case("F18-S09")
def _(ctx):
    raw = ctx["golden_raw"]
    before = copy.deepcopy(raw.get("metaData"))
    snap = _snap(raw, [])
    snap["golden_map"].setdefault("metaData", {})["nonce"] = "mutated"
    assert raw.get("metaData") == before


@case("F18-S10")
def _(ctx):
    snap = pack_previous_snapshot(
        golden_raw=ctx["tiny_map"],
        golden_updated_at=None,
        rooms=[],
        nav_path_golden_cm=[],
        transform=None,
        matched_live_nonce=None,
        stashed_at="t",
    )
    assert snap["last_nav_path_golden_cm"] == []
    assert snap["transform"] is None


ha_case("F18-S11")  # service/WS without previous → error

frontend_case("F18-S12")  # Card button disabled without previous


@case("F18-S13")
def _(ctx):
    with pytest.raises(ValueError):
        validate_previous_snapshot({"golden_map": 123})


@case("F18-S14")
def _(ctx):
    snap = {
        "golden_map": ctx["tiny_map"],
        "rooms": [],
        "zones": [_room("z").to_storage()],
    }
    # Explicit empty rooms wins over zones (same as current golden load).
    assert unpack_rooms(snap) == []


@case("F18-S15")
def _(ctx):
    snap = _snap(ctx["golden_raw"], [_room("a"), _room("b", x0=2200)])
    names = [r.name for r in unpack_rooms(snap)]
    assert names == ["a", "b"]


@case("F18-S16")
def _(ctx):
    snap = _snap(ctx["tiny_map"], [])
    assert isinstance(snap["stashed_at"], str)


@case("F18-S17")
def _(ctx):
    path = [[10.0, 20.0]]
    snap = pack_previous_snapshot(
        golden_raw=ctx["tiny_map"],
        golden_updated_at=None,
        rooms=[],
        nav_path_golden_cm=path,
        transform=None,
        matched_live_nonce=None,
        stashed_at="t",
    )
    snap["last_nav_path_golden_cm"][0][0] = 99.0
    assert path[0][0] == 10.0


ha_case("F18-S18")  # HA service revert without previous
ha_case("F18-S19")  # HA storage write fail on revert
ha_case("F18-S20")  # HA unknown entry_id


@case("F18-S21")
def _(ctx):
    a = _snap(ctx["golden_raw"], [_room("a")], stashed_at="t1")
    b = _snap(ctx["tiny_map"], [_room("b")], stashed_at="t2")
    cur, prev = a, b
    cur, prev = prev, cur
    cur, prev = prev, cur
    assert unpack_rooms(cur)[0].name == "a"


@case("F18-S22")
def _(ctx):
    with pytest.raises(ValueError):
        validate_previous_snapshot({"golden_map": "x"})


@case("F18-S23")
def _(ctx):
    snap = pack_previous_snapshot(
        golden_raw=ctx["tiny_map"],
        golden_updated_at=None,
        rooms=[],
        nav_path_golden_cm=[],
        transform={"dx_cm": 1, "extra": True},
        matched_live_nonce=None,
        stashed_at="t",
    )
    assert snap["transform"]["extra"] is True


@case("F18-S24")
def _(ctx):
    snap = _snap(ctx["golden_raw"], [_room()])
    blob = str(snap)
    assert "password" not in blob.lower()


@case("F18-S25")
def _(ctx):
    with pytest.raises(ValueError):
        validate_previous_snapshot({"golden_map": False})
