"""WebSocket API for the map editor card."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DATA_MISSIONS, DOMAIN, SUCTION_LEVELS, WEEKDAYS
from .coordinator import MapMatcherCoordinator
from .fleet import asset_coordinators, asset_summaries
from .missions import MissionManager, sample_room_live_zones
from .valetudo_api import ValetudoApiError

_LOGGER = logging.getLogger(__name__)


def _coordinator(hass: HomeAssistant, entry_id: str | None) -> MapMatcherCoordinator:
    entries = asset_coordinators(hass)
    if not entries:
        raise HomeAssistantError("RobotsSecondBrain is not configured")
    if entry_id:
        if entry_id not in entries:
            raise HomeAssistantError(f"Unknown config entry: {entry_id}")
        return entries[entry_id]
    if len(entries) == 1:
        return next(iter(entries.values()))
    raise HomeAssistantError("Multiple instances; pass entry_id")


def _missions(hass: HomeAssistant) -> MissionManager:
    manager = hass.data.get(DATA_MISSIONS)
    if manager is None:
        raise HomeAssistantError("Mission manager is not ready")
    return manager


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_list_entries)
    websocket_api.async_register_command(hass, ws_get_editor)
    websocket_api.async_register_command(hass, ws_upsert_room)
    websocket_api.async_register_command(hass, ws_rename_room)
    websocket_api.async_register_command(hass, ws_remove_room)
    websocket_api.async_register_command(hass, ws_save_golden)
    websocket_api.async_register_command(hass, ws_revert_golden)
    websocket_api.async_register_command(hass, ws_match)
    websocket_api.async_register_command(hass, ws_clean_rooms)
    websocket_api.async_register_command(hass, ws_navigate)
    websocket_api.async_register_command(hass, ws_navigate_point)
    websocket_api.async_register_command(hass, ws_cancel_nav)
    websocket_api.async_register_command(hass, ws_pause_action)
    websocket_api.async_register_command(hass, ws_resume_action)
    websocket_api.async_register_command(hass, ws_list_missions)
    websocket_api.async_register_command(hass, ws_upsert_mission)
    websocket_api.async_register_command(hass, ws_delete_mission)
    websocket_api.async_register_command(hass, ws_start_mission)
    websocket_api.async_register_command(hass, ws_cancel_mission)
    websocket_api.async_register_command(hass, ws_mission_history)
    websocket_api.async_register_command(hass, ws_get_mission_run)
    websocket_api.async_register_command(hass, ws_preview_room_zones)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/list_entries"})
@websocket_api.async_response
async def ws_list_entries(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    connection.send_result(msg["id"], asset_summaries(hass))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/get_editor",
        vol.Optional("entry_id"): cv.string,
        vol.Optional("fetch_live", default=True): cv.boolean,
    }
)
@websocket_api.async_response
async def ws_get_editor(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        payload = await coordinator.async_editor_payload(
            fetch_live=bool(msg.get("fetch_live", True))
        )
    except (HomeAssistantError, ValetudoApiError) as err:
        connection.send_error(msg["id"], "editor_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/upsert_room",
        vol.Optional("entry_id"): cv.string,
        vol.Required("room"): dict,
    }
)
@websocket_api.async_response
async def ws_upsert_room(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        room = msg["room"]
        # Accept storage shape (polygon_cm) or service shape (polygon)
        if "polygon_cm" in room and "polygon" not in room:
            room = {
                "name": room["name"],
                "label": room.get("label"),
                "polygon": room["polygon_cm"],
                "iterations": room.get("iterations", 1),
                "cover_mode": room.get("cover_mode", "bounding_box"),
                "slack_cm": room.get("slack_cm", 50),
                "snap_cm": room.get("snap_cm", 25),
                "grid_cm": room.get("grid_cm", 50),
                "forbidden": bool(room.get("forbidden", False)),
            }
        await coordinator.async_upsert_room(room)
        payload = await coordinator.async_editor_payload(fetch_live=False)
    except (HomeAssistantError, ValetudoApiError, ValueError, KeyError) as err:
        connection.send_error(msg["id"], "upsert_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/rename_room",
        vol.Optional("entry_id"): cv.string,
        vol.Required("old_name"): cv.string,
        vol.Optional("new_name"): cv.string,
        vol.Optional("new_label"): cv.string,
    }
)
@websocket_api.async_response
async def ws_rename_room(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        if msg.get("new_name") is None and msg.get("new_label") is None:
            raise ValueError("new_name or new_label required")
        coordinator = _coordinator(hass, msg.get("entry_id"))
        updated = await coordinator.async_rename_room(
            msg["old_name"],
            new_name=msg.get("new_name"),
            new_label=msg.get("new_label"),
        )
        payload = await coordinator.async_editor_payload(fetch_live=False)
        payload["renamed_to"] = updated.name
    except (HomeAssistantError, ValetudoApiError, ValueError) as err:
        connection.send_error(msg["id"], "rename_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/remove_room",
        vol.Optional("entry_id"): cv.string,
        vol.Required("name"): cv.string,
    }
)
@websocket_api.async_response
async def ws_remove_room(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        await coordinator.async_remove_room(msg["name"])
        payload = await coordinator.async_editor_payload(fetch_live=False)
    except (HomeAssistantError, ValetudoApiError) as err:
        connection.send_error(msg["id"], "remove_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/save_golden",
        vol.Optional("entry_id"): cv.string,
        vol.Optional("keep_rooms", default=True): cv.boolean,
    }
)
@websocket_api.async_response
async def ws_save_golden(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        await coordinator.async_save_golden_map(keep_rooms=bool(msg.get("keep_rooms", True)))
        payload = await coordinator.async_editor_payload(fetch_live=True)
    except (HomeAssistantError, ValetudoApiError) as err:
        connection.send_error(msg["id"], "golden_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/revert_golden",
        vol.Optional("entry_id"): cv.string,
    }
)
@websocket_api.async_response
async def ws_revert_golden(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        await coordinator.async_revert_golden_map()
        payload = await coordinator.async_editor_payload(fetch_live=True)
    except (HomeAssistantError, ValetudoApiError) as err:
        connection.send_error(msg["id"], "revert_golden_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/match",
        vol.Optional("entry_id"): cv.string,
    }
)
@websocket_api.async_response
async def ws_match(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        await coordinator.async_match()
        payload = await coordinator.async_editor_payload(fetch_live=True)
    except (HomeAssistantError, ValetudoApiError) as err:
        connection.send_error(msg["id"], "match_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/clean_rooms",
        vol.Optional("entry_id"): cv.string,
        vol.Optional("rooms"): [cv.string],
        vol.Optional("navigate", default=True): cv.boolean,
    }
)
@websocket_api.async_response
async def ws_clean_rooms(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        rooms = msg.get("rooms") or [room.name for room in coordinator.rooms]
        await _missions(hass).async_start_room_clean(
            entry_id=coordinator.entry.entry_id,
            room_ids=list(rooms),
        )
        payload = await coordinator.async_editor_payload(fetch_live=True)
    except (HomeAssistantError, ValetudoApiError, ValueError) as err:
        connection.send_error(msg["id"], "clean_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/navigate_to_room",
        vol.Optional("entry_id"): cv.string,
        vol.Required("room"): cv.string,
    }
)
@websocket_api.async_response
async def ws_navigate(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        await coordinator.async_navigate_to_room(msg["room"], user_command=True)
        payload = await coordinator.async_editor_payload(fetch_live=True)
    except (HomeAssistantError, ValetudoApiError) as err:
        connection.send_error(msg["id"], "navigate_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/navigate_to_point",
        vol.Optional("entry_id"): cv.string,
        vol.Required("x_cm"): vol.Coerce(float),
        vol.Required("y_cm"): vol.Coerce(float),
        vol.Optional("frame", default="golden"): vol.In(["golden", "live"]),
    }
)
@websocket_api.async_response
async def ws_navigate_point(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        await coordinator.async_navigate_to_point(
            msg["x_cm"],
            msg["y_cm"],
            frame=msg.get("frame", "golden"),
        )
        payload = await coordinator.async_editor_payload(fetch_live=True)
    except (HomeAssistantError, ValetudoApiError) as err:
        connection.send_error(msg["id"], "navigate_point_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/cancel_navigation",
        vol.Optional("entry_id"): cv.string,
    }
)
@websocket_api.async_response
async def ws_cancel_nav(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        await coordinator.async_cancel_navigation()
        payload = await coordinator.async_editor_payload(fetch_live=True)
    except (HomeAssistantError, ValetudoApiError) as err:
        connection.send_error(msg["id"], "cancel_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/pause_action",
        vol.Optional("entry_id"): cv.string,
    }
)
@websocket_api.async_response
async def ws_pause_action(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        await coordinator.async_pause_action()
        payload = await coordinator.async_editor_payload(fetch_live=True)
    except (HomeAssistantError, ValetudoApiError) as err:
        connection.send_error(msg["id"], "pause_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/resume_action",
        vol.Optional("entry_id"): cv.string,
    }
)
@websocket_api.async_response
async def ws_resume_action(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        await coordinator.async_resume_action()
        payload = await coordinator.async_editor_payload(fetch_live=True)
    except (HomeAssistantError, ValetudoApiError) as err:
        connection.send_error(msg["id"], "resume_error", str(err))
        return
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/list_missions"})
@websocket_api.async_response
async def ws_list_missions(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        connection.send_result(msg["id"], _missions(hass).overview())
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "missions_error", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/upsert_mission",
        vol.Optional("mission_id"): cv.string,
        vol.Required("name"): cv.string,
        vol.Required("room_ids"): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional("primary_entry_id"): cv.string,
        vol.Optional("suction_level"): vol.In(list(SUCTION_LEVELS)),
        vol.Optional("schedule"): vol.Any(
            None, {vol.Optional(day): vol.Any(None, cv.string) for day in WEEKDAYS}
        ),
        vol.Optional("skip_holidays", default=False): cv.boolean,
        vol.Optional("holiday_calendar_entity"): cv.entity_id,
        vol.Optional("start_now", default=True): cv.boolean,
    }
)
@websocket_api.async_response
async def ws_upsert_mission(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        data = {
            k: v
            for k, v in msg.items()
            if k not in {"id", "type", "mission_id"}
        }
        if msg.get("mission_id"):
            data["id"] = msg["mission_id"]
        mission = await _missions(hass).async_upsert_mission(data)
        connection.send_result(
            msg["id"],
            _missions(hass).overview() | {"mission": mission.to_public()},
        )
    except (HomeAssistantError, ValueError) as err:
        connection.send_error(msg["id"], "upsert_mission_error", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/delete_mission",
        vol.Required("mission_id"): cv.string,
    }
)
@websocket_api.async_response
async def ws_delete_mission(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        await _missions(hass).async_delete_mission(msg["mission_id"])
        connection.send_result(msg["id"], _missions(hass).overview())
    except (HomeAssistantError, ValueError) as err:
        connection.send_error(msg["id"], "delete_mission_error", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/start_mission",
        vol.Required("mission_id"): cv.string,
    }
)
@websocket_api.async_response
async def ws_start_mission(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        run = await _missions(hass).async_start_mission(msg["mission_id"])
        connection.send_result(
            msg["id"], _missions(hass).overview() | {"run": run.to_storage()}
        )
    except (HomeAssistantError, ValueError) as err:
        connection.send_error(msg["id"], "start_mission_error", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/cancel_mission",
        vol.Required("mission_id"): cv.string,
    }
)
@websocket_api.async_response
async def ws_cancel_mission(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        await _missions(hass).async_cancel_mission(msg["mission_id"])
        connection.send_result(msg["id"], _missions(hass).overview())
    except (HomeAssistantError, ValueError) as err:
        connection.send_error(msg["id"], "cancel_mission_error", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/mission_history",
        vol.Optional("limit", default=50): vol.All(vol.Coerce(int), vol.Range(min=1, max=200)),
    }
)
@websocket_api.async_response
async def ws_mission_history(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        connection.send_result(
            msg["id"],
            {"history": _missions(hass).list_history(limit=int(msg.get("limit") or 50))},
        )
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "history_error", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/get_mission_run",
        vol.Required("run_id"): cv.string,
    }
)
@websocket_api.async_response
async def ws_get_mission_run(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    try:
        run = _missions(hass).get_run(msg["run_id"])
        if run is None:
            raise HomeAssistantError(f"unknown run {msg['run_id']}")
        connection.send_result(msg["id"], {"run": run.to_storage()})
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "run_error", str(err))


def _rect_live_to_golden(rect: list[float] | tuple, transform: Any) -> list[float]:
    """Live rectangle to the golden box around its four corners."""
    x1, y1, x2, y2 = (float(v) for v in rect)
    pts = [
        transform.invert_cm(x, y)
        for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))
    ]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/preview_room_zones",
        vol.Optional("entry_id"): cv.string,
        vol.Required("room"): cv.string,
    }
)
@websocket_api.async_response
async def ws_preview_room_zones(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Sample live-frame zones for map debug overlay; does not start cleaning."""
    try:
        coordinator = _coordinator(hass, msg.get("entry_id"))
        room_name = str(msg["room"])
        room = next((r for r in coordinator.rooms if r.name == room_name), None)
        if room is None:
            raise HomeAssistantError(f"unknown room {room_name}")
        transform = coordinator.transform
        if transform is None:
            transform = await coordinator.async_match()
        if transform is None:
            raise HomeAssistantError("no transform available for zone preview")
        if getattr(room, "forbidden", False):
            raise HomeAssistantError(f"room {room_name} is a forbidden zone")
        sampled = await sample_room_live_zones(
            room.polygon_cm,
            transform,
            asset_entry_id=msg.get("entry_id"),
            room_id=room_name,
            rooms=list(coordinator.rooms),
            peer_room_ids={room_name},
            client=coordinator.addon_client,
        )
        zones_live = [z["rect_cm"] for z in sampled.get("zones") or []]
        zones_golden = [_rect_live_to_golden(r, transform) for r in zones_live]
        connection.send_result(
            msg["id"],
            {
                "room": room_name,
                "frame": "live",
                "zones_live_cm": zones_live,
                "zones_golden_cm": zones_golden,
                "uncovered_cells": sampled.get("uncovered_cells", 0),
            },
        )
    except (HomeAssistantError, ValetudoApiError, ValueError) as err:
        connection.send_error(msg["id"], "preview_zones_error", str(err))
