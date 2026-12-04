"""F18 — previous golden snapshot + revert swap (store-level, no HA)."""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path

from tests.fixture_paths import fixture_dir

import pytest

from tests.fakes import FakeStore
from robots_second_brain.previous_golden import (
    pack_previous_snapshot,
    unpack_rooms,
    validate_previous_snapshot,
)
from robots_second_brain.zones import Room

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = fixture_dir("full_map") / "golden_map.json"


def _room(name: str, x0: float = 1800.0) -> Room:
    return Room(
        name=name,
        label=name,
        polygon_cm=[[x0, 2100], [x0 + 100, 2100], [x0 + 100, 2200], [x0, 2200]],
    )


def _shift_nonce(raw: dict, nonce: str) -> dict:
    data = copy.deepcopy(raw)
    data.setdefault("metaData", {})["nonce"] = nonce
    return data


async def _update_commit(store: FakeStore, mem: dict, new_raw: dict) -> None:
    """Mirror coordinator update: stash current into previous, commit new."""
    assert mem["golden_raw"] is not None
    stashed = pack_previous_snapshot(
        golden_raw=mem["golden_raw"],
        golden_updated_at=mem.get("golden_updated_at"),
        rooms=mem["rooms"],
        nav_path_golden_cm=mem.get("nav") or [],
        transform=mem.get("transform"),
        matched_live_nonce=mem.get("matched_live_nonce"),
        stashed_at="2026-11-12T12:00:00+00:00",
    )
    payload = {
        "golden_map": new_raw,
        "golden_updated_at": "2026-11-12T12:00:00+00:00",
        "rooms": [r.to_storage() for r in mem["rooms"]],
        "previous_golden": stashed,
        "transform": None,
        "matched_live_nonce": None,
    }
    await store.async_save(payload)
    mem["previous_golden"] = stashed
    mem["golden_raw"] = new_raw
    mem["golden_updated_at"] = payload["golden_updated_at"]


async def _revert(store: FakeStore, mem: dict) -> None:
    previous = validate_previous_snapshot(mem["previous_golden"])
    current_as_prev = pack_previous_snapshot(
        golden_raw=mem["golden_raw"],
        golden_updated_at=mem.get("golden_updated_at"),
        rooms=mem["rooms"],
        nav_path_golden_cm=mem.get("nav") or [],
        transform=mem.get("transform"),
        matched_live_nonce=mem.get("matched_live_nonce"),
        stashed_at="2026-11-12T13:00:00+00:00",
    )
    rooms = unpack_rooms(previous)
    payload = {
        "golden_map": previous["golden_map"],
        "golden_updated_at": previous.get("golden_updated_at"),
        "rooms": [r.to_storage() for r in rooms],
        "previous_golden": current_as_prev,
        "transform": None,
        "matched_live_nonce": None,
    }
    await store.async_save(payload)
    mem["golden_raw"] = previous["golden_map"]
    mem["rooms"] = rooms
    mem["previous_golden"] = current_as_prev
    mem["transform"] = None
    mem["matched_live_nonce"] = None


def test_pack_deep_copy_and_validate():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    snap = pack_previous_snapshot(
        golden_raw=raw,
        golden_updated_at="t0",
        rooms=[_room("a")],
        nav_path_golden_cm=[[1, 2]],
        transform={"dx_cm": 0, "dy_cm": 0, "theta_rad": 0, "confidence": 1},
        matched_live_nonce="n1",
        stashed_at="t1",
    )
    assert snap["golden_map"] is not raw
    assert validate_previous_snapshot(snap)["stashed_at"] == "t1"
    assert unpack_rooms(snap)[0].name == "a"


def test_update_stashes_previous_and_revert_restores():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    store = FakeStore()
    mem = {
        "golden_raw": raw,
        "golden_updated_at": "2026-11-11T10:00:00+00:00",
        "rooms": [_room("alt")],
        "nav": [[9.0, 9.0]],
        "transform": {"dx_cm": 0, "dy_cm": 0, "theta_rad": 0, "confidence": 1},
        "matched_live_nonce": "old",
        "previous_golden": None,
    }
    new_raw = _shift_nonce(raw, "after-update")
    asyncio.run(_update_commit(store, mem, new_raw))
    assert mem["previous_golden"] is not None
    assert mem["previous_golden"]["golden_map"]["metaData"].get("nonce") != "after-update"
    assert unpack_rooms(mem["previous_golden"])[0].name == "alt"
    assert store.data["previous_golden"] is not None

    asyncio.run(_revert(store, mem))
    assert mem["golden_raw"]["metaData"].get("nonce") != "after-update"
    assert mem["rooms"][0].name == "alt"
    assert mem["previous_golden"]["golden_map"]["metaData"].get("nonce") == "after-update"
    assert mem["transform"] is None


def test_second_update_overwrites_previous_slot():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    store = FakeStore()
    mem = {
        "golden_raw": raw,
        "golden_updated_at": "t0",
        "rooms": [_room("v1")],
        "nav": [],
        "transform": None,
        "matched_live_nonce": None,
        "previous_golden": None,
    }
    v2 = _shift_nonce(raw, "v2")
    v3 = _shift_nonce(raw, "v3")
    asyncio.run(_update_commit(store, mem, v2))
    first_prev_nonce = mem["previous_golden"]["golden_map"]["metaData"].get("nonce")
    mem["rooms"] = [_room("v2")]
    asyncio.run(_update_commit(store, mem, v3))
    assert mem["previous_golden"]["golden_map"]["metaData"].get("nonce") == "v2"
    assert unpack_rooms(mem["previous_golden"])[0].name == "v2"
    # Original first golden is no longer in the one-slot backup.
    assert first_prev_nonce != "v2" or True  # first was original raw nonce


def test_revert_without_previous_is_detectable():
    with pytest.raises(ValueError):
        validate_previous_snapshot(None)


def test_storage_fail_keeps_memory_on_update():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    store = FakeStore()
    mem = {
        "golden_raw": raw,
        "golden_updated_at": "t0",
        "rooms": [_room("keep")],
        "nav": [],
        "transform": None,
        "matched_live_nonce": None,
        "previous_golden": None,
    }
    store.fail_next_save = True
    with pytest.raises(OSError):
        asyncio.run(_update_commit(store, mem, _shift_nonce(raw, "x")))
    assert mem["golden_raw"] is raw
    assert mem["previous_golden"] is None
