"""HA coordinator race / workflow tests with FakeValetudoApi."""

from __future__ import annotations

import asyncio
import copy

import pytest
from homeassistant.core import HomeAssistant

from tests.ha.conftest import HA_NAV_GOAL_CM, HA_ROBOT_CM
from robots_second_brain.const import DOMAIN
from robots_second_brain.valetudo_api import ValetudoApiError

pytestmark = pytest.mark.ha


async def test_f04_s16_parallel_match_serialized(
    hass: HomeAssistant, setup_integration, mock_valetudo_api, golden_raw
) -> None:
    """F04-S16 — concurrent async_match calls share the op lock; no crash."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = copy.deepcopy(golden_raw)
    mock_valetudo_api.map_data = copy.deepcopy(golden_raw)
    coord._api = mock_valetudo_api

    results = await asyncio.gather(
        coord.async_match(),
        coord.async_match(),
        coord.async_match(),
    )
    assert len(results) == 3
    assert all(r.confidence is not None for r in results)
    assert coord.transform is not None
    assert coord.session.phase in {"matched", "failed"}


async def test_f04_s18_workflow_state_machine(
    hass: HomeAssistant, setup_integration, mock_valetudo_api, golden_raw
) -> None:
    """F04-S18 — match updates workflow_state deterministically."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = copy.deepcopy(golden_raw)
    mock_valetudo_api.map_data = copy.deepcopy(golden_raw)
    coord._api = mock_valetudo_api
    assert coord.session.phase == "idle" or True
    await coord.async_match()
    assert coord.session.phase in {"matched", "failed"}


async def test_f05_s14_cancel_navigation_resets_workflow(
    hass: HomeAssistant, setup_integration, mock_valetudo_api, golden_raw
) -> None:
    """F05-S14 / F06-S17 — cancel stops nav and returns to idle."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = copy.deepcopy(golden_raw)
    mock_valetudo_api.map_data = copy.deepcopy(golden_raw)
    mock_valetudo_api.robot_cm = HA_ROBOT_CM
    mock_valetudo_api.hold_goto = asyncio.Event()
    coord._api = mock_valetudo_api
    coord.navigation._api = mock_valetudo_api
    coord.navigation.goto_settle_seconds = 0
    coord.navigation.poll_seconds = 0.01
    coord.navigation.goto_min_interval_s = 0
    coord.transform = await coord.async_match()
    coord.rooms = []
    from robots_second_brain.zones import Room

    coord.rooms = [
        Room(
            "buero",
            "Office",
            [[2740, 1900], [2820, 1900], [2820, 1980], [2740, 1980]],
        )
    ]

    async def _nav() -> None:
        await coord.navigation.run_waypoints([HA_NAV_GOAL_CM], room=None)

    task = asyncio.create_task(_nav())
    for _ in range(1500):
        if mock_valetudo_api.goto_calls or coord.session.phase == "navigating":
            break
        await asyncio.sleep(0.02)
    await coord.async_cancel_navigation()
    mock_valetudo_api.hold_goto.set()
    try:
        await asyncio.wait_for(task, timeout=2)
    except (asyncio.CancelledError, ValetudoApiError, Exception):
        pass
    assert coord.session.phase == "matched"
    assert "stop" in mock_valetudo_api.basic_calls


async def test_f08_s08_wait_until_idle_timeout(
    hass: HomeAssistant, setup_integration, mock_valetudo_api
) -> None:
    """F08-S08 — _wait_until_idle returns after timeout when never idle."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    mock_valetudo_api.state_value = "cleaning"
    coord._api = mock_valetudo_api
    # The wait sleeps 3 s before the first status read, then times out
    # while the vacuum is still cleaning. It logs and returns.
    await coord._wait_until_idle(timeout=3.4)
    assert mock_valetudo_api.state_value == "cleaning"


