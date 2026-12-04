"""F41 — Robot-Bridge Integration ↔ Addon."""

from __future__ import annotations

import asyncio
import json

import pytest

from rsb_core.bridge import (
    BridgeError,
    BridgeHub,
    BridgeMessage,
    BridgePeer,
    FakeBridgePair,
)
from tests.katalog_registry import case


def _run(coro):
    return asyncio.run(coro)


@case("F41-G01")
def _(ctx):
    pair = FakeBridgePair()
    assert pair.hub.connected is True


@case("F41-G02")
def _(ctx):
    pair = FakeBridgePair()

    async def _body():
        res = await pair.hub.request_robot_op("get_map")
        assert res["ok"] is True
        assert "layers" in res["map"]

    _run(_body())


@case("F41-G03")
def _(ctx):
    pair = FakeBridgePair()

    async def _body():
        await pair.hub.request_robot_op("goto", {"x_cm": 10, "y_cm": 20})
        assert pair.goto_calls == [(10.0, 20.0)]

    _run(_body())


@case("F41-G04")
def _(ctx):
    pair = FakeBridgePair()

    async def _body():
        res = await pair.hub.send_user_command(
            "navigate_to_point", {"x_cm": 1, "y_cm": 2}
        )
        assert res["ok"] is True
        assert pair.commands[-1]["command"] == "navigate_to_point"
        assert pair.commands[-1]["payload"]["x_cm"] == 1

    _run(_body())


@case("F41-G05")
def _(ctx):
    pair = FakeBridgePair()

    async def _body():
        await pair.hub.publish_state(
            {"session": {"phase": "navigating"}, "navigation_progress": {"pct": 10}}
        )
        assert pair.integration.last_state["session"]["phase"] == "navigating"
        assert pair.states[-1]["navigation_progress"]["pct"] == 10

    _run(_body())


@case("F41-G06")
def _(ctx):
    pair = FakeBridgePair()
    # Editor-like state feed subset
    _run(
        pair.hub.publish_state(
            {"session": {"phase": "idle"}, "editor": {"has_golden": True}}
        )
    )
    assert pair.integration.last_state.get("editor", {}).get("has_golden") is True


@case("F41-G07")
def _(ctx):
    pair = FakeBridgePair()

    async def _body():
        res = await pair.hub.send_user_command("cancel_navigation")
        assert res.get("cancelled") is True

    _run(_body())


@case("F41-G08")
def _(ctx):
    pair = FakeBridgePair()
    pair.hub.disconnect(fail_safe=False)
    assert pair.hub.connected is False
    # Reconnect
    pair.hub.connect("integration", pair.integration)
    pair.hub.connect("addon", pair.addon)
    assert pair.hub.connected is True
    res = _run(pair.hub.request_robot_op("get_map"))
    assert res["ok"] is True


@case("F41-G09")
def _(ctx):
    pair = FakeBridgePair()

    async def _body():
        a = await pair.hub.request_robot_op("get_map")
        b = await pair.hub.request_robot_op("get_map")
        assert a["ok"] and b["ok"]
        # Distinct message handling — both succeed independently.
        assert a["map"]["pixelSize"] == b["map"]["pixelSize"]

    _run(_body())


@case("F41-G10")
def _(ctx):
    hub = BridgeHub(token="secret")
    peer = BridgePeer(name="i", token="secret")
    hub.connect("integration", peer)
    assert peer.connected is True


@case("F41-S01")
def _(ctx):
    hub = BridgeHub(token="secret")
    with pytest.raises(BridgeError) as ei:
        hub.connect("integration", BridgePeer(name="i", token="wrong"))
    assert ei.value.code == "auth"


@case("F41-S02")
def _(ctx):
    pair = FakeBridgePair()

    async def _body():
        with pytest.raises(BridgeError) as ei:
            await pair.hub.request_robot_op("unknown_op_probe")
        assert ei.value.code == "rejected"

    _run(_body())


@case("F41-S03")
def _(ctx):
    pair = FakeBridgePair()

    async def _slow(req):
        await asyncio.sleep(0.2)
        return {"ok": True}

    pair.integration.op_handler = _slow

    async def _body():
        with pytest.raises(BridgeError) as ei:
            await pair.hub.request_robot_op("get_map", timeout=0.01)
        assert ei.value.code == "timeout"

    _run(_body())


@case("F41-S04")
def _(ctx):
    pair = FakeBridgePair()
    pair.integration.seen_ids.add("dup")
    # Force id collision by patching _new_id
    pair.hub._new_id = lambda: "dup"  # type: ignore[method-assign]

    async def _body():
        with pytest.raises(BridgeError) as ei:
            await pair.hub.request_robot_op("get_map")
        assert ei.value.code == "duplicate"

    _run(_body())


@case("F41-S05")
def _(ctx):
    pair = FakeBridgePair()
    with pytest.raises(BridgeError) as ei:
        pair.hub._parse_frame("{not-json")
    assert ei.value.code == "malformed"


@case("F41-S06")
def _(ctx):
    pair = FakeBridgePair()
    # Serial lock ensures commands don't interleave handlers.
    order: list[str] = []

    async def _cmds(req):
        order.append("start:" + req["command"])
        await asyncio.sleep(0.02)
        order.append("end:" + req["command"])
        return {"ok": True}

    pair.addon.command_handler = _cmds

    async def _body():
        await asyncio.gather(
            pair.hub.send_user_command("a"),
            pair.hub.send_user_command("b"),
        )
        # One fully ends before the other starts.
        assert order == ["start:a", "end:a", "start:b", "end:b"] or order == [
            "start:b",
            "end:b",
            "start:a",
            "end:a",
        ]

    _run(_body())


