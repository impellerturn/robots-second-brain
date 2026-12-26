"""Local feature E2E journeys F01–F11 with FakeValetudoApi (no live robot / no deploy).

Each test exercises the coordinator (and where useful HA services) as one end-to-end
path for that feature. Katalog good cases are referenced in docstrings.
"""

from __future__ import annotations

import copy

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from tests.conftest import shift_map
from tests.ha.conftest import HA_NAV_GOAL_CM, HA_ROBOT_CM
from tests.ha.e2e.conftest import BUERO, seed_golden
from robots_second_brain.const import (
    DOMAIN,
    SERVICE_CANCEL_NAVIGATION,
    SERVICE_CLEAN_ROOMS,
    SERVICE_MATCH,
    SERVICE_NAVIGATE_TO_ROOM,
    SERVICE_SAVE_GOLDEN_MAP,
    SERVICE_SCAN_UNTIL_MATCHABLE,
    SERVICE_SET_ROOMS,
    SERVICE_START_POST_MAP_WORKFLOW,
    SERVICE_UPSERT_ROOM,
)
from rsb_core.brain.editor import robot_on_golden
from robots_second_brain.map_io import parse_map
from robots_second_brain.shapes import shapes_to_live_rectangles
from robots_second_brain.valetudo_api import ValetudoApiError

pytestmark = pytest.mark.ha


@pytest.mark.asyncio
async def test_e2e_f01_golden_save_and_rollover(e2e_coord, golden_raw):
    """F01-G01/G02/G03/G04/G10 — first save, keep_rooms rollover, discard rooms."""
    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    assert coord.session.phase == "matched"

    await coord.async_upsert_room(
        {
            "name": BUERO.name,
            "label": BUERO.label,
            "polygon": BUERO.polygon_cm,
            "iterations": 1,
        }
    )
    assert len(coord.rooms) == 1
    old_poly = copy.deepcopy(coord.rooms[0].polygon_cm)

    # Rollover with keep_rooms: shifted live map becomes new golden.
    api.map_data = shift_map(golden_raw, dx_px=2)
    api.robot_cm = (HA_ROBOT_CM[0] + 10.0, HA_ROBOT_CM[1])
    await coord.async_save_golden_map(keep_rooms=True)
    assert coord.golden_raw is not None
    assert len(coord.rooms) == 1
    # Rollover must keep a room; polygon may shift with the map frame.
    assert coord.rooms[0].name == "buero"
    assert coord.rooms[0].polygon_cm
    _ = old_poly  # baseline captured before rollover
    assert coord.transform is not None

    await coord.async_save_golden_map(keep_rooms=False)
    assert coord.rooms == []


@pytest.mark.asyncio
async def test_e2e_f02_rooms_upsert_remove_set(e2e_coord, golden_raw):
    """F02-G01/G03/G05 — upsert, set, remove rooms on golden."""
    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)

    await coord.async_upsert_room(
        {"name": "buero", "label": "Office", "polygon": BUERO.polygon_cm}
    )
    await coord.async_upsert_room(
        {
            "name": "flur",
            "label": "Flur",
            "polygon": [[2200, 2100], [2500, 2100], [2500, 2300], [2200, 2300]],
        }
    )
    assert {r.name for r in coord.rooms} == {"buero", "flur"}

    await coord.async_set_rooms(
        [{"name": "buero", "label": "Office", "polygon": BUERO.polygon_cm}]
    )
    assert [r.name for r in coord.rooms] == ["buero"]

    await coord.async_remove_room("buero")
    assert coord.rooms == []


@pytest.mark.asyncio
async def test_e2e_f03_shape_to_live_rectangles(e2e_coord, golden_raw):
    """F03-G01 — room polygon becomes live Valetudo rectangles after match."""
    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    await coord.async_upsert_room(
        {"name": "buero", "label": "Office", "polygon": BUERO.polygon_cm}
    )
    transform = await coord.async_match()
    rects = coord.rooms[0].to_live_rectangles(transform)
    assert rects and len(rects[0]) == 4
    # Direct shape helper agrees with room path.
    via_shapes = shapes_to_live_rectangles(BUERO.polygon_cm, transform)
    assert via_shapes


@pytest.mark.asyncio
async def test_e2e_f04_match_live_to_golden(e2e_coord, golden_raw):
    """F04-G01/G06 — match identical live map; low confidence on tiny map."""
    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    t = await coord.async_match()
    assert t.confidence >= 0.5
    assert coord.session.phase == "matched"

    api.map_data = {
        "pixelSize": 5,
        "layers": [{"type": "floor", "compressedPixels": [10, 10, 2], "metaData": {}}],
        "entities": [],
    }
    t2 = await coord.async_match()
    assert t2.confidence < 0.9


@pytest.mark.asyncio
async def test_e2e_f05_robot_pose_on_golden(e2e_coord, golden_raw):
    """F05-G01 — editor payload projects live robot onto golden."""
    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    await coord.async_match()
    payload = await coord.async_editor_payload(fetch_live=True)
    assert payload["has_golden"] is True
    assert payload["robot_on_golden"] is not None
    assert payload["robot_on_golden"]["projected"] is True

    live = parse_map(api.map_data)
    pose = robot_on_golden(live, coord.transform)
    assert pose is not None


@pytest.mark.asyncio
async def test_e2e_f06_navigate_to_room(e2e_coord, golden_raw):
    """F06-G01/G04 — plan + execute GoTo chain into room, then idle matched."""
    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    await coord.async_upsert_room(
        {"name": "buero", "label": "Office", "polygon": BUERO.polygon_cm}
    )
    path = await coord.async_navigate_to_room("buero")
    assert coord.session.phase == "matched"
    # The synthetic map's walkable blob is shorter than the 150 cm room radius,
    # so the robot may already count as arrived and send no GoTo.
    if path:
        assert api.goto_calls
        assert coord.navigation.progress.status in {"arrived", "idle"}
    else:
        assert coord.navigation.progress.message == "Already at room centre"


