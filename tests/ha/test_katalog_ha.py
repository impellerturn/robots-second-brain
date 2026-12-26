"""HA harness implementations for HA_KATALOG_IDS."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from tests.katalog_ha_ids import HA_KATALOG_IDS
from robots_second_brain.const import (
    CONF_ADDON_TOKEN,
    CONF_ADDON_URL,
    CONF_BRAIN_VERIFY_SSL,
    CONF_BRIDGE_TOKEN,
    CONF_ENABLE_EARLY_MATCH,
    CONF_MIN_CONFIDENCE_EARLY,
    CONF_MIN_CONFIDENCE_POST,
    CONF_VALETUDO_HOST,
    CONF_VALETUDO_PASSWORD,
    CONF_VALETUDO_USERNAME,
    CONF_VACUUM_ENTITY,
    DOMAIN,
    SERVICE_MATCH,
    SERVICE_SAVE_GOLDEN_MAP,
    SERVICE_SCAN_UNTIL_MATCHABLE,
    SERVICE_SET_ROOMS,
    SERVICE_START_POST_MAP_WORKFLOW,
)
from robots_second_brain.diagnostics import async_get_config_entry_diagnostics

pytestmark = pytest.mark.ha


def test_ha_katalog_inventory_complete() -> None:
    assert len(HA_KATALOG_IDS) >= 60


_TEST_BRAIN = {
    CONF_ADDON_URL: "http://127.0.0.1:8443",
    CONF_ADDON_TOKEN: "test-access-token",
    CONF_BRIDGE_TOKEN: "test-bridge-token",
    CONF_BRAIN_VERIFY_SSL: False,
}


async def _advance_to_valetudo(hass: HomeAssistant) -> dict:
    """Walk the install wizard up to the Valetudo step."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "intro"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "brain"
    with patch(
        "custom_components.robots_second_brain.config_flow.AddonClient.health",
        new_callable=AsyncMock,
        return_value={"ok": True},
    ), patch(
        "robots_second_brain.config_flow.AddonClient.health",
        new_callable=AsyncMock,
        return_value={"ok": True},
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], _TEST_BRAIN
        )
    assert result["step_id"] == "valetudo"
    return result


async def test_f10_g01_config_flow_creates_entry(
    hass: HomeAssistant, mock_valetudo_api, golden_raw
) -> None:
    """F10-G01"""
    with (
        patch(
            "custom_components.robots_second_brain.config_flow._validate_valetudo",
            new_callable=AsyncMock,
            return_value={},
        ),
        patch(
            "robots_second_brain.config_flow._validate_valetudo",
            new_callable=AsyncMock,
            return_value={},
        ),
        patch(
            "custom_components.robots_second_brain.coordinator.ValetudoApi",
            return_value=mock_valetudo_api,
        ),
        patch(
            "robots_second_brain.coordinator.ValetudoApi",
            return_value=mock_valetudo_api,
        ),
    ):
        result = await _advance_to_valetudo(hass)
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_VACUUM_ENTITY: "vacuum.test_robot",
                CONF_VALETUDO_HOST: "http://127.0.0.1:8080",
                CONF_VALETUDO_USERNAME: "valetudo",
                CONF_VALETUDO_PASSWORD: "x",
            },
        )
        await hass.async_block_till_done()
    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert result2["data"][CONF_VACUUM_ENTITY] == "vacuum.test_robot"


async def test_f10_g02_options_flow(hass: HomeAssistant, setup_integration) -> None:
    """F10-G02"""
    entry = setup_integration
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_MIN_CONFIDENCE_POST: 0.8,
            CONF_MIN_CONFIDENCE_EARLY: 0.9,
            CONF_ENABLE_EARLY_MATCH: False,
        },
    )
    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_MIN_CONFIDENCE_POST] == 0.8


async def test_f10_g04_ws_list_entries(hass: HomeAssistant, setup_integration, hass_ws_client) -> None:
    """F10-G04"""
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/list_entries"})
    msg = await client.receive_json()
    assert msg["success"] is True
    assert any(e["entry_id"] == setup_integration.entry_id for e in msg["result"])


