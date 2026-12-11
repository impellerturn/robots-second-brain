"""Home Assistant setup, services and platform wiring."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .addon_client import AddonClient, AddonClientError
from .const import (
    CONF_ADDON_TOKEN,
    CONF_ADDON_URL,
    DATA_MISSIONS,
    DEFAULT_ADDON_URL,
    DOMAIN,
    SERVICE_CANCEL_MISSION,
    SERVICE_CANCEL_NAVIGATION,
    SERVICE_CLEAN_ROOMS,
    SERVICE_CLEAN_ZONES,
    SERVICE_DELETE_MISSION,
    SERVICE_MATCH,
    SERVICE_NAVIGATE_TO_POINT,
    SERVICE_NAVIGATE_TO_ROOM,
    SERVICE_PAUSE_ACTION,
    SERVICE_REMOVE_ROOM,
    SERVICE_RENAME_ROOM,
    SERVICE_RESUME_ACTION,
    SERVICE_RETURN_TO_DOCK,
    SERVICE_REVERT_GOLDEN_MAP,
    SERVICE_SAVE_GOLDEN_MAP,
    SERVICE_SET_ROOMS,
    SERVICE_SET_ZONES,
    SERVICE_SCAN_UNTIL_MATCHABLE,
    SERVICE_START_MISSION,
    SERVICE_START_POST_MAP_WORKFLOW,
    SERVICE_UPSERT_MISSION,
    SERVICE_UPSERT_ROOM,
    SUCTION_LEVELS,
    WEEKDAYS,
)
from .coordinator import MapMatcherCoordinator
from .frontend import async_register_frontend
from .missions import MissionManager
from .valetudo_api import ValetudoApiError
from .websocket_api import async_register_websocket

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR]
_WS_KEY = f"{DOMAIN}_ws_registered"

POINT_SCHEMA = vol.All(cv.ensure_list, [vol.Coerce(float)], vol.Length(min=2, max=2))
POLYGON_SCHEMA = vol.All(cv.ensure_list, [POINT_SCHEMA], vol.Length(min=3))
RECT_SCHEMA = vol.All(cv.ensure_list, [vol.Coerce(float)], vol.Length(min=4, max=4))

ROOM_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Required("name"): cv.string,
            vol.Optional("label"): cv.string,
            vol.Optional("polygon"): POLYGON_SCHEMA,
            vol.Optional("rectangle"): RECT_SCHEMA,
            vol.Optional("rectangles"): vol.All(
                cv.ensure_list, [RECT_SCHEMA], vol.Length(min=1)
            ),
            vol.Optional("iterations", default=1): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=3)
            ),
            vol.Optional("cover_mode", default="bounding_box"): vol.In(
                ["bounding_box", "grid"]
            ),
            vol.Optional("slack_cm", default=50): vol.All(
                vol.Coerce(float), vol.Range(min=0, max=50)
            ),
            vol.Optional("snap_cm", default=25): vol.All(
                vol.Coerce(float), vol.Range(min=0, max=50)
            ),
            vol.Optional("grid_cm", default=50): vol.All(
                vol.Coerce(float), vol.Range(min=10, max=500)
            ),
            vol.Optional("forbidden", default=False): cv.boolean,
        }
    ),
    cv.has_at_least_one_key("polygon", "rectangle", "rectangles"),
)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up the integration domain (YAML optional / HACS load)."""
    hass.data.setdefault(DOMAIN, {})
    return True


