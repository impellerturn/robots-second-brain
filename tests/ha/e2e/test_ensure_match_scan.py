"""F08 + F11 — weak match triggers freespace scan before approach/clean."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import HomeAssistant

from robots_second_brain.const import DATA_MISSIONS, DOMAIN
from robots_second_brain.transform import MapTransform
from robots_second_brain.valetudo_api import ValetudoApiError
from .conftest import BUERO, seed_golden


@pytest.mark.asyncio
async def test_f08_g01_ensure_match_skips_scan_when_already_good(
    hass: HomeAssistant, e2e_coord, golden_raw
) -> None:
    """F08-G01 / F11-G01 — confidence already ≥ threshold → no scan."""
    coord, _api, _entry = e2e_coord
    await seed_golden(coord, _api, golden_raw)
    coord.transform = MapTransform(0.0, 0.0, 0.0, 0.9)
    coord._matched_live_nonce = "fresh"

    async def _not_stale() -> bool:
        return False

    coord._live_nonce_stale = _not_stale  # type: ignore[method-assign]
    scan = AsyncMock(side_effect=AssertionError("scan must not run"))
    coord.async_scan_until_matchable = scan  # type: ignore[method-assign]

    out = await coord._ensure_match(scan_if_needed=True)
    assert out.confidence >= coord.min_confidence_post
    scan.assert_not_called()


@pytest.mark.asyncio
async def test_f08_g02_ensure_match_reuses_good_match_when_nonce_stale(
    hass: HomeAssistant, e2e_coord, golden_raw
) -> None:
    """F08-G02 — good confidence + stale nonce must NOT rematch (approach)."""
    coord, _api, _entry = e2e_coord
    await seed_golden(coord, _api, golden_raw)
    good = MapTransform(0.0, 0.0, 0.0, 0.77)
    coord.transform = good
    coord._matched_live_nonce = "old-nonce"

    async def _stale() -> bool:
        return True

    rematch = AsyncMock(side_effect=AssertionError("rematch must not run"))
    coord._live_nonce_stale = _stale  # type: ignore[method-assign]
    coord.async_match = rematch  # type: ignore[method-assign]

    out = await coord._ensure_match()
    assert out is good
    rematch.assert_not_called()


@pytest.mark.asyncio
async def test_f08_g01_ensure_match_default_no_autoscan_when_weak(
    hass: HomeAssistant, e2e_coord, golden_raw
) -> None:
    """F08-G01 — weak rematch does not auto-start F11; raises clearly."""
    coord, _api, _entry = e2e_coord
    await seed_golden(coord, _api, golden_raw)
    coord.transform = MapTransform(0.0, 0.0, 0.0, 0.4)

    async def _weak_match() -> MapTransform:
        weak = MapTransform(0.0, 0.0, 0.0, 0.4)
        coord.transform = weak
        return weak

    coord.async_match = _weak_match  # type: ignore[method-assign]
    coord.async_scan_until_matchable = AsyncMock(  # type: ignore[method-assign]
        side_effect=AssertionError("auto-scan must not run")
    )

    with pytest.raises(Exception, match="below threshold"):
        await coord._ensure_match()


@pytest.mark.asyncio
async def test_f11_ensure_match_opt_in_scan_when_weak(
    hass: HomeAssistant, e2e_coord, golden_raw
) -> None:
    """F11 — explicit scan_if_needed=True still runs hybrid scan."""
    coord, _api, _entry = e2e_coord
    await seed_golden(coord, _api, golden_raw)
    coord.transform = MapTransform(0.0, 0.0, 0.0, 0.4)

    async def _weak_match() -> MapTransform:
        weak = MapTransform(0.0, 0.0, 0.0, 0.4)
        coord.transform = weak
        return weak

    async def _scan(**_kwargs) -> MapTransform:
        coord.session.phase = "ensuring_match"
        strong = MapTransform(1.0, -1.0, 0.0, 0.85)
        coord.transform = strong
        coord.session.phase = "matched"
        return strong

    coord.async_match = _weak_match  # type: ignore[method-assign]
    coord.async_scan_until_matchable = _scan  # type: ignore[method-assign]

    out = await coord._ensure_match(scan_if_needed=True)
    assert out.confidence >= coord.min_confidence_post
    assert coord.session.phase == "matched"


@pytest.mark.asyncio
async def test_f08_s05_ensure_match_no_scan_flag_still_raises(
    hass: HomeAssistant, e2e_coord, golden_raw
) -> None:
    """F08-S05 (gate) — scan_if_needed=False keeps the hard threshold error."""
    coord, _api, _entry = e2e_coord
    await seed_golden(coord, _api, golden_raw)
    # Force the post-match gate: seed leaves a strong transform otherwise.
    coord.transform = MapTransform(0.0, 0.0, 0.0, 0.4)

    async def _weak_match() -> MapTransform:
        weak = MapTransform(0.0, 0.0, 0.0, 0.4)
        coord.transform = weak
        return weak

    coord.async_match = _weak_match  # type: ignore[method-assign]
    coord.async_scan_until_matchable = AsyncMock(  # type: ignore[method-assign]
        side_effect=AssertionError("must not scan")
    )

    # HA loads the integration as custom_components.*; catch by message so the
    # dual import of ValetudoApiError does not hide a real raise.
    with pytest.raises(Exception, match="below threshold"):
        await coord._ensure_match(scan_if_needed=False)


@pytest.mark.asyncio
async def test_f08_s05_scan_timeout_fails_visible(
    hass: HomeAssistant, e2e_coord, golden_raw
) -> None:
    """F08-S05 — after F11 timeout the error surfaces; workflow not matched."""
    coord, _api, _entry = e2e_coord
    await seed_golden(coord, _api, golden_raw)
    coord.transform = MapTransform(0.0, 0.0, 0.0, 0.4)

    async def _weak_match() -> MapTransform:
        weak = MapTransform(0.0, 0.0, 0.0, 0.4)
        coord.transform = weak
        return weak

    async def _scan_timeout(**_kwargs) -> MapTransform:
        coord.session.phase = "failed"
        raise ValetudoApiError(
            "Scan timed out after 600s without reaching confidence 0.75"
        )

    coord.async_match = _weak_match  # type: ignore[method-assign]
    coord.async_scan_until_matchable = _scan_timeout  # type: ignore[method-assign]

    with pytest.raises(ValetudoApiError, match="timed out|confidence"):
        await coord._ensure_match(scan_if_needed=True)
    assert coord.session.phase == "failed"


@pytest.mark.asyncio
async def test_f08_g01_adhoc_mission_scans_before_room_nav(
    hass: HomeAssistant, e2e_coord, golden_raw
) -> None:
    """F08-G01 — ad-hoc clean calls ensure_match (scan) before navigating."""
    coord, api, entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    await coord.async_upsert_room(
        {
            "name": BUERO.name,
            "label": BUERO.label,
            "polygon": BUERO.polygon_cm,
            "iterations": 1,
        }
    )

    order: list[str] = []

    async def _ensure(*, scan_if_needed: bool = True) -> MapTransform:
        order.append("ensure")
        assert scan_if_needed is True
        strong = MapTransform(0.0, 0.0, 0.0, 0.9)
        coord.transform = strong
        return strong

    async def _nav(
        name: str, *, goal_live_cm=None, ensure_match: bool = True
    ) -> list[list[float]]:
        order.append("nav")
        assert "ensure" in order
        assert ensure_match is False  # mission already matched once
        return [[2547.0, 2563.0]]

    async def _run_zone(rect, *, iterations: int = 1) -> None:
        order.append("zone")
        api.zone_calls.append({"rectangles": [rect], "iterations": iterations})

    coord._ensure_match = _ensure  # type: ignore[method-assign]
    coord.async_navigate_to_room = _nav  # type: ignore[method-assign]
    coord.async_run_zone = _run_zone  # type: ignore[method-assign]

    manager = hass.data[DATA_MISSIONS]
    mission = await manager.async_start_room_clean(
        entry_id=entry.entry_id,
        room_ids=[BUERO.name],
    )
    task = manager._run_tasks.get(mission.id)
    assert task is not None
    await asyncio.wait_for(task, timeout=5)

    run = manager.get_run(mission.last_run_id)
    assert run is not None
    assert run.status == "completed"
    assert order[0] == "ensure"
    assert "nav" in order
    assert "zone" in order


@pytest.mark.asyncio
async def test_f08_s05_adhoc_mission_records_scan_timeout(
    hass: HomeAssistant, e2e_coord, golden_raw
) -> None:
    """F08-S05 — scan timeout on ad-hoc mission → failed + error text."""
    coord, api, entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    await coord.async_upsert_room(
        {
            "name": BUERO.name,
            "label": BUERO.label,
            "polygon": BUERO.polygon_cm,
        }
    )

    async def _ensure(*, scan_if_needed: bool = True) -> MapTransform:
        raise ValetudoApiError(
            "Scan timed out after 600s without reaching confidence 0.75"
        )

    nav = AsyncMock(side_effect=AssertionError("nav must not run"))
    coord._ensure_match = _ensure  # type: ignore[method-assign]
    coord.async_navigate_to_room = nav  # type: ignore[method-assign]

    manager = hass.data[DATA_MISSIONS]
    mission = await manager.async_start_room_clean(
        entry_id=entry.entry_id,
        room_ids=[BUERO.name],
    )
    task = manager._run_tasks.get(mission.id)
    assert task is not None
    await asyncio.wait_for(task, timeout=5)

    run = manager.get_run(mission.last_run_id)
    assert run is not None
    assert run.status == "failed"
    assert BUERO.name in run.failed_room_ids
    assert run.error and "timed out" in run.error.lower()
    nav.assert_not_called()
    assert not api.zone_calls


@pytest.mark.asyncio
async def test_f08_navigate_uses_scan_gate(
    hass: HomeAssistant, e2e_coord, golden_raw
) -> None:
    """F08 / F06 — navigate_to_room goes through ensure_match with scan."""
    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    await coord.async_upsert_room(
        {
            "name": BUERO.name,
            "label": BUERO.label,
            "polygon": BUERO.polygon_cm,
        }
    )

    scanned = False

    async def _ensure(*, scan_if_needed: bool = True) -> MapTransform:
        nonlocal scanned
        scanned = scan_if_needed
        strong = MapTransform(0.0, 0.0, 0.0, 0.9)
        coord.transform = strong
        return strong

    coord._ensure_match = _ensure  # type: ignore[method-assign]

    # Short-circuit path planning / waypoint runner.
    async def _run_waypoints(*_a, **_k) -> None:
        return None

    coord.navigation.run_waypoints = _run_waypoints  # type: ignore[method-assign]
    coord.navigation.plan_path = lambda *a, **k: [[2547.0, 2563.0], [1900.0, 2200.0]]  # type: ignore

    await coord.async_navigate_to_room(BUERO.name)
    assert scanned is True


@pytest.mark.asyncio
async def test_f11_g06_scan_publishes_interim_transform(
    hass: HomeAssistant, e2e_coord, golden_raw
) -> None:
    """F11-G06 — mid-scan rematch updates coord.transform for Overlay/Match-%."""
    import custom_components.robots_second_brain.coordinator as coord_mod

    coord, api, _entry = e2e_coord
    await seed_golden(coord, api, golden_raw)
    coord.transform = MapTransform(0.0, 0.0, 0.0, 0.23)

    seen: list[float] = []

    async def _run_scan(_api, _navigation, _golden, **kwargs):
        on_progress = kwargs.get("on_progress")
        mid = MapTransform(-42.0, 8.0, 0.0, 0.41)
        if on_progress:
            await on_progress(
                {
                    "status": "scanning",
                    "attempt": 1,
                    "max_seconds": 600.0,
                    "elapsed_seconds": 5.0,
                    "confidence": mid.confidence,
                    "min_confidence": 0.75,
                    "target_cm": [1900.0, 2200.0],
                    "visited_cm": [],
                    "message": "GoTo freepace scan #1",
                    "transform": mid.to_dict(),
                }
            )
        seen.append(coord.transform.confidence if coord.transform else -1.0)
        assert coord.session.phase == "ensuring_match"
        assert coord.transform is not None
        assert abs(coord.transform.dx_cm - (-42.0)) < 1e-6
        strong = MapTransform(-40.0, 5.0, 0.0, 0.88)
        if on_progress:
            await on_progress(
                {
                    "status": "matched",
                    "attempt": 2,
                    "max_seconds": 600.0,
                    "elapsed_seconds": 20.0,
                    "confidence": strong.confidence,
                    "min_confidence": 0.75,
                    "target_cm": None,
                    "visited_cm": [[1900.0, 2200.0]],
                    "message": "matched",
                    "transform": strong.to_dict(),
                }
            )
        return strong

    original = coord_mod.run_scan_until_match
    coord_mod.run_scan_until_match = _run_scan  # type: ignore[assignment]
    try:
        out = await coord.async_scan_until_matchable()
    finally:
        coord_mod.run_scan_until_match = original

    assert seen and seen[0] == pytest.approx(0.41)
    assert out.confidence >= coord.min_confidence_post
    assert coord.transform is not None
    assert coord.transform.confidence == pytest.approx(0.88)
    assert coord.session.phase == "matched"