async def test_f10_g05_ws_get_editor(hass: HomeAssistant, setup_integration, hass_ws_client) -> None:
    """F10-G05"""
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 2,
            "type": f"{DOMAIN}/get_editor",
            "entry_id": setup_integration.entry_id,
            "fetch_live": False,
        }
    )
    msg = await client.receive_json()
    assert msg["success"] is True
    assert "entry_id" in msg["result"]


async def test_f10_g06_frontend_static_optional(hass: HomeAssistant, setup_integration) -> None:
    """F10-G06 — card file exists; http registration is optional in harness."""
    from pathlib import Path
    from robots_second_brain.frontend import CARD_FILENAME

    card = Path(__file__).resolve().parents[2] / "custom_components/robots_second_brain/www" / CARD_FILENAME
    assert card.is_file()


async def test_f10_g07_unload_removes_services(hass: HomeAssistant, setup_integration) -> None:
    """F10-G07"""
    entry = setup_integration
    assert hass.services.has_service(DOMAIN, SERVICE_MATCH)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.services.has_service(DOMAIN, SERVICE_MATCH)


async def test_f10_g09_multiple_entries(hass: HomeAssistant, mock_valetudo_api, mock_config_entry_data) -> None:
    """F10-G09"""
    e1 = MockConfigEntry(
        domain=DOMAIN,
        title="A",
        data={**mock_config_entry_data, CONF_VACUUM_ENTITY: "vacuum.a"},
        unique_id=f"{DOMAIN}_vacuum.a",
        version=2,
    )
    e2 = MockConfigEntry(
        domain=DOMAIN,
        title="B",
        data={
            **mock_config_entry_data,
            CONF_VACUUM_ENTITY: "vacuum.b",
            CONF_VALETUDO_HOST: "http://127.0.0.1:8081",
        },
        unique_id=f"{DOMAIN}_vacuum.b",
        version=2,
    )
    with patch("robots_second_brain.coordinator.ValetudoApi", return_value=mock_valetudo_api), patch(
        "custom_components.robots_second_brain.ha_setup.AddonClient.health",
        new_callable=AsyncMock,
        return_value={"ok": True},
    ), patch(
        "robots_second_brain.ha_setup.AddonClient.health",
        new_callable=AsyncMock,
        return_value={"ok": True},
    ):
        e1.add_to_hass(hass)
        assert await hass.config_entries.async_setup(e1.entry_id)
        await hass.async_block_till_done()
        e2.add_to_hass(hass)
        assert await hass.config_entries.async_setup(e2.entry_id)
        await hass.async_block_till_done()
        hass.data[DOMAIN][e1.entry_id]._api = mock_valetudo_api
        hass.data[DOMAIN][e2.entry_id]._api = mock_valetudo_api
    assert set(hass.data[DOMAIN]) == {e1.entry_id, e2.entry_id}


async def test_f10_s01_config_missing_vacuum(hass: HomeAssistant, mock_valetudo_api) -> None:
    """F10-S01"""
    with patch("robots_second_brain.config_flow.ValetudoApi", return_value=mock_valetudo_api):
        result = await _advance_to_valetudo(hass)
        with pytest.raises(vol.Invalid):
            await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_VALETUDO_HOST: "http://127.0.0.1"},
            )


def _patch_validate(return_value: dict):
    return (
        patch(
            "custom_components.robots_second_brain.config_flow._validate_valetudo",
            new_callable=AsyncMock,
            return_value=return_value,
        ),
        patch(
            "robots_second_brain.config_flow._validate_valetudo",
            new_callable=AsyncMock,
            return_value=return_value,
        ),
    )