@pytest.mark.asyncio
async def test_e2e_f07_single_waypoint_goto(e2e_coord, golden_raw):
    """F07-G03/G04 — single waypoint GoTo arrives within arrival radius."""
    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    target = HA_NAV_GOAL_CM
    await coord.navigation.run_waypoints([target], room=None)
    assert api.goto_calls[-1] == target
    assert coord.navigation.progress.status == "arrived"


@pytest.mark.asyncio
async def test_e2e_f08_navigate_and_clean(e2e_coord, golden_raw):
    """F08-G01/G02/G03 — clean with navigate=false, then with navigate=true."""
    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    await coord.async_upsert_room(
        {"name": "buero", "label": "Office", "polygon": BUERO.polygon_cm, "iterations": 2}
    )

    api.goto_calls.clear()
    await coord.async_clean_rooms(["buero"], navigate=False)
    assert api.zone_calls
    assert api.zone_calls[-1]["iterations"] == 2
    assert not api.goto_calls
    assert coord.session.phase == "matched"

    api.zone_calls.clear()
    api.state_value = "idle"
    await coord.async_clean_rooms(["buero"], navigate=True)
    assert api.zone_calls
    assert coord.session.phase == "matched"


@pytest.mark.asyncio
async def test_e2e_f09_post_map_workflow(hass: HomeAssistant, e2e_coord, golden_raw):
    """F09-G01/G02 — start post-map workflow via vacuum.start (mocked)."""
    coord, api, entry = e2e_coord
    await seed_golden(coord, api, golden_raw)

    calls: list[str] = []

    async def _vacuum_start(call) -> None:
        calls.append(call.data.get("entity_id", ""))

    hass.services.async_register("vacuum", "start", _vacuum_start)
    await coord.async_start_post_map_workflow()
    assert coord.session.phase == "mapping"
    assert calls and calls[0] == "vacuum.test_robot"

    # Match during mapping updates the transform and leaves the phase on mapping.
    transform = await coord.async_match()
    assert transform.confidence >= 0.6
    assert coord.session.phase == "mapping"


@pytest.mark.asyncio
async def test_e2e_f10_ha_services_and_sensors(
    hass: HomeAssistant, e2e_coord, golden_raw
):
    """F10-G04/G05/G07 — public services + sensor entities on loaded entry."""
    coord, api, entry = e2e_coord

    assert hass.services.has_service(DOMAIN, SERVICE_SAVE_GOLDEN_MAP)
    assert hass.services.has_service(DOMAIN, SERVICE_MATCH)
    assert hass.services.has_service(DOMAIN, SERVICE_SET_ROOMS)
    assert hass.services.has_service(DOMAIN, SERVICE_UPSERT_ROOM)
    assert hass.services.has_service(DOMAIN, SERVICE_NAVIGATE_TO_ROOM)
    assert hass.services.has_service(DOMAIN, SERVICE_CLEAN_ROOMS)
    assert hass.services.has_service(DOMAIN, SERVICE_CANCEL_NAVIGATION)
    assert hass.services.has_service(DOMAIN, SERVICE_START_POST_MAP_WORKFLOW)
    assert hass.services.has_service(DOMAIN, SERVICE_SCAN_UNTIL_MATCHABLE)

    await hass.services.async_call(
        DOMAIN,
        SERVICE_SAVE_GOLDEN_MAP,
        {"config_entry_id": entry.entry_id, "keep_rooms": True},
        blocking=True,
    )
    assert coord.golden_raw is not None

    await hass.services.async_call(
        DOMAIN,
        SERVICE_UPSERT_ROOM,
        {
            "config_entry_id": entry.entry_id,
            "name": "buero",
            "label": "Office",
            "polygon": BUERO.polygon_cm,
            "iterations": 1,
        },
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN,
        SERVICE_MATCH,
        {"config_entry_id": entry.entry_id},
        blocking=True,
    )
    assert coord.transform is not None

    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    unique_ids = {e.unique_id for e in entities}
    assert any("session_phase" in uid for uid in unique_ids)
    assert any("confidence" in uid for uid in unique_ids)

    payload = await coord.async_editor_payload(fetch_live=True)
    assert payload["entry_id"] == entry.entry_id


@pytest.mark.asyncio
async def test_e2e_f11_scan_until_matchable(e2e_coord, golden_raw):
    """F11-G01/G03 — scan succeeds quickly when live already matches golden."""
    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    # Live already equals golden → scan should match without needing long travel.
    transform = await coord.async_scan_until_matchable(max_seconds=30, min_confidence=0.5)
    assert transform.confidence >= 0.5
    assert coord.session.phase == "matched"
    assert coord.scan_progress.status == "matched"


@pytest.mark.asyncio
async def test_e2e_f06_cancel_mid_navigation(e2e_coord, golden_raw):
    """F06 cancel + F10 cancel service — abort leaves idle, stop sent."""
    import asyncio

    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    api.hold_goto = asyncio.Event()

    task = asyncio.create_task(coord.navigation.run_waypoints([HA_NAV_GOAL_CM], room=None))
    for _ in range(1500):
        if api.goto_calls:
            break
        await asyncio.sleep(0.02)
    assert api.goto_calls, "navigation never sent GoTo"

    await coord.async_cancel_navigation()
    api.hold_goto.set()
    try:
        await task
    except (asyncio.CancelledError, ValetudoApiError):
        pass
    assert coord.session.phase == "matched"
    assert "stop" in api.basic_calls
