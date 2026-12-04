"""Minimal HA harness smoke tests (F10 footing)."""

from __future__ import annotations

import pytest

from robots_second_brain.const import DOMAIN, SERVICE_MATCH, SERVICE_SCAN_UNTIL_MATCHABLE

pytestmark = pytest.mark.ha


async def test_entry_loads_and_registers_services(hass, setup_integration) -> None:
    from homeassistant.config_entries import ConfigEntryState

    entry = setup_integration
    assert entry.state is ConfigEntryState.LOADED
    assert hass.services.has_service(DOMAIN, SERVICE_MATCH)
    assert hass.services.has_service(DOMAIN, SERVICE_SCAN_UNTIL_MATCHABLE)
    assert entry.entry_id in hass.data.get(DOMAIN, {})


async def test_entry_unload_removes_coordinator(hass, setup_integration) -> None:
    entry = setup_integration
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.entry_id not in hass.data.get(DOMAIN, {})
