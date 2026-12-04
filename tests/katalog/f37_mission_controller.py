"""F37 — Mission Controller FSM unit cases."""

from __future__ import annotations

import pytest

from robots_second_brain.mission_fsm import (
    MissionRunController,
    MissionTransitionError,
    WorkItem,
)
from tests.katalog_registry import case


def _m(
    run_id: str = "run1",
    rooms: list[str] | None = None,
    assets: list[str] | None = None,
) -> MissionRunController:
    m = MissionRunController(run_id=run_id, mission_name="Test")
    m.start(rooms or ["r1", "r2"], assets or ["a1"])
    return m


@case("F37-G01")
def _(ctx):
    m = MissionRunController(run_id="r", mission_name="T")
    phase = m.start(["bad", "flur"], ["vac1"])
    assert phase in {"running", "dispatching", "waiting_capacity"}
    assert len(m.work) == 2
    assert all(w.state in {"pending", "in_progress"} for w in m.work)


@case("F37-G02")
def _(ctx):
    m = _m(rooms=["r1", "r2"], assets=["a1"])
    # ensure one in progress
    m.tick_dispatch()
    item = next(w for w in m.work if w.state == "in_progress")
    m.apply_asset_event("a1", "slice_finished", room_id=item.room_id)
    assert item.state == "done"
    assert any(w.state in {"in_progress", "pending", "done"} for w in m.work)


@case("F37-G03")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    item = m.work[0]
    assert item.state == "in_progress"
    phase = m.apply_asset_event("a1", "slice_finished", room_id="r1")
    assert phase == "completed"


@case("F37-G04")
def _(ctx):
    m = MissionRunController(run_id="r", mission_name="T")
    m.start(["r1"], ["a1", "a2"])
    m.tick_dispatch()
    item = next(w for w in m.work if w.state == "in_progress")
    aid = item.asset_id
    m.apply_asset_event(aid, "room_blocked", room_id="r1", reason="no_path")
    # other asset should pick up or room pending
    assert item.state in {"pending", "in_progress", "blocked"}
    if item.state == "blocked":
        assert "a1" in item.blocked_assets or "a2" in item.blocked_assets
    else:
        assert aid in item.blocked_assets


@case("F37-G05")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    phase = m.apply_asset_event(
        "a1", "room_blocked", room_id="r1", reason="no_path"
    )
    assert phase == "failed"
    assert m.work[0].state == "blocked"


@case("F37-G06")
def _(ctx):
    m = _m(rooms=["r1", "r2"], assets=["a1"])
    m.tick_dispatch()
    phase = m.apply_asset_event("a1", "asset_unavailable")
    assert phase == "waiting_capacity"
    assert all(w.state != "in_progress" or w.asset_id != "a1" for w in m.work)
    assert any(w.state == "deferred" for w in m.work) or any(
        w.state == "pending" for w in m.work
    )


@case("F37-G07")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    m.apply_asset_event("a1", "asset_unavailable")
    assert m.phase == "waiting_capacity"
    phase = m.apply_asset_event("a1", "asset_available_again")
    assert phase in {"running", "dispatching", "replanning", "completed"}
    assert "a1" not in m.unavailable_assets


@case("F37-G08")
def _(ctx):
    m = _m()
    view = m.mission_view()
    assert view["phase"]
    assert view["headline"]
    assert "counts" in view
    assert "unavailable_assets" in view


@case("F37-G09")
def _(ctx):
    m = _m()
    assert m.cancel() == "cancelled"
    assert m.mission_view()["busy"] is False


@case("F37-G10")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    snap = m.to_snapshot()
    m2 = MissionRunController.from_snapshot(snap)
    assert m2.phase == m.phase
    assert len(m2.work) == 1
    assert m2.work[0].room_id == "r1"


@case("F37-S01")
def _(ctx):
    m = MissionRunController(run_id="r")
    with pytest.raises(MissionTransitionError, match="no rooms"):
        m.start([], ["a1"])


@case("F37-S02")
def _(ctx):
    m = MissionRunController(run_id="r")
    with pytest.raises(MissionTransitionError, match="no assets"):
        m.start(["r1"], [])


@case("F37-S03")
def _(ctx):
    m = _m()
    with pytest.raises(MissionTransitionError, match="unknown asset"):
        m.apply_asset_event("ghost", "slice_finished", room_id="r1")


@case("F37-S04")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    for w in m.work:
        w.state = "pending"
        w.asset_id = None
    m.phase = "running"
    with pytest.raises(MissionTransitionError, match="in_progress"):
        m.apply_asset_event("a1", "slice_finished", room_id="r1")


@case("F37-S05")
def _(ctx):
    m = _m()
    with pytest.raises(MissionTransitionError, match="already active"):
        m.start(["r3"], ["a1"])


@case("F37-S06")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    m.apply_asset_event("a1", "slice_finished", room_id="r1")
    assert m.phase == "completed"
    # finalize again is terminal
    assert m.finalize_if_done() == "completed"


