"""Button attribution and the navigation stall timer."""

from __future__ import annotations

import asyncio

import pytest

from robots_second_brain.button_attribution import ButtonAttribution
from robots_second_brain.mission_fsm import terminal_run_status
from robots_second_brain.navigation import (
    MOTION_STALL_RESET_CM,
    NavigationController,
    extend_stall_deadline,
)
from robots_second_brain.valetudo_api import ValetudoApi
from tests.fakes import FakeValetudoApi


def _clock(box: dict[str, float]):
    return lambda: box["t"]


def test_stop_we_sent_is_not_a_pause_button() -> None:
    box = {"t": 0.0}
    attr = ButtonAttribution(clock=_clock(box))
    attr.begin_activity()
    attr.note_self_command("stop")
    assert attr.observe("paused", activity_open=True) == "ours"
    assert attr.user_pause is False
    box["t"] = 20.0
    assert attr.observe("paused", activity_open=True) == "user_pause"


def test_pause_button_holds_until_the_robot_drives_again() -> None:
    attr = ButtonAttribution(clock=lambda: 0.0)
    attr.begin_activity()
    assert attr.observe("cleaning", activity_open=True) == "none"
    assert attr.observe("paused", activity_open=True) == "user_pause"
    assert attr.observe("paused", activity_open=True) == "user_pause_held"
    assert attr.observe("cleaning", activity_open=True) == "user_resume"
    assert attr.user_pause is False


def test_home_during_a_drive_is_the_button() -> None:
    attr = ButtonAttribution(clock=lambda: 0.0)
    attr.begin_activity()
    assert attr.observe("going", activity_open=True) == "none"
    assert attr.observe("returning", activity_open=True) == "user_home"


def test_dock_right_after_a_zone_is_the_robot() -> None:
    attr = ButtonAttribution(clock=lambda: 0.0)
    attr.begin_activity()
    attr.observe("cleaning", activity_open=True)
    assert (
        attr.observe(
            "returning",
            activity_open=True,
            expect_robot_dock=True,
        )
        == "robot_dock"
    )
    attr.begin_dock_grace(20.0)
    assert attr.observe("returning", activity_open=True) == "robot_dock"


def test_docked_at_the_start_of_a_drive_is_not_home() -> None:
    attr = ButtonAttribution(clock=lambda: 0.0)
    attr.begin_activity()
    assert attr.observe("docked", activity_open=True) == "none"


def test_motion_command_explains_leftover_pause_until_going() -> None:
    attr = ButtonAttribution(clock=lambda: 0.0)
    attr.begin_activity()
    attr.note_self_command("stop")
    attr.note_motion()
    assert attr.observe("paused", activity_open=True) == "ours"
    assert attr.observe("going", activity_open=True) == "none"
    assert attr.observe("paused", activity_open=True) == "user_pause"


def test_basic_control_and_goto_notify_the_mark() -> None:
    api = object.__new__(ValetudoApi)
    seen: list[str] = []
    api.on_basic_control = seen.append
    api.on_motion_command = lambda: seen.append("motion")

    async def _request_json(*_a, **_k):
        return {}

    api._request_json = _request_json  # type: ignore[method-assign]
    asyncio.run(api.basic_control("stop"))
    asyncio.run(api.goto(1.0, 2.0))
    assert seen == ["stop", "motion"]


def test_stall_timer_refreshes_when_the_robot_moves_sideways() -> None:
    deadline, dist, pose = extend_stall_deadline(
        10.0,
        10.0,
        180.0,
        dist_goal=500.0,
        last_dist=400.0,
        pose=(30.0, 0.0),
        last_pose=(0.0, 0.0),
        frozen=False,
    )
    assert pose == (30.0, 0.0)
    assert deadline == 190.0
    assert dist == 400.0
    assert MOTION_STALL_RESET_CM == 8.0


def test_stall_timer_stays_put_when_the_robot_is_still() -> None:
    deadline, dist, pose = extend_stall_deadline(
        50.0,
        40.0,
        180.0,
        dist_goal=400.0,
        last_dist=400.0,
        pose=(0.0, 0.0),
        last_pose=(2.0, 0.0),
        frozen=False,
    )
    assert deadline == 50.0
    assert dist == 400.0
    assert pose == (2.0, 0.0)


