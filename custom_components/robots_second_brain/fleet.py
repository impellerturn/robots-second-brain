"""Fleet registry: each config entry is one robot asset with its own transform."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import MapMatcherCoordinator


def asset_coordinators(hass: "HomeAssistant") -> dict[str, "MapMatcherCoordinator"]:
    """Return entry_id → coordinator for registered robot assets."""
    raw = hass.data.get(DOMAIN) or {}
    out: dict[str, Any] = {}
    for key, value in raw.items():
        # Skip helper keys accidentally stored under DOMAIN.
        if hasattr(value, "vacuum_entity") and hasattr(value, "transform"):
            out[str(key)] = value
    return out


def asset_summaries(hass: "HomeAssistant") -> list[dict[str, Any]]:
    """Compact fleet list for WebSocket / card (transform is always per asset)."""
    summaries: list[dict[str, Any]] = []
    for entry_id, coord in asset_coordinators(hass).items():
        transform = coord.transform
        session_view = coord.session.session_view()
        vac = hass.states.get(coord.vacuum_entity)
        vac_name = None
        if vac is not None:
            vac_name = vac.attributes.get("friendly_name") or None
        # Prefer the vacuum's HA name for UI rows; entry.title is often the
        # integration/system label (e.g. "RobotsSecondBrain").
        display_title = (
            str(vac_name).strip()
            if vac_name
            else str(coord.entry.title or "").strip()
            or coord.vacuum_entity
        )
        summaries.append(
            {
                "entry_id": entry_id,
                "title": display_title,
                "entry_title": coord.entry.title,
                "vacuum_entity": coord.vacuum_entity,
                "vacuum_state": vac.state if vac is not None else None,
                "has_golden": coord.golden_raw is not None,
                "room_count": len(coord.rooms),
                "room_ids": [room.name for room in coord.rooms],
                # Flat fields for the card table (nested transform alone was ignored).
                "dx_cm": transform.dx_cm if transform else None,
                "dy_cm": transform.dy_cm if transform else None,
                "theta_deg": transform.theta_deg if transform else None,
                "theta_rad": transform.theta_rad if transform else None,
                "confidence": transform.confidence if transform else None,
                "transform": transform.to_dict() if transform else None,
                "matched_live_nonce": getattr(coord, "_matched_live_nonce", None),
                "match_in_progress": bool(coord._match_lock.locked()),  # noqa: SLF001
                "session_view": session_view,
                "session_phase": session_view.get("phase"),
                "session_headline": session_view.get("headline"),
                "session_busy": bool(session_view.get("busy")),
            }
        )
    summaries.sort(key=lambda item: (item["title"] or "", item["entry_id"]))
    return summaries


def asset_payload(coord: "MapMatcherCoordinator") -> dict[str, Any]:
    """Explicit per-robot transform block for the editor card."""
    transform = coord.transform
    return {
        "entry_id": coord.entry.entry_id,
        "title": coord.entry.title,
        "vacuum_entity": coord.vacuum_entity,
        "dx_cm": transform.dx_cm if transform else None,
        "dy_cm": transform.dy_cm if transform else None,
        "theta_deg": transform.theta_deg if transform else None,
        "theta_rad": transform.theta_rad if transform else None,
        "confidence": transform.confidence if transform else None,
        "matched_live_nonce": getattr(coord, "_matched_live_nonce", None),
    }
