"""Register the Lovelace card static assets."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

URL_BASE = f"/{DOMAIN}/static"
CARD_FILENAME = "robots-second-brain-card.js"
_DATA_KEY = f"{DOMAIN}_frontend_registered"


def _card_version() -> str:
    try:
        import json

        manifest = Path(__file__).parent / "manifest.json"
        return str(json.loads(manifest.read_text(encoding="utf-8")).get("version") or "0")
    except Exception:  # noqa: BLE001 — version is only a cache buster
        return "0"


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the card JS and load it on every Lovelace page (once)."""
    if hass.data.get(_DATA_KEY):
        return
    if hass.http is None:
        # Test harness / early boot without http — card registration is optional.
        _LOGGER.debug("Skipping frontend registration: hass.http is not available")
        return

    www = Path(__file__).parent / "www"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(URL_BASE, str(www), cache_headers=False)]
    )
    card_url = f"{URL_BASE}/{CARD_FILENAME}?v={_card_version()}"
    try:
        add_extra_js_url(hass, card_url)
    except Exception:  # noqa: BLE001 — frontend component may be absent in unit HA
        _LOGGER.debug("add_extra_js_url unavailable; static path still registered", exc_info=True)
    hass.data[_DATA_KEY] = True
    _LOGGER.debug("Registered frontend card at %s", card_url)
