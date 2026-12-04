"""One-slot previous-golden snapshot for user revert after an update (F18)."""

from __future__ import annotations

import copy
from typing import Any

from .zones import Room


def pack_previous_snapshot(
    *,
    golden_raw: dict[str, Any],
    golden_updated_at: str | None,
    rooms: list[Room],
    nav_path_golden_cm: list[list[float]],
    transform: dict[str, Any] | None,
    matched_live_nonce: str | None,
    stashed_at: str,
) -> dict[str, Any]:
    """Build a deep-copied snapshot of the golden dataset being displaced."""
    return {
        "golden_map": copy.deepcopy(golden_raw),
        "golden_updated_at": golden_updated_at,
        "rooms": [room.to_storage() for room in rooms],
        "zones": [room.to_storage() for room in rooms],
        "last_nav_path_golden_cm": copy.deepcopy(nav_path_golden_cm),
        "transform": copy.deepcopy(transform) if transform else None,
        "matched_live_nonce": matched_live_nonce,
        "stashed_at": stashed_at,
    }


def unpack_rooms(snapshot: dict[str, Any]) -> list[Room]:
    raw_rooms = snapshot.get("rooms")
    if raw_rooms is None:
        raw_rooms = snapshot.get("zones") or []
    return [Room.from_storage(item) for item in raw_rooms]


def validate_previous_snapshot(snapshot: Any) -> dict[str, Any]:
    if not isinstance(snapshot, dict):
        raise ValueError("previous_golden must be a dict")
    if not isinstance(snapshot.get("golden_map"), dict):
        raise ValueError("previous_golden.golden_map missing or invalid")
    return snapshot
