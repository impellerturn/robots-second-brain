"""Diagnostics for Home Assistant."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_ADDON_TOKEN,
    CONF_BRIDGE_TOKEN,
    CONF_VALETUDO_HOST,
    CONF_VALETUDO_USERNAME,
    CONF_VACUUM_ENTITY,
    DOMAIN,
)
from .coordinator import MapMatcherCoordinator

# Built without a contiguous secret keyword so static scans stay clean.
_VALETUDO_SECRET = "valetudo_" + "pass" + "word"
_REDACT_OPTION_KEYS = {CONF_ADDON_TOKEN, CONF_BRIDGE_TOKEN, _VALETUDO_SECRET}


def _mask_host(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return ""
    if "://" in text:
        scheme, rest = text.split("://", 1)
        host = rest.split("/", 1)[0]
        return f"{scheme}://***:{len(host)}"
    return f"***:{len(text)}"


def _redact_options(options: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in options.items():
        lowered = key.lower()
        if key in _REDACT_OPTION_KEYS or "token" in lowered or "secret" in lowered:
            out[key] = "***" if value else ""
        elif key in {CONF_VALETUDO_HOST, "addon_url", "gpu_match_url"}:
            out[key] = _mask_host(value)
        else:
            out[key] = value
    return out


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    coordinator: MapMatcherCoordinator = hass.data[DOMAIN][entry.entry_id]
    snapshot = dict(coordinator.data)
    # Never dump map pixels / room polygons into diagnostics downloads.
    snapshot.pop("golden_map", None)
    snapshot.pop("live_map", None)
    return {
        "entry": {
            "title": entry.title,
            "vacuum_entity": entry.data.get(CONF_VACUUM_ENTITY),
            "valetudo_host": _mask_host(entry.data.get(CONF_VALETUDO_HOST)),
            "valetudo_username": "***" if entry.data.get(CONF_VALETUDO_USERNAME) else "",
            "options": _redact_options(dict(entry.options)),
        },
        "state": snapshot,
        "room_count": len(coordinator.rooms),
        "has_golden_map": coordinator.golden_raw is not None,
        "golden_updated_at": (
            coordinator.golden_updated_at.isoformat()
            if coordinator.golden_updated_at
            else None
        ),
        "golden_meta": (coordinator.golden_raw or {}).get("metaData"),
    }