def test_stall_timer_freezes_while_paused() -> None:
    deadline, dist, _pose = extend_stall_deadline(
        10.0,
        100.0,
        180.0,
        dist_goal=400.0,
        last_dist=100.0,
        pose=(0.0, 0.0),
        last_pose=(0.0, 0.0),
        frozen=True,
    )
    assert deadline == 280.0
    assert dist == 100.0


def test_completed_requires_no_failed_room() -> None:
    assert (
        terminal_run_status(
            fsm_phase="completed",
            cleaned=True,
            failed=True,
            blocked=False,
        )
        == "partial"
    )
    assert (
        terminal_run_status(
            fsm_phase="completed",
            cleaned=False,
            failed=True,
            blocked=False,
        )
        == "failed"
    )
    assert (
        terminal_run_status(
            fsm_phase="completed",
            cleaned=True,
            failed=False,
            blocked=False,
        )
        == "completed"
    )
    assert (
        terminal_run_status(
            fsm_phase="cancelled",
            cleaned=True,
            failed=True,
            blocked=False,
        )
        == "cancelled"
    )


def _nav(api: FakeValetudoApi, **kwargs) -> NavigationController:
    nav = NavigationController(
        api,  # type: ignore[arg-type]
        arrival_cm=45,
        poll_seconds=0.02,
        waypoint_timeout=0.2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
        max_duration_s=30,
        **kwargs,
    )
    nav._brain = lambda _op, body: {"point": body.get("goal_cm") or [100.0, 800.0]}  # type: ignore[method-assign]
    return nav


@pytest.mark.asyncio
async def test_home_button_cancels_navigation_without_another_stop(golden_raw) -> None:
    api = FakeValetudoApi(golden_raw)
    api.robot_cm = (100.0, 100.0)
    api.state_value = "returning"
    nav = _nav(api)
    attr = ButtonAttribution(clock=lambda: 0.0)
    nav.on_activity_start = attr.begin_activity
    nav.status_observer = lambda value, flag: attr.observe(
        value, flag, activity_open=True
    )

    with pytest.raises(asyncio.CancelledError):
        await nav.run_waypoints(
            [(100.0, 100.0), (100.0, 800.0)],
            goal_cm=(100.0, 800.0),
            enable_reroute=False,
        )
    assert nav.progress.status == "cancelled"
    assert "stop" not in api.basic_calls
    assert api.goto_calls == []


@pytest.mark.asyncio
async def test_our_pause_does_not_eat_the_stall_timer(golden_raw) -> None:
    api = FakeValetudoApi(golden_raw)
    api.robot_cm = (100.0, 100.0)
    api.state_value = "paused"
    nav = _nav(api)
    attr = ButtonAttribution(clock=lambda: 0.0)
    attr.note_self_command("stop")
    nav.stall_frozen = attr.mark_open
    nav.status_observer = lambda value, flag: attr.observe(
        value, flag, activity_open=True
    )
    task = asyncio.create_task(
        nav.run_waypoints(
            [(100.0, 100.0), (100.0, 800.0)],
            goal_cm=(100.0, 800.0),
            enable_reroute=False,
        )
    )
    await asyncio.sleep(0.45)
    assert nav.progress.status == "navigating"
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_sideways_motion_keeps_the_drive_alive(golden_raw) -> None:
    api = FakeValetudoApi(golden_raw)
    api.robot_cm = (100.0, 100.0)
    api.state_value = "going"

    async def goto(x_cm: float, y_cm: float) -> None:
        api.goto_calls.append((float(x_cm), float(y_cm)))
        api.state_value = "going"

    api.goto = goto  # type: ignore[method-assign]

    async def get_map():
        x, y = api.robot_cm or (100.0, 100.0)
        api.robot_cm = (x + 40.0, y)
        return await FakeValetudoApi.get_map(api)

    api.get_map = get_map  # type: ignore[method-assign]
    nav = _nav(api)
    task = asyncio.create_task(
        nav.run_waypoints(
            [(100.0, 100.0), (100.0, 800.0)],
            goal_cm=(100.0, 800.0),
            enable_reroute=False,
        )
    )
    await asyncio.sleep(0.45)
    assert nav.progress.status == "navigating", nav.progress.message
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