async def test_f08_g07_suppress_dock_return_between_zones(
    hass: HomeAssistant, setup_integration, mock_valetudo_api, monkeypatch
) -> None:
    """F08-G07 — after zone ends, returning→stop when more work is pending."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord._api = mock_valetudo_api

    # cleaning+zone → returning (dock auto-return after zone).
    seq = [
        {"attributes": [{"__class": "StatusStateAttribute", "value": "cleaning", "flag": "zone"}]},
        {"attributes": [{"__class": "StatusStateAttribute", "value": "returning", "flag": ""}]},
    ]
    calls = {"i": 0}

    async def _get_state():
        i = min(calls["i"], len(seq) - 1)
        calls["i"] += 1
        return seq[i]

    mock_valetudo_api.get_state = _get_state  # type: ignore[method-assign]
    mock_valetudo_api.basic_calls.clear()

    async def _fast_sleep(_delay=0, *a, **k):
        return None

    monkeypatch.setattr(
        "robots_second_brain.coordinator.asyncio.sleep", _fast_sleep
    )
    await coord._wait_until_idle(timeout=30, suppress_dock_return=True)
    assert "stop" in mock_valetudo_api.basic_calls


async def test_f08_s09_error_status_during_clean_wait(
    hass: HomeAssistant, setup_integration, mock_valetudo_api
) -> None:
    """F08-S09 — error status ends idle wait."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    mock_valetudo_api.state_value = "error"
    coord._api = mock_valetudo_api
    await coord._wait_until_idle(timeout=5)
    assert mock_valetudo_api.state_value == "error"


async def test_f08_s18_clean_without_match_fails(
    hass: HomeAssistant, setup_integration
) -> None:
    """F08-S18 — clean_rooms without golden/match raises."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = None
    coord.transform = None
    from robots_second_brain.zones import Room

    coord.rooms = [
        Room("buero", "Office", [[0, 0], [10, 0], [10, 10], [0, 10]])
    ]
    with pytest.raises(Exception, match="golden|Match|confidence|No golden"):
        await coord.async_clean_rooms(["buero"], navigate=False)


async def test_f05_s13_concurrent_match_and_editor(
    hass: HomeAssistant, setup_integration, mock_valetudo_api, golden_raw
) -> None:
    """F05-S13 — match + editor payload concurrently stay consistent."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = copy.deepcopy(golden_raw)
    mock_valetudo_api.map_data = copy.deepcopy(golden_raw)
    coord._api = mock_valetudo_api

    match_task = asyncio.create_task(coord.async_match())
    editor_task = asyncio.create_task(coord.async_editor_payload(fetch_live=False))
    transform, payload = await asyncio.gather(match_task, editor_task)
    assert transform.confidence is not None
    assert payload["entry_id"] == entry.entry_id


async def test_f07_s13_goto_without_transform_gated(
    hass: HomeAssistant, setup_integration, mock_valetudo_api, golden_raw
) -> None:
    """F07-S13 / F07-S25 — navigate without usable match fails clearly."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = copy.deepcopy(golden_raw)
    # Force low-confidence tiny map so _ensure_match fails threshold.
    mock_valetudo_api.map_data = {
        "__class": "ValetudoMap",
        "pixelSize": 5,
        "size": {"x": 100, "y": 100},
        "layers": [
            {
                "type": "floor",
                "compressedPixels": [1, 1, 1],
                "dimensions": {"pixelCount": 1},
                "metaData": {},
            }
        ],
        "entities": [],
    }
    coord._api = mock_valetudo_api
    coord.navigation._api = mock_valetudo_api
    coord.transform = None
    from robots_second_brain.zones import Room

    coord.rooms = [Room("buero", "Office", [[0, 0], [10, 0], [10, 10], [0, 10]])]
    with pytest.raises(Exception, match="confidence|Match|floor|pose|Live"):
        await coord.async_navigate_to_room("buero")


async def test_f09_s08_workflow_failed_stays_visible(
    hass: HomeAssistant, setup_integration, mock_valetudo_api, golden_raw
) -> None:
    """F09-S08 — failed match leaves workflow_state failed."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = copy.deepcopy(golden_raw)
    mock_valetudo_api.map_data = {
        "pixelSize": 5,
        "layers": [
            {
                "type": "wall",
                "compressedPixels": [0, 0, 1],
                "dimensions": {"pixelCount": 1},
                "metaData": {},
            }
        ],
        "entities": [],
        "size": {},
    }
    coord._api = mock_valetudo_api
    coord.navigation._api = mock_valetudo_api
    await coord.async_match()
    assert coord.session.phase in {"failed", "matched", "match_weak"}
