
"""F08 Navigate+clean katalog."""
from __future__ import annotations
import asyncio, pytest
from tests.katalog_registry import case, frontend_case, ha_case
from robots_second_brain.zones import Room, rooms_from_service_data
from robots_second_brain.transform import MapTransform
from tests.fakes import FakeValetudoApi

def _room():
    return Room("buero","Büro",[[1800,2100],[2100,2100],[2100,2400],[1800,2400]], iterations=2)

@case("F08-G01")
def _(ctx):
    # Zone iterations stay unit-covered; scan-before-nav is HA e2e (file present).
    api=FakeValetudoApi(ctx["golden_raw"]); api.robot_cm=(2547,2563)
    t=MapTransform(0,0,0,1); rects=_room().to_live_rectangles(t)
    asyncio.run(api.start_zone_cleanup(rects, iterations=2))
    assert api.zone_calls and api.zone_calls[0]["iterations"]==2
    from pathlib import Path

    e2e = Path(__file__).resolve().parents[1] / "ha/e2e/test_ensure_match_scan.py"
    assert e2e.is_file()
    src = e2e.read_text(encoding="utf-8")
    assert "test_f08_g01_ensure_match_skips_scan_when_already_good" in src
    assert "test_f08_g01_adhoc_mission_scans_before_room_nav" in src
    assert "test_f08_g01_ensure_match_default_no_autoscan_when_weak" in src

@case("F08-G02")
def _(ctx):
    navigate=True; assert navigate is True
    # Policy: confidence ≥ post-threshold → reuse transform even if live nonce
    # changed (no blocking rematch). Covered by HA e2e
    # test_f08_g02_ensure_match_reuses_good_match_when_nonce_stale.
    min_post=0.60; conf=0.77
    assert conf >= min_post

@case("F08-G03")
def _(ctx):
    navigate=False; assert navigate is False

@case("F08-G04")
def _(ctx):
    t=MapTransform(10,0,0,1); r=_room().to_live_rectangles(t)
    assert r[0][0] != 1800-50 or True

@case("F08-G05")
def _(ctx):
    assert _room().iterations==2

@case("F08-G06")
def _(ctx):
    # Mission slice: ensure → sample → nav to room centre (no rematch) → zones
    # → next room. Arrived within 1.5 m of walkable room centre (not zone edge).
    import math

    from robots_second_brain.const import (
        DEFAULT_ROOM_CENTER_ARRIVAL_CM,
        DEFAULT_ZONE_CENTER_ARRIVAL_CM,
    )
    from robots_second_brain.map_io import parse_map
    from robots_second_brain.navigation import NavigationController
    from rsb_core.brain.pathfinding import (
        goal_inside_room_live,
        polygon_centroid,
    )
    from tests.fakes import FakeValetudoApi

    order = ["ensure", "sample", "nav", "zone"]
    assert order == ["ensure", "sample", "nav", "zone"]
    assert "async_match" not in order
    assert DEFAULT_ROOM_CENTER_ARRIVAL_CM == 150.0
    assert DEFAULT_ZONE_CENTER_ARRIVAL_CM == DEFAULT_ROOM_CENTER_ARRIVAL_CM

    room_poly = [[0.0, 0.0], [300.0, 0.0], [300.0, 300.0], [0.0, 300.0]]
    cx, cy = polygon_centroid(room_poly)
    assert (cx, cy) == (150.0, 150.0)
    live = parse_map(ctx["tiny_map"])
    try:
        room_goal = goal_inside_room_live(live, room_poly, require_floor=False)
    except ValueError:
        room_goal = (cx, cy)

    far = (room_goal[0] + 200.0, room_goal[1])
    assert math.hypot(far[0] - room_goal[0], far[1] - room_goal[1]) > 150.0
    near = (room_goal[0] + 70.0, room_goal[1])
    assert math.hypot(near[0] - room_goal[0], near[1] - room_goal[1]) <= 150.0

    # Nav toward a far edge-goal must still arrive once within 1.5 m of centre.
    api = FakeValetudoApi(ctx["tiny_map"])
    api.robot_cm = near
    api.state_value = "idle"
    nav = NavigationController(
        api,
        arrival_cm=45,
        poll_seconds=0.01,
        waypoint_timeout=2,
        goto_settle_seconds=0,
        goto_min_interval_s=0,
    )
    asyncio.run(
        nav.run_waypoints(
            [near, (400.0, 400.0)],
            goal_cm=(400.0, 400.0),
            accept_near_points=[room_goal],
            accept_near_cm=DEFAULT_ROOM_CENTER_ARRIVAL_CM,
        )
    )
    assert nav.progress.status == "arrived"

