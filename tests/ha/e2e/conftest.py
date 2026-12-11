"""Shared helpers for local feature E2E journeys."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from tests.fakes import FakeValetudoApi
from robots_second_brain.const import DOMAIN
from robots_second_brain.zones import Room

BUERO = Room(
    name="buero",
    label="Office",
    polygon_cm=[[1800, 2100], [2100, 2100], [2100, 2400], [1800, 2400]],
    iterations=1,
)


@pytest.fixture
async def e2e_coord(hass, setup_integration, mock_valetudo_api: FakeValetudoApi, golden_raw):
    """Coordinator wired to FakeApi with fast navigation (no real network)."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    mock_valetudo_api.map_data = copy.deepcopy(golden_raw)
    mock_valetudo_api.robot_cm = (2547.0, 2563.0)
    mock_valetudo_api.state_value = "idle"
    coord._api = mock_valetudo_api
    coord.navigation._api = mock_valetudo_api
    coord.navigation.goto_settle_seconds = 0
    coord.navigation.poll_seconds = 0.01
    coord.navigation.waypoint_timeout = 5
    coord.navigation.goto_min_interval_s = 0
    coord.navigation.arrival_cm = 80

    async def _instant_idle(*, timeout: float = 1) -> None:
        mock_valetudo_api.state_value = "idle"

    coord._wait_until_idle = _instant_idle  # type: ignore[method-assign]
    return coord, mock_valetudo_api, entry


async def seed_golden(coord, api: FakeValetudoApi, golden_raw: dict[str, Any]):
    """F01 first-save baseline used by later features."""
    api.map_data = copy.deepcopy(golden_raw)
    api.robot_cm = (2547.0, 2563.0)
    transform = await coord.async_save_golden_map(keep_rooms=True)
    assert coord.golden_raw is not None
    return transform