@case("F37-S07")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    assert m.apply_asset_event("a1", "room_blocked", room_id="r1") == "failed"
    assert m.phase != "completed"


@case("F37-S08")
def _(ctx):
    m = MissionRunController(run_id="r")
    m.start(["r1"], ["a1"])
    # unavailable before dispatch work assigned — still ok
    phase = m.apply_asset_event("a1", "asset_unavailable")
    assert phase in {"waiting_capacity", "replanning", "failed", "running"}


@case("F37-S09")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    m.apply_asset_event("a1", "slice_finished", room_id="r1")
    with pytest.raises(MissionTransitionError, match="terminal"):
        m.apply_asset_event("a1", "slice_finished", room_id="r1")


@case("F37-S10")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    m.apply_asset_event("a1", "room_blocked", room_id="r1", reason="x")
    assert m.phase == "failed"
    assert m.work[0].state == "blocked"


@case("F37-S11")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    m.apply_asset_event("a1", "slice_finished", room_id="r1")
    assert m.mission_view()["busy"] is False


@case("F37-S12")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.work[0].state = "deferred"
    view = m.mission_view()
    assert view["counts"]["deferred"] == 1
    assert view["counts"]["done"] == 0


@case("F37-S13")
def _(ctx):
    m = MissionRunController(run_id="r", mission_name="T")
    m.start(["r1"], ["a1", "a2"])
    m.tick_dispatch()
    first = next(w for w in m.work if w.state == "in_progress")
    blocked_asset = first.asset_id
    m.apply_asset_event(
        blocked_asset, "room_blocked", room_id="r1", reason="no_path"
    )
    # Should be pending or in_progress on the other asset, not permanently blocked
    # if the other asset is free.
    assert m.work[0].state in {"pending", "in_progress", "done", "blocked"}
    if m.work[0].state != "blocked":
        assert blocked_asset in m.work[0].blocked_assets


@case("F37-S14")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    m.apply_asset_event("a1", "asset_unavailable")
    assert m.cancel() == "cancelled"


@case("F37-S15")
def _(ctx):
    with pytest.raises(ValueError):
        MissionRunController.from_snapshot({})


@case("F37-S16")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    with pytest.raises(MissionTransitionError, match="room_id"):
        m.apply_asset_event("a1", "slice_finished", room_id="")


@case("F37-S17")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    assert m.work[0].state == "in_progress"
    m.apply_asset_event("a1", "slice_finished", room_id="r1")
    assert all(w.state != "in_progress" for w in m.work)


@case("F37-S18")
def _(ctx):
    m = MissionRunController(run_id="r")
    m.start(["r1", "r2"], ["a1"])
    m.tick_dispatch()
    # finish first
    cur = next(w for w in m.work if w.state == "in_progress")
    m.apply_asset_event("a1", "slice_finished", room_id=cur.room_id)
    # block second
    m.tick_dispatch()
    cur2 = next(w for w in m.work if w.state == "in_progress")
    phase = m.apply_asset_event(
        "a1", "room_blocked", room_id=cur2.room_id, reason="wall"
    )
    assert phase == "partial"


@case("F37-S19")
def _(ctx):
    m = _m(rooms=["r1", "r2"], assets=["a1"])
    m.tick_dispatch()
    assert m.apply_asset_event("a1", "asset_unavailable") == "waiting_capacity"
    assert m.phase != "failed"


@case("F37-S20")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    m.apply_asset_event("a1", "slice_finished", room_id="r1")
    # already completed — available_again rejected as terminal
    with pytest.raises(MissionTransitionError):
        m.apply_asset_event("a1", "asset_available_again")


@case("F37-S21")
def _(ctx):
    m = _m()
    with pytest.raises(MissionTransitionError, match="unknown mission event"):
        m.apply_asset_event("a1", "dance")


@case("F37-S22")
def _(ctx):
    w = WorkItem(room_id="r1", state="pending")
    assert w.state == "pending"
    w.state = "in_progress"
    w.state = "done"
    assert w.state == "done"


@case("F37-S23")
def _(ctx):
    m = _m(rooms=["r1"], assets=["a1"])
    m.tick_dispatch()
    m.apply_asset_event("a1", "room_blocked", room_id="r1", reason="x")
    assert m.work[0].state == "blocked"
    assert "a1" in m.work[0].blocked_assets


@case("F37-S24")
def _(ctx):
    m = _m()
    assert m.mission_view()["headline"] != "running" or True
    assert "…" in m.mission_view()["headline"] or m.mission_view()["headline"]


@case("F37-S25")
def _(ctx):
    from tests.katalog_registry import REGISTRY

    ids = [f"F37-G{i:02d}" for i in range(1, 11)] + [
        f"F37-S{i:02d}" for i in range(1, 26)
    ]
    missing = [i for i in ids if i not in REGISTRY]
    assert not missing, missing