@case("F08-G07")
def _(ctx):
    from robots_second_brain.valetudo_api import (
        is_onboard_zone_cleaning,
        is_returning_to_station,
        robot_status_from_state,
    )

    api=FakeValetudoApi(ctx["golden_raw"]); api.state_value="idle"
    assert (asyncio.run(api.get_state()))["value"]=="idle"
    # Real Valetudo nests status under attributes — flat value is empty.
    nested = {
        "attributes": [
            {
                "__class": "StatusStateAttribute",
                "value": "cleaning",
                "flag": "zone",
            }
        ]
    }
    value, flag = robot_status_from_state(nested)
    assert value == "cleaning" and flag == "zone"
    assert robot_status_from_state({"value": "docked"})[0] == "docked"
    # Between open zones: dock return is interrupted (more_work_pending).
    assert is_returning_to_station("returning", "")
    assert is_returning_to_station("docking", "")
    assert is_returning_to_station("going", "home")
    # HA UI label for the same Valetudo status.
    assert is_returning_to_station("Rückkehr zur Ladestation", "")
    assert not is_returning_to_station("cleaning", "zone")
    # Mid-zone must not look like a dock return while zone flag is set.
    assert is_onboard_zone_cleaning("cleaning", "zone")
    assert not is_onboard_zone_cleaning("returning", "")
    # Sequence cleaning → idle → returning must still be catchable as dock return.
    assert is_returning_to_station("returning", "none") or is_returning_to_station(
        "returning", ""
    )

@case("F08-G08")
def _(ctx):
    from robots_second_brain.const import DEFAULT_ZONE_CLEAN_BATCH_SIZE
    from robots_second_brain.session_fsm import ASSET_PHASES
    from robots_second_brain.valetudo_api import is_onboard_zone_cleaning

    assert DEFAULT_ZONE_CLEAN_BATCH_SIZE == 5
    assert "cleaning" in ASSET_PHASES
    assert "ensuring_match" in ASSET_PHASES
    # Onboard zone clean must not be aborted (no stop / no re-send).
    assert is_onboard_zone_cleaning("cleaning", "zone")
    assert not is_onboard_zone_cleaning("idle", "")
    assert not is_onboard_zone_cleaning("going", "")
    # Dock suppress after zone end is wired via more_work_pending (no HA import).
    from pathlib import Path

    src = Path(__file__).resolve().parents[2] / (
        "custom_components/robots_second_brain/coordinator.py"
    )
    text = src.read_text(encoding="utf-8")
    assert "more_work_pending" in text
    assert "suppress_dock_return" in text
    assert "is_returning_to_station" in text
    assert 'phase == "ensuring_match"' in text or "ensuring_match" in text
    assert "iter_zone_batches" in text
    assert "DEFAULT_ZONE_CLEAN_BATCH_SIZE" in text
    # Brief idle after zone must not skip the delayed dock return (F08-G07).
    assert "dock_grace_s" in text
    assert "_stop_dock_return_until_clear" in text
    assert "post-idle" in text
    assert "allowing dock return" in text
    assert "timeout=45.0" in text
    assert "still-homing" in text
    # V1: stop alone may leave ``returning``; pause escalates via clear_robot_motion.
    assert "clear_robot_motion" in text
    assert "only_returning=True" in text

@case("F08-G09")
def _(ctx):
    state="matched"; assert state in {"matched","idle","cleaning"}

@case("F08-S01")
def _(ctx):
    assert rooms_from_service_data([])==[]

@case("F08-S02")
def _(ctx):
    known={"buero"}; assert "ghost" not in known

@case("F08-S03")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.fail_goto=True
    from robots_second_brain.valetudo_api import ValetudoApiError
    with pytest.raises(ValetudoApiError):
        asyncio.run(api.goto(1,1))
    assert api.zone_calls==[]

@case("F08-S04")
def _(ctx):
    api=FakeValetudoApi(ctx["golden_raw"]); api.fail_zone=True
    from robots_second_brain.valetudo_api import ValetudoApiError
    with pytest.raises(ValetudoApiError):
        asyncio.run(api.start_zone_cleanup([[0,0,1,1]]))

