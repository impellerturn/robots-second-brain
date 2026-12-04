"""RobotsSecondBrain — Home Assistant custom integration.

Heavy HA imports live in ``ha_setup`` so pure modules stay unit-testable via
``import robots_second_brain.map_io`` without installing Home Assistant.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

__all__ = ["DOMAIN", "async_setup", "async_setup_entry", "async_unload_entry"]


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    from .ha_setup import async_setup as _async_setup

    return await _async_setup(hass, config)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    from .ha_setup import async_setup_entry as _async_setup_entry

    return await _async_setup_entry(hass, entry)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    from .ha_setup import async_unload_entry as _async_unload_entry

    return await _async_unload_entry(hass, entry)
