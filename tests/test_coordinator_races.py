"""Coordinator / navigation race tests with FakeValetudoApi (no live network)."""

from __future__ import annotations

import asyncio
import copy

import pytest

from tests.fakes import FakeValetudoApi
from robots_second_brain.navigation import NavigationController
from robots_second_brain.valetudo_api import ValetudoApiError


@pytest.mark.asyncio
async def test_f07_s15_cancel_between_send_and_poll(golden_raw) -> None:
    """F07-S15 — cancel while GoTo is held mid-flight."""
    api = FakeValetudoApi(copy.deepcopy(golden_raw))
    api.robot_cm = (2547.0, 2563.0)
    api.hold_goto = asyncio.Event()
    nav = NavigationController(
        api,
        arrival_cm=45,
        poll_seconds=0.01,
        waypoint_timeout=5,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
    )

    async def _run() -> None:
        await nav.run_waypoints([(2600.0, 2600.0)])

    task = asyncio.create_task(_run())
    # Wait until goto started and is holding
    for _ in range(100):
        if api.goto_calls:
            break
        await asyncio.sleep(0.01)
    assert api.goto_calls
    await nav.cancel()
    api.hold_goto.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert "stop" in api.basic_calls
    assert nav.progress.status == "cancelled"
    assert not nav.busy


@pytest.mark.asyncio
async def test_f07_s17_map_fail_mid_wait(golden_raw) -> None:
    """F07-S17 — map fetch fails while waiting for arrival."""
    api = FakeValetudoApi(copy.deepcopy(golden_raw))
    api.robot_cm = (100.0, 100.0)

    async def _goto_no_move(x, y):
        api.goto_calls.append((float(x), float(y)))
        api.state_value = "going"

    api.goto = _goto_no_move  # type: ignore[method-assign]
    api.fail_get_map_after = 2
    nav = NavigationController(
        api,
        arrival_cm=5,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
    )
    with pytest.raises(ValetudoApiError, match="map fetch failed"):
        await nav.run_waypoints([(900.0, 900.0)])


@pytest.mark.asyncio
async def test_f06_s09_busy_rejects_goto(golden_raw) -> None:
    """F06-S09 — busy robot rejects GoTo."""
    api = FakeValetudoApi(copy.deepcopy(golden_raw))
    api.robot_cm = (2547.0, 2563.0)
    api.state_value = "cleaning"
    api.busy_reject_goto = True
    nav = NavigationController(
        api,
        arrival_cm=45,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
    )
    with pytest.raises(ValetudoApiError, match="busy"):
        await nav.run_waypoints([(2600.0, 2600.0)])


@pytest.mark.asyncio
async def test_f06_s19_map_disappears_mid_sequence(golden_raw) -> None:
    """F06-S19 — map becomes unavailable mid navigation poll."""
    api = FakeValetudoApi(copy.deepcopy(golden_raw))
    api.robot_cm = (100.0, 100.0)

    async def _goto_no_arrive(x, y):
        api.goto_calls.append((float(x), float(y)))
        api.state_value = "going"

    api.goto = _goto_no_arrive  # type: ignore[method-assign]
    api.clear_map_after_get = 2
    nav = NavigationController(
        api,
        arrival_cm=5,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
    )
    with pytest.raises(ValetudoApiError, match="no map"):
        await nav.run_waypoints([(900.0, 900.0)])


@pytest.mark.asyncio
async def test_f07_s22_stuck_going_times_out(golden_raw) -> None:
    """F07-S22 — going without movement hits waypoint timeout."""
    api = FakeValetudoApi(copy.deepcopy(golden_raw))
    api.robot_cm = (100.0, 100.0)

    async def _goto_stuck(x, y):
        api.goto_calls.append((float(x), float(y)))
        api.state_value = "going"

    api.goto = _goto_stuck  # type: ignore[method-assign]
    nav = NavigationController(
        api,
        arrival_cm=5,
        poll_seconds=0.01,
        waypoint_timeout=0.05,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
    )
    with pytest.raises(ValetudoApiError, match="Timeout"):
        await nav.run_waypoints([(900.0, 900.0)])
