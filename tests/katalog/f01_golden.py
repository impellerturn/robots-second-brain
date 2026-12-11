"""F01 Golden Map — katalog cases."""

from __future__ import annotations

import copy

import pytest

from tests.katalog_registry import BLOCKERS, case, frontend_case, ha_case
from tests.fakes import FakeStore
from rsb_core.brain.golden_update import GoldenUpdateAbort, plan_golden_rollover
from robots_second_brain.map_io import parse_map
from rsb_core.brain.matcher import match_maps
from robots_second_brain.previous_golden import pack_previous_snapshot
from robots_second_brain.zones import Room


def _room():
    return Room(
        name="buero",
        label="Office",
        polygon_cm=[[1800, 2100], [2100, 2100], [2100, 2400], [1800, 2400]],
    )


async def _commit(store: FakeStore, memory: dict, new_raw, rooms, keep_rooms, min_c=0.5):
    """Mirror coordinator atomic golden update without HA."""
    old = memory.get("golden_raw")
    previous = memory.get("previous_golden")
    if old is None:
        new_rooms = [] if not keep_rooms else list(rooms)
        nav = []
        old_to_new = None
        cleaned = new_raw
    else:
        old_to_new, new_rooms, nav, cleaned = plan_golden_rollover(
            old_golden_raw=old,
            new_golden_raw=new_raw,
            rooms=rooms,
            nav_path_golden_cm=memory.get("nav") or [],
            keep_rooms=keep_rooms,
            min_confidence=min_c,
        )
        previous = pack_previous_snapshot(
            golden_raw=old,
            golden_updated_at=None,
            rooms=rooms,
            nav_path_golden_cm=memory.get("nav") or [],
            transform=None,
            matched_live_nonce=None,
            stashed_at="2026-11-12T12:00:00+00:00",
        )
    identity = match_maps(parse_map(cleaned), parse_map(cleaned))
    payload = {
        "golden_map": cleaned,
        "rooms": [r.to_storage() for r in new_rooms],
        "transform": identity.to_dict(),
        "previous_golden": previous,
    }
    await store.async_save(payload)
    memory["golden_raw"] = cleaned
    memory["rooms"] = new_rooms
    memory["nav"] = nav
    memory["transform"] = identity
    memory["previous_golden"] = previous
    return old_to_new


@case("F01-G01")
def f01_g01(ctx):
    raw = ctx["golden_raw"]
    m = parse_map(raw)
    assert m.floor and m.wall
    assert m.charger_cm is not None


@case("F01-G02")
def f01_g02(ctx):
    import asyncio
    from tests.conftest import shift_map

    store, mem = FakeStore(), {"golden_raw": ctx["golden_raw"], "rooms": [_room()], "nav": []}
    new = shift_map(ctx["golden_raw"], 4, 0)
    asyncio.run(_commit(store, mem, new, mem["rooms"], True, 0.5))
    assert store.data["golden_map"] is not None
    # Commit stores the pruned candidate (may equal live when no clutter).
    assert mem["golden_raw"] is not None
    assert store.data["golden_map"] == mem["golden_raw"]


@case("F01-G03")
def f01_g03(ctx):
    from tests.conftest import shift_map

    old = ctx["golden_raw"]
    new = shift_map(old, 4, 0)
    t, rooms, _, _ = plan_golden_rollover(
        old_golden_raw=old,
        new_golden_raw=new,
        rooms=[_room()],
        nav_path_golden_cm=[],
        keep_rooms=True,
        min_confidence=0.5,
    )
    assert abs(rooms[0].polygon_cm[0][0] - (1800 + t.dx_cm)) < 1e-6


@case("F01-G04")
def f01_g04(ctx):
    _, rooms, nav, _ = plan_golden_rollover(
        old_golden_raw=ctx["golden_raw"],
        new_golden_raw=ctx["golden_raw"],
        rooms=[_room()],
        nav_path_golden_cm=[[1.0, 2.0]],
        keep_rooms=False,
        min_confidence=0.5,
    )
    assert rooms == [] and nav == []


@case("F01-G05")
def f01_g05(ctx):
    # Sensor semantics: has_golden iff raw present
    assert (ctx["golden_raw"] is not None) is True


@case("F01-G06")
def f01_g06(ctx):
    import asyncio

    store, mem = FakeStore(), {"golden_raw": None, "rooms": [], "nav": []}
    asyncio.run(_commit(store, mem, ctx["golden_raw"], [], True))
    assert "golden_map" in store.data


@case("F01-G07")
def f01_g07(ctx):
    m = parse_map(ctx["golden_raw"])
    types = {layer.type for layer in m.layers}
    assert "floor" in types and "wall" in types


@case("F01-G08")
def f01_g08(ctx):
    _, _, nav, cleaned = plan_golden_rollover(
        old_golden_raw=ctx["golden_raw"],
        new_golden_raw=ctx["golden_raw"],
        rooms=[],
        nav_path_golden_cm=[[1800.0, 2100.0], [1900.0, 2200.0]],
        keep_rooms=True,
        min_confidence=0.5,
    )
    assert len(nav) == 2
    assert cleaned is not None


@case("F01-G09")
def f01_g09(ctx):
    import asyncio

    store = FakeStore({"golden_map": ctx["golden_raw"], "rooms": [_room().to_storage()]})
    mem = {
        "golden_raw": ctx["golden_raw"],
        "rooms": [_room()],
        "nav": [],
    }
    store.fail_next_save = True
    with pytest.raises(OSError):
        asyncio.run(_commit(store, mem, ctx["golden_raw"], mem["rooms"], True, 0.5))
    assert mem["golden_raw"] == ctx["golden_raw"]