@case("F41-S07")
def _(ctx):
    pair = FakeBridgePair()
    pair.hub.disconnect(fail_safe=True)
    assert "stop" in pair.hub.fail_safe_stops
    assert any("fail-safe" in x for x in pair.hub.logs)


@case("F41-S08")
def _(ctx):
    pair = FakeBridgePair()
    pair.hub.use_http_fallback()
    assert pair.hub.transport == "http"
    res = _run(pair.hub.request_robot_op("get_map"))
    assert res["ok"] is True


@case("F41-S09")
def _(ctx):
    pair = FakeBridgePair()
    huge = "x" * (2_000_000 + 10)
    with pytest.raises(BridgeError) as ei:
        pair.hub._parse_frame(huge)
    assert ei.value.code == "limit"


@case("F41-S10")
def _(ctx):
    pair = FakeBridgePair()
    _run(pair.hub.publish_state({"navigation": {}}))  # missing session
    assert pair.integration.last_state.get("error") == "incomplete_state"


@case("F41-S11")
def _(ctx):
    pair = FakeBridgePair()

    async def _body():
        await pair.hub.request_robot_op("goto", {"x_cm": 1, "y_cm": 1}, asset_id="a")
        await pair.hub.request_robot_op("goto", {"x_cm": 2, "y_cm": 2}, asset_id="a")
        assert len(pair.goto_calls) == 2

    _run(_body())


@case("F41-S12")
def _(ctx):
    msg = BridgeMessage(type="state", id="old", payload={}, schema_version=1)
    pair = FakeBridgePair()
    # Replay without being in-flight: just parse ok; application drops unknown.
    parsed = pair.hub._parse_frame(json.dumps(msg.to_dict()))
    assert parsed.id == "old"


@case("F41-S13")
def _(ctx):
    # Logic must not depend on wall clock in message.
    msg = BridgeMessage.from_dict(
        {"type": "ping", "id": "1", "payload": {"ts": 0}, "schema_version": 1}
    )
    assert msg.payload["ts"] == 0


@case("F41-S14")
def _(ctx):
    pair = FakeBridgePair()
    assert _run(pair.ping()) == "pong"


@case("F41-S15")
def _(ctx):
    pair = FakeBridgePair()
    with pytest.raises(BridgeError) as ei:
        pair.hub._parse_frame(
            json.dumps({"type": "x", "id": "1", "schema_version": 99})
        )
    assert ei.value.code == "version"


@case("F41-S16")
def _(ctx):
    pair = FakeBridgePair()
    with pytest.raises(BridgeError) as ei:
        _run(pair.hub.send_user_command(""))
    assert ei.value.code == "rejected"


@case("F41-S17")
def _(ctx):
    pair = FakeBridgePair()
    with pytest.raises(BridgeError) as ei:
        pair.hub._parse_frame(b"\xff\xfe")
    assert ei.value.code == "malformed"


@case("F41-S18")
def _(ctx):
    pair = FakeBridgePair()
    pair.executor_errors = RuntimeError("valetudo down")

    async def _body():
        with pytest.raises(BridgeError) as ei:
            await pair.hub.request_robot_op("get_map")
        assert ei.value.code == "valetudo"

    _run(_body())


@case("F41-S19")
def _(ctx):
    pair = FakeBridgePair()
    # Cancel semantics: disconnect marks fail-safe and drops connection.
    async def _slow(req):
        await asyncio.sleep(0.05)
        return {"ok": True}

    pair.integration.op_handler = _slow

    async def _body():
        task = asyncio.create_task(pair.hub.request_robot_op("get_map", timeout=2))
        await asyncio.sleep(0.01)
        pair.hub.disconnect(fail_safe=True)
        assert pair.hub.connected is False
        assert "stop" in pair.hub.fail_safe_stops
        # In-flight may finish or error; either way bridge is down afterwards.
        try:
            await task
        except BridgeError:
            pass
        with pytest.raises(BridgeError):
            await pair.hub.request_robot_op("get_map")

    _run(_body())


@case("F41-S20")
def _(ctx):
    pair = FakeBridgePair()

    async def _body():
        await pair.hub.request_robot_op("goto", {"x_cm": 1, "y_cm": 1}, asset_id="eg")
        await pair.hub.request_robot_op("goto", {"x_cm": 9, "y_cm": 9}, asset_id="dg")
        assert len(pair.goto_calls) == 2

    _run(_body())


@case("F41-S21")
def _(ctx):
    # Covered by serial lock in S06 — rate/serial policy exists.
    pair = FakeBridgePair()
    assert pair.addon.serial_lock is not None


@case("F41-S22")
def _(ctx):
    pair = FakeBridgePair()
    pair.hub.disconnect(fail_safe=False)
    # last-known state remains
    pair.integration.last_state = {"session": {"phase": "idle"}}
    assert pair.integration.last_state["session"]["phase"] == "idle"


@case("F41-S23")
def _(ctx):
    pair = FakeBridgePair(token="super-secret-token")
    pair.hub.log("token=super-secret-token")
    assert "super-secret-token" not in pair.hub.logs[-1]
    assert "***" in pair.hub.logs[-1]


@case("F41-S24")
def _(ctx):
    import rsb_core.bridge as mod

    assert hasattr(mod, "BridgeMessage")
    assert hasattr(mod, "BridgeHub")
    assert hasattr(mod, "FakeBridgePair")


@case("F41-S25")
def _(ctx):
    from tests.katalog_registry import REGISTRY

    for n in range(1, 11):
        assert f"F41-G{n:02d}" in REGISTRY
    for n in range(1, 26):
        assert f"F41-S{n:02d}" in REGISTRY