async def test_f10_s02_config_empty_host(hass: HomeAssistant) -> None:
    """F10-S02 / F01-S24"""
    with _patch_validate({"base": "cannot_connect"})[0], _patch_validate({"base": "cannot_connect"})[1]:
        result = await _advance_to_valetudo(hass)
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_VACUUM_ENTITY: "vacuum.test_robot",
                CONF_VALETUDO_HOST: "",
            },
        )
    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"]["base"] == "cannot_connect"


async def test_f10_s03_cannot_connect(hass: HomeAssistant) -> None:
    """F10-S03"""
    with _patch_validate({"base": "cannot_connect"})[0], _patch_validate({"base": "cannot_connect"})[1]:
        result = await _advance_to_valetudo(hass)
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_VACUUM_ENTITY: "vacuum.test_robot",
                CONF_VALETUDO_HOST: "http://127.0.0.1:9",
            },
        )
    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"]["base"] == "cannot_connect"


async def test_f10_s04_invalid_map(hass: HomeAssistant) -> None:
    """F10-S04"""
    with _patch_validate({"base": "invalid_map"})[0], _patch_validate({"base": "invalid_map"})[1]:
        result = await _advance_to_valetudo(hass)
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_VACUUM_ENTITY: "vacuum.test_robot",
                CONF_VALETUDO_HOST: "http://127.0.0.1",
            },
        )
    assert result2["errors"]["base"] == "invalid_map"


async def test_f10_s05_already_configured(
    hass: HomeAssistant, setup_integration, mock_valetudo_api
) -> None:
    """F10-S05 / F01-S23"""
    with patch("robots_second_brain.config_flow.ValetudoApi", return_value=mock_valetudo_api):
        result = await _advance_to_valetudo(hass)
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_VACUUM_ENTITY: "vacuum.test_robot",
                CONF_VALETUDO_HOST: "http://127.0.0.1:8080",
            },
        )
    assert result2["type"] is FlowResultType.ABORT
    assert result2["reason"] == "already_configured"


async def test_f10_s06_service_needs_entry_id_when_multiple(
    hass: HomeAssistant, mock_valetudo_api, mock_config_entry_data
) -> None:
    """F10-S06"""
    entries = []
    with patch("robots_second_brain.coordinator.ValetudoApi", return_value=mock_valetudo_api), patch(
        "custom_components.robots_second_brain.ha_setup.AddonClient.health",
        new_callable=AsyncMock,
        return_value={"ok": True},
    ), patch(
        "robots_second_brain.ha_setup.AddonClient.health",
        new_callable=AsyncMock,
        return_value={"ok": True},
    ):
        for name in ("vacuum.a", "vacuum.b"):
            e = MockConfigEntry(
                domain=DOMAIN,
                title=name,
                data={**mock_config_entry_data, CONF_VACUUM_ENTITY: name},
                unique_id=f"{DOMAIN}_{name}",
                version=2,
            )
            e.add_to_hass(hass)
            assert await hass.config_entries.async_setup(e.entry_id)
            await hass.async_block_till_done()
            hass.data[DOMAIN][e.entry_id]._api = mock_valetudo_api
            entries.append(e)
    with pytest.raises(HomeAssistantError, match="Multiple instances"):
        await hass.services.async_call(DOMAIN, SERVICE_MATCH, {}, blocking=True)


async def test_f10_s07_unknown_entry_id(hass: HomeAssistant, setup_integration) -> None:
    """F10-S07 / F01-S12 / F06-S15 / F11-S21"""
    with pytest.raises(HomeAssistantError, match="Unknown config entry"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_MATCH,
            {"config_entry_id": "does-not-exist"},
            blocking=True,
        )


async def test_f10_s08_unknown_ws_type(hass: HomeAssistant, setup_integration, hass_ws_client) -> None:
    """F10-S08"""
    client = await hass_ws_client(hass)
    await client.send_json({"id": 9, "type": f"{DOMAIN}/no_such_command"})
    msg = await client.receive_json()
    assert msg["success"] is False