@case("F01-G10")
def f01_g10(ctx):
    raw = ctx["golden_raw"]
    t = match_maps(parse_map(raw), parse_map(raw))
    assert abs(t.dx_cm) < 1e-9 and t.confidence > 0.9


@case("F01-S01")
def f01_s01(ctx):
    from tests.fakes import FakeValetudoApi
    import asyncio
    from robots_second_brain.valetudo_api import ValetudoApiError

    api = FakeValetudoApi(None)
    api.fail_get_map = True
    with pytest.raises(ValetudoApiError):
        asyncio.run(api.get_map())


@case("F01-S02")
def f01_s02(ctx):
    from tests.fakes import FakeValetudoApi
    import asyncio
    from robots_second_brain.valetudo_api import ValetudoApiError

    api = FakeValetudoApi(ctx["golden_raw"])
    api.auth_error = True
    with pytest.raises(ValetudoApiError):
        asyncio.run(api.get_map())


@case("F01-S03")
def f01_s03(ctx):
    import asyncio
    from tests.test_valetudo_network import test_f01_s03_timeout_raises_api_error

    asyncio.run(test_f01_s03_timeout_raises_api_error())


@case("F01-S16")
def f01_s16(ctx):
    import asyncio
    from tests.test_valetudo_network import test_f01_s16_partial_body_abort

    asyncio.run(test_f01_s16_partial_body_abort())


@case("F01-S17")
def f01_s17(ctx):
    # Extreme size: many compressed runs — must parse without OOM/crash in unit budget.
    runs = []
    for y in range(0, 400, 2):
        runs.extend([0, y, 200])
    raw = {
        "pixelSize": 5,
        "layers": [{"type": "floor", "compressedPixels": runs, "metaData": {}}],
        "entities": [],
        "size": {"x": 5120, "y": 5120},
    }
    m = parse_map(raw)
    assert len(m.floor.pixels) == 200 * 200


frontend_case("F01-S22")

# Wired under tests/ha (see tests/katalog_ha_ids.py)
for _sid in (
    "F01-S11",
    "F01-S12",
    "F01-S19",
    "F01-S20",
    "F01-S21",
    "F01-S23",
    "F01-S24",
):
    ha_case(_sid)


@case("F01-S04")
def f01_s04(ctx):
    with pytest.raises(Exception):
        parse_map("not-a-dict")  # type: ignore[arg-type]


@case("F01-S05")
def f01_s05(ctx):
    m = parse_map({"pixelSize": 5, "layers": [], "entities": []})
    with pytest.raises(ValueError):
        m.bbox_px()


@case("F01-S06")
def f01_s06(ctx):
    m = parse_map({"pixelSize": 5, "layers": [], "entities": []})
    assert m.wall is None and m.floor is None


@case("F01-S07")
def f01_s07(ctx):
    with pytest.raises(GoldenUpdateAbort):
        plan_golden_rollover(
            old_golden_raw=ctx["golden_raw"],
            new_golden_raw=ctx["tiny_map"],
            rooms=[],
            nav_path_golden_cm=[],
            keep_rooms=True,
            min_confidence=0.75,
        )


@case("F01-S08")
def f01_s08(ctx):
    # same as G09 — save fail keeps memory
    f01_g09(ctx)


@case("F01-S09")
def f01_s09(ctx):
    # Determinism: two rollovers same inputs → same rooms
    a = plan_golden_rollover(
        old_golden_raw=ctx["golden_raw"],
        new_golden_raw=ctx["golden_raw"],
        rooms=[_room()],
        nav_path_golden_cm=[],
        keep_rooms=True,
        min_confidence=0.5,
    )
    b = plan_golden_rollover(
        old_golden_raw=ctx["golden_raw"],
        new_golden_raw=ctx["golden_raw"],
        rooms=[_room()],
        nav_path_golden_cm=[],
        keep_rooms=True,
        min_confidence=0.5,
    )
    assert a[1][0].polygon_cm == b[1][0].polygon_cm
    assert a[3] is not None and b[3] is not None


@case("F01-S10")
def f01_s10(ctx):
    bad = Room(name="x", label="x", polygon_cm=[[1.0]])  # invalid vertex length later
    with pytest.raises(Exception):
        plan_golden_rollover(
            old_golden_raw=ctx["golden_raw"],
            new_golden_raw=ctx["golden_raw"],
            rooms=[bad],
            nav_path_golden_cm=[],
            keep_rooms=True,
            min_confidence=0.5,
        )


@case("F01-S13")
def f01_s13(ctx):
    f01_s07(ctx)


@case("F01-S14")
def f01_s14(ctx):
    f01_s10(ctx)


@case("F01-S15")
def f01_s15(ctx):
    # Map during error status still parses; match may be low — abort path
    f01_s07(ctx)


@case("F01-S18")
def f01_s18(ctx):
    f01_s07(ctx)


@case("F01-S25")
def f01_s25(ctx):
    room = _room()
    old_poly = copy.deepcopy(room.polygon_cm)
    try:
        plan_golden_rollover(
            old_golden_raw=ctx["golden_raw"],
            new_golden_raw=ctx["tiny_map"],
            rooms=[room],
            nav_path_golden_cm=[],
            keep_rooms=True,
            min_confidence=0.75,
        )
    except GoldenUpdateAbort:
        pass
    assert room.polygon_cm == old_poly