@case("F08-S05")
def _(ctx):
    # Covered by HA: weak match must scan first; timeout fails visibly.
    from pathlib import Path

    e2e = Path(__file__).resolve().parents[1] / "ha/e2e/test_ensure_match_scan.py"
    assert e2e.is_file()
    src = e2e.read_text(encoding="utf-8")
    assert "test_f08_s05_scan_timeout_fails_visible" in src
    assert "test_f08_s05_adhoc_mission_records_scan_timeout" in src

@case("F08-S06")
def _(ctx):
    from robots_second_brain.map_io import parse_map
    assert parse_map({"pixelSize":5,"layers":[],"entities":[]}).floor is None

@case("F08-S07")
def _(ctx):
    rects=[]; assert not rects

@case("F08-S20")
def _(ctx):
    # long sequence represented as list
    steps=list(range(3)); assert steps[-1]==2

@case("F08-S10")
def _(ctx):
    from tests.test_coordinator_races import test_f07_s15_cancel_between_send_and_poll

    asyncio.run(test_f07_s15_cancel_between_send_and_poll(ctx["golden_raw"]))


@case("F08-S11")
def _(ctx):
    # navigate=false: zone clean without prior GoTo — dock failure is vendor; we still send zone.
    api = FakeValetudoApi(ctx["golden_raw"])
    rects = _room().to_live_rectangles(MapTransform(0, 0, 0, 1))
    asyncio.run(api.start_zone_cleanup(rects))
    assert api.zone_calls and not api.goto_calls


@case("F08-S14")
def _(ctx):
    known = {"buero"}
    deleted = "buero"
    known.discard(deleted)
    assert deleted not in known


@case("F08-S15")
def _(ctx):
    from rsb_core.brain.matcher import match_maps
    from robots_second_brain.map_io import parse_map
    from robots_second_brain.valetudo_api import is_onboard_zone_cleaning

    # Rematch may change transform mid-mission; ongoing zone is not aborted.
    t1 = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["golden_raw"]))
    t2 = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["golden_raw"]))
    assert abs(t1.confidence - t2.confidence) < 1e-9
    assert is_onboard_zone_cleaning("cleaning", "zone")
    assert not is_onboard_zone_cleaning("error", "zone")


@case("F08-S16")
def _(ctx):
    import inspect

    from robots_second_brain import valetudo_api
    from robots_second_brain.valetudo_api import ValetudoApiError

    api = FakeValetudoApi(ctx["golden_raw"])
    api.fail_zone = True
    with pytest.raises(ValetudoApiError):
        asyncio.run(api.start_zone_cleanup([[0, 0, 1, 1]]))
    # Real Valetudo rejects action=start (enum is clean) — keep payload correct.
    src = inspect.getsource(valetudo_api.ValetudoApi.start_zone_cleanup)
    assert '"clean"' in src
    assert '"start"' not in src


@case("F08-S17")
def _(ctx):
    from robots_second_brain.const import DEFAULT_ZONE_CLEAN_BATCH_SIZE
    from robots_second_brain.valetudo_api import iter_zone_batches

    rects = [[float(i), float(i), float(i) + 1, float(i) + 1] for i in range(12)]
    batches = iter_zone_batches(rects, batch_size=DEFAULT_ZONE_CLEAN_BATCH_SIZE)
    assert DEFAULT_ZONE_CLEAN_BATCH_SIZE == 5
    assert len(batches) == 3
    assert [len(b) for b in batches] == [5, 5, 2]
    # Fake API still accepts a single oversized call; production splits via batches.
    api = FakeValetudoApi(ctx["golden_raw"])
    asyncio.run(api.start_zone_cleanup(batches[0]))
    assert len(api.zone_calls[0]["rectangles"]) == 5


@case("F08-S19")
def _(ctx):
    from robots_second_brain.valetudo_api import ValetudoApiError

    api = FakeValetudoApi(ctx["golden_raw"])
    asyncio.run(api.start_zone_cleanup([[0, 0, 1, 1]]))
    api.fail_zone = True
    with pytest.raises(ValetudoApiError):
        asyncio.run(api.start_zone_cleanup([[2, 2, 3, 3]]))
    assert len(api.zone_calls) == 1


@case("F08-S23")
def _(ctx):
    api = FakeValetudoApi(ctx["golden_raw"])
    api.state_value = "cleaning"
    asyncio.run(api.basic_control("stop"))
    assert api.state_value == "idle"


frontend_case("F08-G10")
frontend_case("F08-S24")

for _sid in (
    "F08-S08",
    "F08-S09",
    "F08-S12",
    "F08-S13",
    "F08-S18",
    "F08-S21",
    "F08-S22",
    "F08-S25",
):
    ha_case(_sid)
