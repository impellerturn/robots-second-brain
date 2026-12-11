"""F38 — Voice status, dock return, Valetudo retry hardening."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Awaitable, Callable

import pytest
from aiohttp import ClientError

import robots_second_brain.valetudo_api as valetudo_api_mod
from robots_second_brain.valetudo_api import ValetudoApi, ValetudoApiError
from robots_second_brain.voice_dock_helpers import (
    DEFAULT_DOCK_HANDOFF_CM,
    DEFAULT_DOCK_SEARCH_OFFSET_CM,
    MAX_REQUEST_ATTEMPTS,
    RETRY_BACKOFFS_S,
    build_voice_status,
    dock_search_ring_cm,
    format_voice_status_sentence,
    is_transient_http_error,
    keep_points_near_floor,
    order_points_nearest_first,
    resolve_room_refs,
    rooms_from_mission_work,
    select_dock_goal_live_cm,
    should_native_dock_handoff,
)
from robots_second_brain.zones import Room
from tests.katalog_registry import case
from tests.network_fakes import FakeResponse, FakeSession

HOST = "127.0.0.1:18080"
MAP_URL = f"http://{HOST}/api/v2/robot/state/map"


def _room(name: str, label: str | None = None) -> Room:
    return Room(
        name=name,
        label=label or name,
        polygon_cm=[[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0]],
    )


def _run(factory: Callable[[], Awaitable[Any]]) -> Any:
    """Run an async body with zero-delay Valetudo retry backoff."""

    async def _sleep(_delay: float) -> None:
        return None

    async def _wrapped() -> Any:
        orig = valetudo_api_mod.asyncio.sleep
        valetudo_api_mod.asyncio.sleep = _sleep  # type: ignore[assignment]
        try:
            return await factory()
        finally:
            valetudo_api_mod.asyncio.sleep = orig

    return asyncio.run(_wrapped())


# --- Gut -------------------------------------------------------------------


@case("F38-G01")
def _(ctx):
    async def _body() -> None:
        session = FakeSession()
        session.add_sequence(
            "GET",
            MAP_URL,
            [
                (None, asyncio.TimeoutError()),
                (FakeResponse(payload={"layers": []}), None),
            ],
        )
        api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
        data = await api.get_map()
        assert data == {"layers": []}
        assert session.call_count[("GET", MAP_URL)] == 2

    _run(_body)


@case("F38-G02")
def _(ctx):
    async def _body() -> None:
        session = FakeSession()
        session.add_sequence(
            "GET",
            MAP_URL,
            [
                (
                    FakeResponse(
                        status=500,
                        body="RobotError: MiioTimeout while talking to robot",
                        content_type="text/plain",
                    ),
                    None,
                ),
                (FakeResponse(payload={"ok": True}), None),
            ],
        )
        api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
        assert await api.get_map() == {"ok": True}

    _run(_body)


@case("F38-G03")
def _(ctx):
    async def _body() -> None:
        session = FakeSession()
        session.add_sequence(
            "GET",
            MAP_URL,
            [
                (
                    FakeResponse(
                        status=503,
                        body="service temporarily unavailable",
                        content_type="text/plain",
                    ),
                    None,
                ),
                (FakeResponse(payload={"layers": [1]}), None),
            ],
        )
        api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
        assert (await api.get_map())["layers"] == [1]

    _run(_body)


@case("F38-G04")
def _(ctx):
    async def _body() -> None:
        session = FakeSession()
        session.add_sequence(
            "GET",
            MAP_URL,
            [
                (None, ClientError("reset")),
                (FakeResponse(payload={"ok": 1}), None),
            ],
        )
        api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
        assert await api.get_map() == {"ok": 1}

    _run(_body)


@case("F38-G05")
def _(ctx):
    goal, source = select_dock_goal_live_cm(
        live_charger_cm=(10.0, 20.0),
        live_chargers_cm=[(99.0, 99.0)],
        golden_charger_cm=(1.0, 1.0),
        apply_golden_to_live=lambda x, y: (x + 5, y + 5),
    )
    assert goal == (10.0, 20.0)
    assert source == "live_charger"
    ok, dist = should_native_dock_handoff(
        robot_cm=(10.0, 20.0 + 150.0),
        live_charger_cm=(10.0, 20.0),
        within_cm=200.0,
    )
    assert ok is True
    assert dist == pytest.approx(150.0)
    ok2, _ = should_native_dock_handoff(
        robot_cm=(0.0, 0.0),
        live_charger_cm=None,
        live_chargers_cm=[],
        within_cm=200.0,
    )
    assert ok2 is False
    # Golden/fused dock alone must NOT trigger native home (no live charger).
    ok_goal, dist_goal = should_native_dock_handoff(
        robot_cm=(100.0, 100.0),
        live_charger_cm=None,
        live_chargers_cm=[],
        within_cm=200.0,
    )
    assert ok_goal is False
    assert dist_goal is None
    ok3, dist3 = should_native_dock_handoff(
        robot_cm=(0.0, 0.0),
        live_charger_cm=(300.0, 0.0),
        within_cm=200.0,
    )
    assert ok3 is False
    assert dist3 == pytest.approx(300.0)


@case("F38-G06")
def _(ctx):
    from pathlib import Path

    goal, source = select_dock_goal_live_cm(
        live_charger_cm=None,
        live_chargers_cm=[],
        golden_charger_cm=(100.0, 200.0),
        apply_golden_to_live=lambda x, y: (x + 1.0, y + 2.0),
    )
    assert goal == (101.0, 202.0)
    assert source == "golden_transformed"
    ring = dock_search_ring_cm(goal, offset_cm=DEFAULT_DOCK_SEARCH_OFFSET_CM)
    assert len(ring) == 4
    assert (141.0, 202.0) in ring
    assert (101.0, 242.0) in ring
    assert (61.0, 202.0) in ring
    assert (101.0, 162.0) in ring
    ordered = order_points_nearest_first((101.0, 202.0), ring)
    assert ordered[0] in ring
    # Two points on floor, two miss → only floor ones kept (snapped).
    def _snap(p):
        if p[0] > 120:
            return (p[0] + 1.0, p[1])
        return None

    kept = keep_points_near_floor(ring, snap_fn=_snap, max_snap_cm=15.0)
    assert kept == [(142.0, 202.0)]
    coord = (
        Path(__file__).resolve().parents[2]
        / "custom_components/robots_second_brain/coordinator.py"
    ).read_text(encoding="utf-8")
    assert "_async_plan_route" in coord
    assert '"route"' in coord
    assert "dock_search_ring_cm" in coord
    assert "Dock not in live map after search" in coord
    assert "plan_point_goto_sections" not in coord
    assert "should_native_dock_handoff" in coord
    assert "early_arrive_fn" in coord
    assert "native home" in coord
    assert "_async_wait_for_live_dock_home" not in coord
    from robots_second_brain.const import (
        DEFAULT_DOCK_HANDOFF_CM,
        DEFAULT_DOCK_SEARCH_OFFSET_CM as CONST_OFFSET,
        DEFAULT_DOCK_SNAP_MAX_CM,
    )

    assert DEFAULT_DOCK_SNAP_MAX_CM == 40.0
    assert DEFAULT_DOCK_HANDOFF_CM == 200.0
    assert CONST_OFFSET == 40.0
    ok_near_goal, _ = should_native_dock_handoff(
        robot_cm=(101.0, 202.0),
        live_charger_cm=None,
        within_cm=DEFAULT_DOCK_HANDOFF_CM,
    )
    assert ok_near_goal is False


@case("F38-G07")
def _(ctx):
    text = format_voice_status_sentence(
        floor_hint="Obergeschoss",
        robot_state="cleaning",
        mission_name="Tagesrunde",
        rooms_done=["room_a", "hall"],
        rooms_open=["room_b", "wet_room"],
    )
    assert text.startswith("Staubsauger Obergeschoss: putzt Mission Tagesrunde.")
    assert "Fertig: room_a, hall." in text
    assert "Offen: room_b, wet_room." in text


@case("F38-G08")
def _(ctx):
    payload = build_voice_status(
        robot_state="cleaning",
        session_phase="cleaning",
        session_label="Putzt…",
        mission_name="Demo",
        mission_status="running",
        rooms_done=["A"],
        rooms_open=["B"],
        rooms_failed=["C"],
        battery_percent=77,
        floor_hint="Obergeschoss",
    )
    for key in (
        "robot_state",
        "mission_name",
        "rooms_done",
        "rooms_open",
        "rooms_failed",
        "floor_hint",
        "session_phase",
        "session_label",
        "battery_percent",
    ):
        assert key in payload
    assert payload["robot_state"] == "cleaning"
    assert payload["rooms_done"] == ["A"]
    assert payload["floor_hint"] == "Obergeschoss"
    assert "putzt Mission Demo" in payload["voice_status"]


@case("F38-G09")
def _(ctx):
    rooms = [_room("room_a", "Room A"), _room("hall", "Hall")]
    found, missing = resolve_room_refs(rooms, ["room a", "HALL"])
    assert missing == []
    assert [r.name for r in found] == ["room_a", "hall"]


@case("F38-G10")
def _(ctx):
    assert is_transient_http_error(408, "") is True
    assert is_transient_http_error(502, "upstream timeout") is True
    assert is_transient_http_error(500, "MiioTimeout") is True


# --- Schlecht --------------------------------------------------------------


@case("F38-S01")
def _(ctx):
    async def _body() -> None:
        session = FakeSession()
        session.add("GET", MAP_URL, exception=asyncio.TimeoutError())
        api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
        with pytest.raises(ValetudoApiError, match="after 3 attempts"):
            await api.get_map()
        assert session.call_count[("GET", MAP_URL)] == 3

    _run(_body)


@case("F38-S02")
def _(ctx):
    async def _body() -> None:
        session = FakeSession()
        session.add(
            "GET",
            MAP_URL,
            response=FakeResponse(status=400, body="bad request", content_type="text/plain"),
        )
        api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
        with pytest.raises(ValetudoApiError, match="400"):
            await api.get_map()
        assert session.call_count[("GET", MAP_URL)] == 1

    _run(_body)


@case("F38-S03")
def _(ctx):
    async def _body() -> None:
        session = FakeSession()
        session.add(
            "GET",
            MAP_URL,
            response=FakeResponse(status=401, body="unauthorized", content_type="text/plain"),
        )
        api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
        with pytest.raises(ValetudoApiError, match="401"):
            await api.get_map()
        assert session.call_count[("GET", MAP_URL)] == 1

    _run(_body)


@case("F38-S04")
def _(ctx):
    async def _body() -> None:
        session = FakeSession()
        session.add(
            "GET",
            MAP_URL,
            response=FakeResponse(status=404, body="missing", content_type="text/plain"),
        )
        api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
        with pytest.raises(ValetudoApiError, match="404"):
            await api.get_map()
        assert session.call_count[("GET", MAP_URL)] == 1

    _run(_body)


@case("F38-S05")
def _(ctx):
    async def _body() -> None:
        session = FakeSession()
        session.add(
            "GET",
            MAP_URL,
            response=FakeResponse(
                status=500,
                body="internal assertion failed",
                content_type="text/plain",
            ),
        )
        api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
        with pytest.raises(ValetudoApiError, match="500"):
            await api.get_map()
        assert session.call_count[("GET", MAP_URL)] == 1

    _run(_body)


@case("F38-S06")
def _(ctx):
    async def _body() -> None:
        session = FakeSession()
        session.add("GET", MAP_URL, exception=ClientError("boom"))
        api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
        with pytest.raises(ValetudoApiError, match="after 3 attempts"):
            await api.get_map()
        assert session.call_count[("GET", MAP_URL)] == 3

    _run(_body)


@case("F38-S07")
def _(ctx):
    goal, source = select_dock_goal_live_cm(
        live_charger_cm=None,
        live_chargers_cm=[],
        golden_charger_cm=None,
        apply_golden_to_live=lambda x, y: (x, y),
    )
    assert goal is None
    assert source == "none"
    assert DEFAULT_DOCK_SEARCH_OFFSET_CM == 40.0
    ring = dock_search_ring_cm((0.0, 0.0))
    assert len(ring) == 4
    assert set(ring) == {(40.0, 0.0), (0.0, 40.0), (-40.0, 0.0), (0.0, -40.0)}


@case("F38-S08")
def _(ctx):
    goal, source = select_dock_goal_live_cm(
        golden_charger_cm=(1.0, 2.0),
        apply_golden_to_live=None,
    )
    assert goal is None
    assert source == "none"
    # No live floor under any ring point → empty candidate list (fail before drive).
    empty = keep_points_near_floor(
        dock_search_ring_cm((500.0, 500.0)),
        snap_fn=lambda _p: None,
    )
    assert empty == []


@case("F38-S09")
def _(ctx):
    payload = build_voice_status(robot_state="idle", floor_hint="Obergeschoss")
    assert "Mission" not in payload["voice_status"]
    assert payload["rooms_done"] == []
    assert payload["rooms_open"] == []
    assert payload["mission_name"] is None


@case("F38-S10")
def _(ctx):
    text = format_voice_status_sentence(
        robot_state="idle",
        rooms_done=[],
        rooms_open=[],
        rooms_failed=[],
    )
    assert "Fertig:" not in text
    assert "Offen:" not in text
    assert "Fehlgeschlagen:" not in text


@case("F38-S11")
def _(ctx):
    text = format_voice_status_sentence(
        robot_state="error",
        rooms_failed=["Bad"],
    )
    assert "Fehlgeschlagen: Bad." in text


@case("F38-S12")
def _(ctx):
    rooms = [_room("flur")]
    found, missing = resolve_room_refs(rooms, ["keller"])
    assert found == []
    assert missing == ["keller"]


@case("F38-S13")
def _(ctx):
    rooms = [_room("wet_room", "Wet room")]
    found, missing = resolve_room_refs(rooms, ["wet"])
    assert found == []
    assert missing == ["wet"]


@case("F38-S14")
def _(ctx):
    assert RETRY_BACKOFFS_S == (0.4, 0.8, 1.6)
    assert MAX_REQUEST_ATTEMPTS == 3


@case("F38-S15")
def _(ctx):
    async def _body() -> None:
        session = FakeSession()
        session.add("GET", MAP_URL, exception=asyncio.TimeoutError("x"))
        api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
        with pytest.raises(ValetudoApiError, match=r"GET /api/v2/robot/state/map"):
            await api.get_map()

    _run(_body)


@case("F38-S16")
def _(ctx):
    assert is_transient_http_error(422, "timeout") is False


@case("F38-S17")
def _(ctx):
    goal, source = select_dock_goal_live_cm(
        live_charger_cm=None,
        live_chargers_cm=[(5.0, 6.0), (7.0, 8.0)],
    )
    assert goal == (5.0, 6.0)
    assert source == "live_chargers"


@case("F38-S18")
def _(ctx):
    payload = build_voice_status(robot_state="idle", battery_percent=None)
    assert payload["battery_percent"] is None
    assert "Akku" not in payload["voice_status"]


@case("F38-S19")
def _(ctx):
    payload = build_voice_status(
        session_phase="navigating",
        session_label="Driving to target…",
        robot_state="going",
    )
    assert payload["session_phase"] == "navigating"
    assert payload["session_label"] == "Driving to target…"


@case("F38-S20")
def _(ctx):
    goal, source = select_dock_goal_live_cm(live_chargers_cm=[(3.0, 4.0)])
    assert source == "live_chargers"
    assert goal == (3.0, 4.0)
    assert DEFAULT_DOCK_HANDOFF_CM == 200.0
    ok_over, dist_over = should_native_dock_handoff(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[(201.0, 0.0)],
        within_cm=DEFAULT_DOCK_HANDOFF_CM,
    )
    assert ok_over is False
    assert dist_over == pytest.approx(201.0)
    ok_eq, dist_eq = should_native_dock_handoff(
        robot_cm=(0.0, 0.0),
        live_chargers_cm=[(200.0, 0.0)],
        within_cm=DEFAULT_DOCK_HANDOFF_CM,
    )
    assert ok_eq is True
    assert dist_eq == pytest.approx(200.0)
    ok_no_live, dist_no = should_native_dock_handoff(
        robot_cm=(0.0, 0.0),
        live_charger_cm=None,
        live_chargers_cm=[],
        within_cm=DEFAULT_DOCK_HANDOFF_CM,
    )
    assert ok_no_live is False
    assert dist_no is None
    from pathlib import Path

    coord = (
        Path(__file__).resolve().parents[2]
        / "custom_components/robots_second_brain/coordinator.py"
    ).read_text(encoding="utf-8")
    assert "Dock not in live map after search" in coord
    assert "basic_control(\"home\")" in coord or "basic_control('home')" in coord
    # Blind home-after-wait path must be gone.
    assert "_async_wait_for_live_dock_home" not in coord


@case("F38-S21")
def _(ctx):
    assert is_transient_http_error(500, "TIMEOUT while waiting") is True
    assert is_transient_http_error(500, "MiIoTiMeOuT") is True


@case("F38-S22")
def _(ctx):
    assert is_transient_http_error(501, "timeout") is False


@case("F38-S23")
def _(ctx):
    text = format_voice_status_sentence(floor_hint="Obergeschoss", robot_state="docked")
    assert text.startswith("Staubsauger Obergeschoss:")


@case("F38-S24")
def _(ctx):
    # Name match wins: room named "hall" before another labeled "hall".
    rooms = [_room("hall", "Corridor"), _room("other", "hall")]
    found, missing = resolve_room_refs(rooms, ["hall"])
    assert missing == []
    assert len(found) == 1
    assert found[0].name == "hall"


@case("F38-S25")
def _(ctx):
    from tests.katalog_registry import REGISTRY

    ids = [f"F38-G{i:02d}" for i in range(1, 11)] + [
        f"F38-S{i:02d}" for i in range(1, 26)
    ]
    missing = [i for i in ids if i not in REGISTRY]
    assert not missing, missing


def test_rooms_from_mission_work_labels() -> None:
    done, open_, failed = rooms_from_mission_work(
        [
            {"room_id": "a", "state": "done"},
            {"room_id": "b", "state": "pending"},
            {"room_id": "c", "state": "blocked"},
        ],
        label_by_id={"a": "room_a", "b": "hall", "c": "room_b"},
    )
    assert done == ["room_a"]
    assert open_ == ["hall"]
    assert failed == ["room_b"]


def test_resolve_via_simple_namespace() -> None:
    rooms = [SimpleNamespace(name="x", label="Ypsilon")]
    found, missing = resolve_room_refs(rooms, ["ypsilon"])
    assert missing == []
    assert found[0].name == "x"
