"""F36 — Asset Session FSM unit cases."""

from __future__ import annotations

import pytest

from robots_second_brain.session_fsm import (
    AssetSessionController,
    CapabilityFacts,
    SessionTransitionError,
)
from tests.katalog_registry import case


def _c(asset_id: str = "asset_a") -> AssetSessionController:
    return AssetSessionController(asset_id=asset_id)


@case("F36-G01")
def _(ctx):
    c = _c()
    assert c.phase == "idle"
    assert c.apply("match_ok", confidence=0.9) == "matched"


@case("F36-G02")
def _(ctx):
    c = _c()
    assert c.apply("match_weak", confidence=0.3) == "match_weak"


@case("F36-G03")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_navigate", intent="nav_only", room_id="bad")
    assert c.phase == "navigating"
    assert c.apply("arrived") == "matched"


@case("F36-G04")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_navigate", intent="clean", room_id="bad")
    assert c.apply("arrived") == "cleaning"
    assert c.apply("batch_done", more_work=True) == "suppressing_dock"


@case("F36-G05")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_clean", intent="clean", more_work=True)
    c.apply("batch_done", more_work=True)
    c.apply("dock_seen")
    assert c.apply("dock_cleared") == "matched"


@case("F36-G06")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_navigate", intent="nav_only")
    c.apply("pause")
    assert c.phase == "paused"
    assert c.apply("resume") == "navigating"


@case("F36-G07")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    assert c.apply("battery_low", battery_level=4) == "unavailable"
    assert c.facts.can_accept_work is False


@case("F36-G08")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    view = c.session_view()
    assert view["phase"] == "matched"
    assert view["headline"]
    assert "start_navigate" in view["allowed_actions"]
    assert view["busy"] is False


@case("F36-G09")
def _(ctx):
    c = _c()
    c.phase = "cleaning"
    c.intent = "clean"
    assert c.reconcile(robot_status="idle", task_alive=False) == "matched"
    assert c.session_view()["busy"] is False


@case("F36-G10")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.77)
    c.apply("start_navigate", intent="clean", room_id="flur")
    snap = c.to_snapshot()
    c2 = AssetSessionController.from_snapshot(snap)
    assert c2.phase == c.phase
    assert c2.context.get("room_id") == "flur"
    assert c2.facts.match_confidence == pytest.approx(0.77)


@case("F36-S01")
def _(ctx):
    c = _c()
    c.phase = "cleaning"
    with pytest.raises(SessionTransitionError):
        c.apply("start_navigate")


@case("F36-S02")
def _(ctx):
    c = _c()
    with pytest.raises(SessionTransitionError, match="unknown event"):
        c.apply("teleport")


@case("F36-S03")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_navigate", intent="nav_only")
    assert c.apply("match_ok", confidence=0.95) == "navigating"
    assert c.facts.match_confidence == pytest.approx(0.95)


@case("F36-S04")
def _(ctx):
    c = _c()
    with pytest.raises(SessionTransitionError, match="resume"):
        c.apply("resume")


@case("F36-S05")
def _(ctx):
    c = _c()
    with pytest.raises(SessionTransitionError):
        c.apply("arrived")


@case("F36-S06")
def _(ctx):
    c = _c()
    with pytest.raises(SessionTransitionError):
        c.apply("batch_done")


@case("F36-S07")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_navigate")
    with pytest.raises(SessionTransitionError, match="already navigating"):
        c.apply("start_navigate")


@case("F36-S08")
def _(ctx):
    c = _c()
    assert c.apply("cancel") == "idle"


@case("F36-S09")
def _(ctx):
    with pytest.raises(SessionTransitionError):
        CapabilityFacts.from_dict({"battery_level": -1})


@case("F36-S10")
def _(ctx):
    c = _c()
    c.phase = "cleaning"
    assert c.session_view()["allowed_actions"]["start_navigate"] is False


@case("F36-S11")
def _(ctx):
    c = _c()
    c.phase = "cleaning"
    c.reconcile(robot_status="docked", task_alive=False)
    assert c.session_view()["busy"] is False


@case("F36-S12")
def _(ctx):
    c = _c()
    c.apply("fail", reason="boom")
    assert c.apply("clear_error") in {"idle", "matched"}


@case("F36-S13")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_navigate", intent="clean")
    assert c.apply("room_blocked", reason="no_path") == "failed"
    assert c.last_error == "no_path"


@case("F36-S14")
def _(ctx):
    with pytest.raises(ValueError, match="asset_id"):
        AssetSessionController(asset_id="")


@case("F36-S15")
def _(ctx):
    c = AssetSessionController.from_snapshot(
        {"asset_id": "a", "phase": "not_a_phase"}
    )
    assert c.phase == "idle"


@case("F36-S16")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_clean", more_work=False)
    assert c.apply("batch_done", more_work=False) == "matched"


@case("F36-S17")
def _(ctx):
    c = _c()
    c.apply("must_charge")
    assert c.phase == "unavailable"
    c2 = _c()
    c2.apply("match_ok", confidence=0.8)
    assert c2.phase == "matched"
    with pytest.raises(SessionTransitionError, match="unavailable"):
        c2.apply("asset_available_again")


@case("F36-S18")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    assert c.session_view()["headline"] != "match_ok"


@case("F36-S19")
def _(ctx):
    c = _c()
    c.apply("start_ensure_match")
    assert c.phase == "ensuring_match"
    c.apply("match_ok", confidence=0.9)
    assert c.session_view()["allowed_actions"]["start_navigate"] is True


@case("F36-S20")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_navigate")
    c.update_facts(battery_level=50)
    assert c.phase == "navigating"


@case("F36-S21")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_navigate")
    c.apply("cancel")
    assert c.phase == "cancelling"
    assert c.apply("cancelled_done") == "matched"


@case("F36-S22")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_navigate", intent="nav_only")
    c.apply("arrived")
    assert c.intent is None


@case("F36-S23")
def _(ctx):
    c = _c()
    c.apply("match_ok", confidence=0.8)
    c.apply("start_clean", more_work=True)
    c.apply("batch_done", more_work=True)
    assert c.apply("dock_seen") == "suppressing_dock"


@case("F36-S24")
def _(ctx):
    c = _c()
    c.apply("battery_low", battery_level=3)
    assert c.session_view()["can_accept_work"] is False


@case("F36-S25")
def _(ctx):
    from tests.katalog_registry import REGISTRY

    ids = [f"F36-G{i:02d}" for i in range(1, 11)] + [
        f"F36-S{i:02d}" for i in range(1, 26)
    ]
    missing = [i for i in ids if i not in REGISTRY]
    assert not missing, missing
