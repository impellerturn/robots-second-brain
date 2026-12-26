"""Fixtures for Home Assistant integration tests."""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import patch

import pytest

from robots_second_brain.const import (
    CONF_ADDON_TOKEN,
    CONF_ADDON_URL,
    CONF_BRIDGE_TOKEN,
    CONF_VALETUDO_HOST,
    CONF_VALETUDO_PASSWORD,
    CONF_VALETUDO_USERNAME,
    CONF_VACUUM_ENTITY,
    DOMAIN,
)
from tests.fakes import FakeValetudoApi
from tests.ha.fake_brain import FakeAddonClient

_API_PATCHES = (
    "robots_second_brain.coordinator.ValetudoApi",
    "robots_second_brain.config_flow.ValetudoApi",
)

# Walkable ends of the largest footprint-cleared blob on the synthetic map.
# The older point (2547, 2563) sits outside that map's floor.
HA_ROBOT_CM = (2690.0, 1935.0)
HA_NAV_GOAL_CM = (2780.0, 1940.0)


@pytest.fixture(autouse=True)
def fake_brain_client():
    """Replace the HTTP brain client. HA tests are not allowed to open sockets."""
    targets = (
        "custom_components.robots_second_brain.ha_setup.AddonClient",
        "robots_second_brain.ha_setup.AddonClient",
        "custom_components.robots_second_brain.config_flow.AddonClient",
        "robots_second_brain.config_flow.AddonClient",
    )
    patches = [patch(target, FakeAddonClient) for target in targets]
    for item in patches:
        item.start()
    try:
        yield
    finally:
        for item in patches:
            item.stop()


@pytest.fixture
def mock_valetudo_api(golden_raw: dict[str, Any]) -> FakeValetudoApi:
    api = FakeValetudoApi(copy.deepcopy(golden_raw))
    api.robot_cm = HA_ROBOT_CM
    return api


@pytest.fixture
def mock_config_entry_data() -> dict[str, Any]:
    return {
        CONF_VACUUM_ENTITY: "vacuum.test_robot",
        CONF_VALETUDO_HOST: "http://127.0.0.1:8080",
        CONF_VALETUDO_USERNAME: "valetudo",
        CONF_VALETUDO_PASSWORD: "secret-password",
        CONF_ADDON_URL: "http://127.0.0.1:8443",
        CONF_ADDON_TOKEN: "test-access-token",
        CONF_BRIDGE_TOKEN: "test-bridge-token",
    }


@pytest.fixture
def mock_config_entry(mock_config_entry_data):
    from pytest_homeassistant.common import MockConfigEntry

    return MockConfigEntry(
        domain=DOMAIN,
        title="RobotsSecondBrain",
        data=mock_config_entry_data,
        unique_id=f"{DOMAIN}_vacuum.test_robot",
        version=2,
    )


@pytest.fixture
async def setup_integration(hass, mock_config_entry, mock_valetudo_api: FakeValetudoApi):
    """Load one config entry with ValetudoApi patched to the fake."""
    mock_config_entry.add_to_hass(hass)
    with (
        patch(_API_PATCHES[0], return_value=mock_valetudo_api),
        patch(_API_PATCHES[1], return_value=mock_valetudo_api),
    ):
        assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()
        coord = hass.data[DOMAIN][mock_config_entry.entry_id]
        coord._api = mock_valetudo_api
        coord.navigation._api = mock_valetudo_api
        yield mock_config_entry