async def _async_ensure_missions(hass: HomeAssistant) -> MissionManager:
    manager = hass.data.get(DATA_MISSIONS)
    if manager is not None:
        return manager
    manager = MissionManager(hass)
    await manager.async_load()
    manager.start_scheduler()
    hass.data[DATA_MISSIONS] = manager
    return manager


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up from a config entry.

    Brain container is mandatory. Missing URL or unreachable brain →
    ConfigEntryNotReady. Matching runs in the brain (GPU preferred).
    """
    from homeassistant.exceptions import ConfigEntryNotReady

    from .const import CONF_BRAIN_VERIFY_SSL, DEFAULT_BRAIN_VERIFY_SSL

    merged = {**entry.data, **entry.options}
    addon_url = str(merged.get(CONF_ADDON_URL) or DEFAULT_ADDON_URL).strip()
    if not addon_url:
        raise ConfigEntryNotReady(
            "Brain URL missing — start the Docker brain and set its https URL"
        )
    addon_token = merged.get(CONF_ADDON_TOKEN)
    if not str(addon_token or "").strip():
        raise ConfigEntryNotReady("Brain access token missing")
    verify_ssl = bool(merged.get(CONF_BRAIN_VERIFY_SSL, DEFAULT_BRAIN_VERIFY_SSL))
    session = async_get_clientsession(hass)
    addon = AddonClient(
        session,
        addon_url,
        auth_token=str(addon_token),
        # Warm/cold rematch in the brain can take tens of seconds.
        timeout_seconds=120.0,
        verify_ssl=verify_ssl,
    )
    try:
        ready = await addon.health()
    except AddonClientError as err:
        raise ConfigEntryNotReady(
            f"Brain unreachable at {addon_url}: {err}"
        ) from err
    if isinstance(ready, dict) and ready.get("ok") is False:
        raise ConfigEntryNotReady(f"Brain not ready at {addon_url}: {ready}")

    await async_register_frontend(hass)
    if not hass.data.get(_WS_KEY):
        async_register_websocket(hass)
        hass.data[_WS_KEY] = True

    await _async_ensure_missions(hass)

    coordinator = MapMatcherCoordinator(hass, entry)
    coordinator.addon_client = addon
    coordinator.addon_ready = True
    coordinator.navigation._compute_async = addon.compute  # noqa: SLF001
    await coordinator.async_load()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    _async_register_services(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN]:
            manager = hass.data.pop(DATA_MISSIONS, None)
            if manager is not None:
                manager.stop_scheduler()
            for service in (
                SERVICE_SAVE_GOLDEN_MAP,
                SERVICE_REVERT_GOLDEN_MAP,
                SERVICE_MATCH,
                SERVICE_CLEAN_ZONES,
                SERVICE_CLEAN_ROOMS,
                SERVICE_SET_ZONES,
                SERVICE_SET_ROOMS,
                SERVICE_UPSERT_ROOM,
                SERVICE_RENAME_ROOM,
                SERVICE_REMOVE_ROOM,
                SERVICE_START_POST_MAP_WORKFLOW,
                SERVICE_NAVIGATE_TO_ROOM,
                SERVICE_NAVIGATE_TO_POINT,
                SERVICE_CANCEL_NAVIGATION,
                SERVICE_SCAN_UNTIL_MATCHABLE,
                SERVICE_RETURN_TO_DOCK,
                SERVICE_PAUSE_ACTION,
                SERVICE_RESUME_ACTION,
                SERVICE_UPSERT_MISSION,
                SERVICE_DELETE_MISSION,
                SERVICE_START_MISSION,
                SERVICE_CANCEL_MISSION,
            ):
                hass.services.async_remove(DOMAIN, service)
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _get_coordinator(hass: HomeAssistant, entry_id: str | None) -> MapMatcherCoordinator:
    entries: dict[str, MapMatcherCoordinator] = hass.data.get(DOMAIN, {})
    if not entries:
        raise HomeAssistantError("RobotsSecondBrain is not configured")
    if entry_id:
        if entry_id not in entries:
            raise HomeAssistantError(f"Unknown config entry: {entry_id}")
        return entries[entry_id]
    if len(entries) == 1:
        return next(iter(entries.values()))
    raise HomeAssistantError("Multiple instances configured; pass config_entry_id")


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_MATCH):
        return

    entry_id_schema = vol.Schema({vol.Optional("config_entry_id"): cv.string})

    async def _handle_save_golden(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            await coordinator.async_save_golden_map(
                keep_rooms=bool(call.data.get("keep_rooms", True))
            )
        except ValetudoApiError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_revert_golden(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            await coordinator.async_revert_golden_map()
        except ValetudoApiError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_match(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            await coordinator.async_match()
        except ValetudoApiError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_clean_rooms(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            names = call.data.get("rooms") or call.data.get("zones")
            if not names:
                names = [room.name for room in coordinator.rooms]
            await _missions().async_start_room_clean(
                entry_id=coordinator.entry.entry_id,
                room_ids=[str(name) for name in names],
            )
        except (ValetudoApiError, ValueError) as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_navigate(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            await coordinator.async_navigate_to_room(
                call.data["room"], user_command=True
            )
        except ValetudoApiError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_navigate_point(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            await coordinator.async_navigate_to_point(
                call.data["x_cm"],
                call.data["y_cm"],
                frame=call.data.get("frame", "golden"),
            )
        except ValetudoApiError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_cancel_nav(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        await coordinator.async_cancel_navigation()

    async def _handle_return_to_dock(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            await coordinator.async_return_to_dock()
        except ValetudoApiError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_pause_action(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            await coordinator.async_pause_action()
        except ValetudoApiError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_resume_action(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            await coordinator.async_resume_action()
        except ValetudoApiError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_set_rooms(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        rooms = call.data.get("rooms") or call.data.get("zones")
        await coordinator.async_set_rooms(rooms)

    async def _handle_upsert_room(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        room = {k: v for k, v in call.data.items() if k != "config_entry_id"}
        try:
            await coordinator.async_upsert_room(room)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_rename_room(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            await coordinator.async_rename_room(
                call.data["old_name"],
                new_name=call.data.get("new_name"),
                new_label=call.data.get("new_label"),
            )
        except (ValetudoApiError, ValueError) as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_remove_room(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            await coordinator.async_remove_room(call.data["name"])
        except ValetudoApiError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_start_post_map(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        await coordinator.async_start_post_map_workflow()

    async def _handle_scan_until_matchable(call: ServiceCall) -> None:
        coordinator = _get_coordinator(hass, call.data.get("config_entry_id"))
        try:
            await coordinator.async_scan_until_matchable(
                max_seconds=call.data.get("max_seconds"),
                min_confidence=call.data.get("min_confidence"),
            )
        except ValetudoApiError as err:
            raise HomeAssistantError(str(err)) from err
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    hass.services.async_register(
        DOMAIN,
        SERVICE_SAVE_GOLDEN_MAP,
        _handle_save_golden,
        schema=vol.Schema(
            {
                vol.Optional("config_entry_id"): cv.string,
                vol.Optional("keep_rooms", default=True): cv.boolean,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REVERT_GOLDEN_MAP,
        _handle_revert_golden,
        schema=entry_id_schema,
    )
    hass.services.async_register(DOMAIN, SERVICE_MATCH, _handle_match, schema=entry_id_schema)
    clean_schema = vol.Schema(
        {
            vol.Optional("config_entry_id"): cv.string,
            vol.Optional("rooms"): vol.All(cv.ensure_list, [cv.string]),
            vol.Optional("zones"): vol.All(cv.ensure_list, [cv.string]),
            vol.Optional("navigate", default=True): cv.boolean,
        }
    )
    hass.services.async_register(DOMAIN, SERVICE_CLEAN_ROOMS, _handle_clean_rooms, schema=clean_schema)
    hass.services.async_register(DOMAIN, SERVICE_CLEAN_ZONES, _handle_clean_rooms, schema=clean_schema)
    hass.services.async_register(
        DOMAIN,
        SERVICE_NAVIGATE_TO_ROOM,
        _handle_navigate,
        schema=vol.Schema(
            {
                vol.Optional("config_entry_id"): cv.string,
                vol.Required("room"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_NAVIGATE_TO_POINT,
        _handle_navigate_point,
        schema=vol.Schema(
            {
                vol.Optional("config_entry_id"): cv.string,
                vol.Required("x_cm"): vol.Coerce(float),
                vol.Required("y_cm"): vol.Coerce(float),
                vol.Optional("frame", default="golden"): vol.In(["golden", "live"]),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CANCEL_NAVIGATION,
        _handle_cancel_nav,
        schema=entry_id_schema,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_RETURN_TO_DOCK,
        _handle_return_to_dock,
        schema=entry_id_schema,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PAUSE_ACTION,
        _handle_pause_action,
        schema=entry_id_schema,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_RESUME_ACTION,
        _handle_resume_action,
        schema=entry_id_schema,
    )

    set_schema = vol.All(
        vol.Schema(
            {
                vol.Optional("config_entry_id"): cv.string,
                vol.Exclusive("rooms", "rooms_or_zones"): vol.All(
                    cv.ensure_list, [ROOM_SCHEMA]
                ),
                vol.Exclusive("zones", "rooms_or_zones"): vol.All(
                    cv.ensure_list, [ROOM_SCHEMA]
                ),
            }
        ),
        cv.has_at_least_one_key("rooms", "zones"),
    )
    hass.services.async_register(DOMAIN, SERVICE_SET_ROOMS, _handle_set_rooms, schema=set_schema)
    hass.services.async_register(DOMAIN, SERVICE_SET_ZONES, _handle_set_rooms, schema=set_schema)

    upsert_schema = vol.All(
        vol.Schema(
            {
                vol.Optional("config_entry_id"): cv.string,
                vol.Required("name"): cv.string,
                vol.Optional("label"): cv.string,
                vol.Optional("polygon"): POLYGON_SCHEMA,
                vol.Optional("rectangle"): RECT_SCHEMA,
                vol.Optional("rectangles"): vol.All(
                    cv.ensure_list, [RECT_SCHEMA], vol.Length(min=1)
                ),
                vol.Optional("iterations", default=1): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=3)
                ),
                vol.Optional("cover_mode", default="bounding_box"): vol.In(
                    ["bounding_box", "grid"]
                ),
                vol.Optional("slack_cm", default=50): vol.All(
                    vol.Coerce(float), vol.Range(min=0, max=50)
                ),
                vol.Optional("snap_cm", default=25): vol.All(
                    vol.Coerce(float), vol.Range(min=0, max=50)
                ),
                vol.Optional("grid_cm", default=50): vol.All(
                    vol.Coerce(float), vol.Range(min=10, max=500)
                ),
                vol.Optional("forbidden", default=False): cv.boolean,
            }
        ),
        cv.has_at_least_one_key("polygon", "rectangle", "rectangles"),
    )
    hass.services.async_register(DOMAIN, SERVICE_UPSERT_ROOM, _handle_upsert_room, schema=upsert_schema)
    hass.services.async_register(
        DOMAIN,
        SERVICE_RENAME_ROOM,
        _handle_rename_room,
        schema=vol.All(
            vol.Schema(
                {
                    vol.Optional("config_entry_id"): cv.string,
                    vol.Required("old_name"): cv.string,
                    vol.Optional("new_name"): cv.string,
                    vol.Optional("new_label"): cv.string,
                }
            ),
            cv.has_at_least_one_key("new_name", "new_label"),
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_ROOM,
        _handle_remove_room,
        schema=vol.Schema(
            {
                vol.Optional("config_entry_id"): cv.string,
                vol.Required("name"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_START_POST_MAP_WORKFLOW,
        _handle_start_post_map,
        schema=entry_id_schema,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SCAN_UNTIL_MATCHABLE,
        _handle_scan_until_matchable,
        schema=vol.Schema(
            {
                vol.Optional("config_entry_id"): cv.string,
                vol.Optional("max_seconds"): vol.All(
                    vol.Coerce(float), vol.Range(min=0.1, max=600)
                ),
                vol.Optional("min_confidence"): vol.All(
                    vol.Coerce(float), vol.Range(min=0.0, max=1.0)
                ),
            }
        ),
    )

    def _missions() -> MissionManager:
        manager = hass.data.get(DATA_MISSIONS)
        if manager is None:
            raise HomeAssistantError("Mission manager is not ready")
        return manager

    async def _handle_upsert_mission(call: ServiceCall) -> None:
        try:
            await _missions().async_upsert_mission(dict(call.data))
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_delete_mission(call: ServiceCall) -> None:
        try:
            await _missions().async_delete_mission(call.data["mission_id"])
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_start_mission(call: ServiceCall) -> None:
        try:
            await _missions().async_start_mission(call.data["mission_id"])
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_cancel_mission(call: ServiceCall) -> None:
        try:
            await _missions().async_cancel_mission(call.data["mission_id"])
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    schedule_schema = vol.Any(
        None,
        {
            vol.Optional(day): vol.Any(None, cv.string)
            for day in WEEKDAYS
        },
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_UPSERT_MISSION,
        _handle_upsert_mission,
        schema=vol.Schema(
            {
                vol.Optional("id"): cv.string,
                vol.Required("name"): cv.string,
                vol.Required("room_ids"): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional("primary_entry_id"): cv.string,
                vol.Optional("suction_level"): vol.In(SUCTION_LEVELS),
                vol.Optional("schedule"): schedule_schema,
                vol.Optional("skip_holidays", default=False): cv.boolean,
                vol.Optional("holiday_calendar_entity"): cv.entity_id,
                vol.Optional("start_now", default=True): cv.boolean,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DELETE_MISSION,
        _handle_delete_mission,
        schema=vol.Schema({vol.Required("mission_id"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_START_MISSION,
        _handle_start_mission,
        schema=vol.Schema({vol.Required("mission_id"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CANCEL_MISSION,
        _handle_cancel_mission,
        schema=vol.Schema({vol.Required("mission_id"): cv.string}),
    )