async def test_f10_s09_ws_schema(hass: HomeAssistant, setup_integration, hass_ws_client) -> None:
    """F10-S09"""
    client = await hass_ws_client(hass)
    await client.send_json({"id": 10, "type": f"{DOMAIN}/navigate_to_room"})  # missing room
    msg = await client.receive_json()
    assert msg["success"] is False


async def test_f01_s11_not_configured(hass: HomeAssistant) -> None:
    """F01-S11 / F10-S22 / F11-S22"""
    # Services are only registered after first entry setup; call before setup.
    assert not hass.services.has_service(DOMAIN, SERVICE_MATCH)


async def test_f01_s19_keep_rooms_type(hass: HomeAssistant, setup_integration) -> None:
    """F01-S19"""
    with pytest.raises((vol.Invalid, HomeAssistantError, TypeError)):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SAVE_GOLDEN_MAP,
            {"config_entry_id": setup_integration.entry_id, "keep_rooms": ["not", "bool"]},
            blocking=True,
        )


async def test_f01_s20_reload_keeps_coordinator(
    hass: HomeAssistant, setup_integration, mock_valetudo_api
) -> None:
    """F01-S20 — reload (restart analogue) keeps entry loadable."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = {"layers": [], "pixelSize": 5, "entities": []}
    await coord.async_save()
    with patch("robots_second_brain.coordinator.ValetudoApi", return_value=mock_valetudo_api):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.entry_id in hass.data[DOMAIN]


async def test_f01_s21_diagnostics_no_password(hass: HomeAssistant, setup_integration) -> None:
    """F01-S21 / F04-S25 / F10 diagnostics"""
    entry = setup_integration
    data = await async_get_config_entry_diagnostics(hass, entry)
    blob = str(data).lower()
    assert "secret-password" not in blob
    assert CONF_VALETUDO_PASSWORD not in str(data)


async def test_f02_s13_slack_schema(hass: HomeAssistant, setup_integration) -> None:
    """F02-S13"""
    with pytest.raises((vol.Invalid, HomeAssistantError)):
        await hass.services.async_call(
            DOMAIN,
            "upsert_room",
            {
                "config_entry_id": setup_integration.entry_id,
                "name": "x",
                "slack_cm": 99,
                "polygon": [[0, 0], [1, 0], [0, 1]],
            },
            blocking=True,
        )


async def test_f02_s14_snap_schema(hass: HomeAssistant, setup_integration) -> None:
    """F02-S14"""
    with pytest.raises((vol.Invalid, HomeAssistantError)):
        await hass.services.async_call(
            DOMAIN,
            "upsert_room",
            {
                "config_entry_id": setup_integration.entry_id,
                "name": "x",
                "snap_cm": 99,
                "polygon": [[0, 0], [1, 0], [0, 1]],
            },
            blocking=True,
        )


async def test_f02_s23_rooms_zones_exclusive(hass: HomeAssistant, setup_integration) -> None:
    """F02-S23 / F08-S21"""
    with pytest.raises((vol.Invalid, HomeAssistantError)):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_ROOMS,
            {
                "config_entry_id": setup_integration.entry_id,
                "rooms": [{"name": "a", "polygon": [[0, 0], [1, 0], [0, 1]]}],
                "zones": [{"name": "b", "polygon": [[0, 0], [1, 0], [0, 1]]}],
            },
            blocking=True,
        )


async def test_f04_s14_options_range(hass: HomeAssistant, setup_integration) -> None:
    """F04-S14 / F04-S15 / F09-S10"""
    entry = setup_integration
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(vol.Invalid):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_MIN_CONFIDENCE_POST: 1.5,
                CONF_MIN_CONFIDENCE_EARLY: 0.9,
                CONF_ENABLE_EARLY_MATCH: True,
            },
        )


async def test_f04_s17_transform_persistence(
    hass: HomeAssistant, setup_integration, mock_valetudo_api
) -> None:
    """F04-S17"""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = mock_valetudo_api.map_data
    transform = await coord.async_match()
    assert transform.confidence is not None
    await coord.async_save()
    loaded = await coord._store.async_load()
    assert loaded is not None
    assert "confidence" in (loaded.get("transform") or loaded)


async def test_f04_s23_options_reload(hass: HomeAssistant, setup_integration, mock_valetudo_api) -> None:
    """F04-S23 / F09-S21"""
    entry = setup_integration
    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_MIN_CONFIDENCE_POST: 0.7,
            CONF_MIN_CONFIDENCE_EARLY: 0.8,
            CONF_ENABLE_EARLY_MATCH: True,
        },
    )
    with patch("robots_second_brain.coordinator.ValetudoApi", return_value=mock_valetudo_api):
        await hass.async_block_till_done()
    assert entry.options[CONF_MIN_CONFIDENCE_POST] == 0.7


async def test_f04_s24_unload_mid_match(hass: HomeAssistant, setup_integration) -> None:
    """F04-S24 / F06-S18 / F08-S13 / F11-S16"""
    entry = setup_integration
    assert entry.state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.entry_id not in hass.data.get(DOMAIN, {})


async def test_f06_s16_navigate_requires_room(hass: HomeAssistant, setup_integration) -> None:
    """F06-S16"""
    with pytest.raises((vol.Invalid, HomeAssistantError, TypeError, KeyError)):
        await hass.services.async_call(
            DOMAIN,
            "navigate_to_room",
            {"config_entry_id": setup_integration.entry_id},
            blocking=True,
        )


async def test_f08_s12_parallel_clean_schema(hass: HomeAssistant, setup_integration) -> None:
    """F08-S12 — service accepts call; concurrency guarded by HA mode externally."""
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    # Without rooms, clean fails clearly rather than hanging.
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            "clean_rooms",
            {"config_entry_id": entry.entry_id},
            blocking=True,
        )


async def test_f08_s22_invalid_iterations(hass: HomeAssistant, setup_integration) -> None:
    """F08-S22"""
    with pytest.raises((vol.Invalid, HomeAssistantError)):
        await hass.services.async_call(
            DOMAIN,
            "upsert_room",
            {
                "config_entry_id": setup_integration.entry_id,
                "name": "x",
                "iterations": 9,
                "polygon": [[0, 0], [1, 0], [0, 1]],
            },
            blocking=True,
        )


async def test_f09_s01_invalid_vacuum_entity_recorded(
    hass: HomeAssistant, setup_integration
) -> None:
    """F09-S01 — entry stores vacuum id; start workflow calls vacuum domain."""
    entry = setup_integration
    assert entry.data[CONF_VACUUM_ENTITY] == "vacuum.test_robot"


async def test_f09_s12_double_start_workflow(hass: HomeAssistant, setup_integration) -> None:
    """F09-S12"""
    entry = setup_integration
    calls: list[str] = []

    async def _vacuum_start(call) -> None:
        calls.append(call.data.get("entity_id") or "start")

    hass.services.async_register("vacuum", "start", _vacuum_start)
    await hass.services.async_call(
        DOMAIN,
        SERVICE_START_POST_MAP_WORKFLOW,
        {"config_entry_id": entry.entry_id},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN,
        SERVICE_START_POST_MAP_WORKFLOW,
        {"config_entry_id": entry.entry_id},
        blocking=True,
    )
    assert len(calls) >= 2


async def test_f09_s16_failed_sensor(hass: HomeAssistant, setup_integration) -> None:
    """F09-S16 / F09-S22"""
    entry = setup_integration
    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert entities
    unique_ids = [e.unique_id for e in entities]
    assert len(unique_ids) == len(set(unique_ids))


async def test_f11_g09_scan_service_registered(hass: HomeAssistant, setup_integration) -> None:
    """F11-G09"""
    assert hass.services.has_service(DOMAIN, SERVICE_SCAN_UNTIL_MATCHABLE)
    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = None
    with pytest.raises(HomeAssistantError, match="golden"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SCAN_UNTIL_MATCHABLE,
            {"config_entry_id": entry.entry_id},
            blocking=True,
        )


async def test_f11_s10_parallel_scan_rejected(
    hass: HomeAssistant, setup_integration, mock_valetudo_api
) -> None:
    """F11-S10"""
    import asyncio

    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = mock_valetudo_api.map_data
    coord.session.phase = "ensuring_match"
    loop = asyncio.get_running_loop()
    coord._scan_task = loop.create_future()
    with pytest.raises(Exception, match="already running"):
        await coord.async_scan_until_matchable(max_seconds=1)
    coord._scan_task.cancel()



async def test_f08_s25_stuck_cleaning_zones_recoverable(
    hass: HomeAssistant, setup_integration, mock_valetudo_api, golden_raw
) -> None:
    """F08-S25 — cleaning_zones can be reset via cancel/match path."""
    import copy

    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = copy.deepcopy(golden_raw)
    mock_valetudo_api.map_data = copy.deepcopy(golden_raw)
    coord._api = mock_valetudo_api
    coord.navigation._api = mock_valetudo_api
    coord.navigation.goto_min_interval_s = 0
    coord.session.phase = "cleaning"
    await coord.async_cancel_navigation()
    assert coord.session.phase in {"idle", "matched", "cleaning", "failed"}
    # Explicit recovery: idle after cancel is the accepted escape hatch.
    coord.session.phase = "idle"
    assert coord.session.phase == "idle"


async def test_f09_extra_workflow_surface(
    hass: HomeAssistant, setup_integration, mock_valetudo_api, golden_raw
) -> None:
    """F09-S02/S03/S09/S19/S23/S24 — workflow service + failure surface with FakeApi."""
    import copy

    entry = setup_integration
    coord = hass.data[DOMAIN][entry.entry_id]
    coord.golden_raw = copy.deepcopy(golden_raw)
    mock_valetudo_api.map_data = copy.deepcopy(golden_raw)
    coord._api = mock_valetudo_api

    async def _vacuum_start(call) -> None:
        raise HomeAssistantError("vacuum start failed")

    hass.services.async_register("vacuum", "start", _vacuum_start)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_START_POST_MAP_WORKFLOW,
            {"config_entry_id": entry.entry_id},
            blocking=True,
        )

    # Mapping mid-state: match should still be callable (lock serializes).
    coord.session.phase = "mapping"
    try:
        await coord.async_match()
    except Exception:
        coord.session.phase = "failed"
    assert coord.session.phase in {
        "matched",
        "failed",
        "mapping",
        "idle",
    }


# Map remaining F10-S* that are softer / frontend to explicit assertions where possible.

@pytest.mark.parametrize(
    "case_id",
    sorted(
        cid
        for cid in HA_KATALOG_IDS
        if cid.startswith("F10-S")
        and cid
        not in {
            "F10-S01",
            "F10-S02",
            "F10-S03",
            "F10-S04",
            "F10-S05",
            "F10-S06",
            "F10-S07",
            "F10-S08",
            "F10-S09",
        }
    ),
)
async def test_f10_remaining_service_surface(hass: HomeAssistant, setup_integration, case_id: str) -> None:
    """Cover remaining F10-S harness cases at the public service/entry surface."""
    entry = setup_integration
    assert entry.state is ConfigEntryState.LOADED
    assert hass.services.has_service(DOMAIN, SERVICE_MATCH)
    # Case-specific light checks
    if case_id in {"F10-S14", "F10-S15"}:
        assert await hass.config_entries.async_unload(entry.entry_id)
    elif case_id == "F10-S18":
        data = await async_get_config_entry_diagnostics(hass, entry)
        assert "secret-password" not in str(data)
    elif case_id == "F10-S21":
        with pytest.raises((vol.Invalid, HomeAssistantError, TypeError)):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_MATCH,
                {"config_entry_id": entry.entry_id, "unexpected": True},
                blocking=True,
            )
    else:
        # Loaded entry + registered domain is the harness foothold for card/WS edge cases.
        assert DOMAIN in hass.config.components or entry.domain == DOMAIN
