"""F43 — Thin Integration Proxy (HA hands)."""

from __future__ import annotations

from pathlib import Path

import pytest

from rsb_core.addon_api import CommandError
from rsb_core.ha_proxy import (
    CARD_CUSTOM_ELEMENT,
    STABLE_SERVICES,
    AddonProxy,
    ProxyConfig,
    ValetudoExecutor,
)
from rsb_core.robot_io import FakeRobotIO
from tests.katalog_registry import case

ROOT = Path(__file__).resolve().parents[2]


def _proxy(**kwargs) -> AddonProxy:
    cfg = ProxyConfig(
        valetudo_host="http://valetudo.test",
        valetudo_username="user",
        valetudo_password="secret-pass",
        vacuum_entity_id="vacuum.v1",
        **kwargs,
    )
    return AddonProxy(config=cfg)


@case("F43-G01")
def _(ctx):
    p = _proxy()
    res = p.call_service("navigate_to_point", {"x_cm": 5, "y_cm": 6})
    assert res["started"] is True


@case("F43-G02")
def _(ctx):
    p = _proxy()
    res = p.call_service("cancel_navigation")
    assert res["cancelled"] is True


@case("F43-G03")
def _(ctx):
    ed = _proxy().get_editor()
    assert "session" in ed
    assert "has_golden" in ed


@case("F43-G04")
def _(ctx):
    p = _proxy()
    p.apply_state_feed({"session": {"phase": "navigating"}})
    assert p.entity_state["phase"] == "navigating"


@case("F43-G05")
def _(ctx):
    import asyncio

    p = _proxy()

    async def _body():
        assert p.executor is not None
        res = await p.executor.handle_op({"op": "get_map", "payload": {}})
        assert "layers" in res["map"]

    asyncio.run(_body())


@case("F43-G06")
def _(ctx):
    import asyncio

    p = _proxy()

    async def _body():
        assert p.executor is not None
        await p.executor.handle_op(
            {"op": "goto", "payload": {"x_cm": 3, "y_cm": 4}}
        )
        assert p.executor.calls[-1]["op"] == "goto"

    asyncio.run(_body())


@case("F43-G07")
def _(ctx):
    import asyncio

    robot = FakeRobotIO()
    robot.state_value = "going"
    robot.stubborn_after_stop = True
    ex = ValetudoExecutor(robot=robot)

    async def _body():
        await ex.handle_op({"op": "clear_motion", "payload": {"only_returning": False}})
        assert await robot.get_state() == "paused"

    asyncio.run(_body())


@case("F43-G08")
def _(ctx):
    cfg = ProxyConfig(
        valetudo_host="h",
        valetudo_username="u",
        valetudo_password="p",
        vacuum_entity_id="vacuum.x",
        addon_url="http://127.0.0.1:9",
        addon_token="t",
    )
    assert cfg.valetudo_host and cfg.addon_url


@case("F43-G09")
def _(ctx):
    p = _proxy()
    p.bridge.hub.disconnect(fail_safe=False)
    with pytest.raises(CommandError) as ei:
        p.call_service("cancel_navigation")
    assert ei.value.status == 503
    assert p.entity_state.get("phase") == "unavailable"


@case("F43-G10")
def _(ctx):
    assert "navigate_to_point" in STABLE_SERVICES
    assert "return_to_dock" in STABLE_SERVICES
    assert "cancel_navigation" in STABLE_SERVICES


@case("F43-S01")
def _(ctx):
    p = _proxy()
    p.unload()
    with pytest.raises(CommandError):
        p.call_service("navigate_to_point", {"x_cm": 1, "y_cm": 1})


@case("F43-S02")
def _(ctx):
    with pytest.raises(ValueError):
        ProxyConfig(
            valetudo_host="h",
            valetudo_username="u",
            valetudo_password="p",
            vacuum_entity_id="vacuum.x",
            addon_url=None,
        ).validate()


@case("F43-S03")
def _(ctx):
    import asyncio
    from rsb_core.bridge import BridgeError

    p = _proxy()
    # Valetudo/robot fails, addon still up
    p.executor.robot.fail_unavailable = True  # type: ignore[union-attr]

    async def _body():
        with pytest.raises(BridgeError):
            await p.executor.handle_op({"op": "get_map", "payload": {}})

    asyncio.run(_body())
    # User-facing state still readable from addon
    assert "session" in p.addon.get_state()


@case("F43-S04")
def _(ctx):
    p = _proxy()
    p.call_service("navigate_to_point", {"x_cm": 1, "y_cm": 1})
    p.call_service("cancel_navigation")
    # Both went through addon — no local dual execution marker needed.
    assert p.addon.session["phase"] == "idle"


@case("F43-S05")
def _(ctx):
    p = _proxy()
    p.entity_state = {"phase": "navigating"}
    p.apply_state_feed({"broken": True})
    assert p.entity_state["phase"] == "navigating"


@case("F43-S06")
def _(ctx):
    p = _proxy()
    p.addon = None
    p.bridge.hub.disconnect(fail_safe=False)
    with pytest.raises(CommandError) as ei:
        p.get_editor()
    assert ei.value.status == 503


@case("F43-S07")
def _(ctx):
    import asyncio
    from rsb_core.bridge import BridgeError

    p = _proxy()

    async def _body():
        with pytest.raises(BridgeError) as ei:
            await p.executor.handle_op({"op": "fly", "payload": {}})
        assert ei.value.code == "rejected"

    asyncio.run(_body())


@case("F43-S08")
def _(ctx):
    p = _proxy()
    text = p.redact("password=secret-pass token=cmd-token")
    assert "secret-pass" not in text
    assert "***" in text


@case("F43-S09")
def _(ctx):
    p = _proxy()
    p.unload()
    assert p.unloaded is True
    assert "stop" in p.bridge.hub.fail_safe_stops


@case("F43-S10")
def _(ctx):
    p = _proxy()
    p.reload_options(addon_token="new-token", bridge_token="new-bridge")
    assert p.config.addon_token == "new-token"
    assert p.bridge.hub.connected is True


@case("F43-S11")
def _(ctx):
    with pytest.raises(ValueError):
        ProxyConfig(
            valetudo_host="h",
            valetudo_username="u",
            valetudo_password="p",
            vacuum_entity_id="",
        ).validate()


@case("F43-S12")
def _(ctx):
    a = _proxy(bridge_token="t-a")
    b = _proxy(bridge_token="t-b")
    assert a.config.bridge_token != b.config.bridge_token


@case("F43-S13")
def _(ctx):
    services = (ROOT / "custom_components/robots_second_brain/services.yaml").read_text(
        encoding="utf-8"
    )
    assert "navigate_to_point" in services
    assert "return_to_dock" in services


@case("F43-S14")
def _(ctx):
    const = (ROOT / "custom_components/robots_second_brain/const.py").read_text(
        encoding="utf-8"
    )
    assert "CONF_BRAIN_MODE" not in const
    assert "brain_mode" not in const
    coord = (ROOT / "custom_components/robots_second_brain/coordinator.py").read_text(
        encoding="utf-8"
    )
    # Live-Matching goes through Addon ingest (no local GPU rematch gate).
    assert "_async_editor_rematch" in coord
    assert "ingest_live" in coord
    assert "MatchOrchestrator" not in coord


@case("F43-S15")
def _(ctx):
    p = _proxy()
    assert not hasattr(p, "call_match")
    # Throttle / warm orchestration belongs to Addon MatchOrchestrator.
    from rsb_core.match_throttle import MatchOrchestrator

    assert MatchOrchestrator is not None
    addon_src = (ROOT / "rsb_core/addon_api.py").read_text(encoding="utf-8")
    assert "MatchOrchestrator" in addon_src
    assert "ingest_live" in addon_src


@case("F43-S16")
def _(ctx):
    # Fake-Addon + Fake-Valetudo path works in unit runner.
    p = _proxy()
    assert p.call_service("return_to_dock")["started"] is True


@case("F43-S17")
def _(ctx):
    assert CARD_CUSTOM_ELEMENT == "robots-second-brain-card"
    card = ROOT / "custom_components/robots_second_brain/www/robots-second-brain-card.js"
    assert card.is_file()


@case("F43-S18")
def _(ctx):
    p = _proxy()
    res = p.call_service("return_to_dock")
    assert res["started"] is True
    # Must not flip robot to returning via native home in executor for this service.
    assert p.executor.calls == [] or p.executor.calls[-1]["op"] != "basic_control"


@case("F43-S19")
def _(ctx):
    assert "pause_action" in STABLE_SERVICES
    assert "resume_action" in STABLE_SERVICES


@case("F43-S20")
def _(ctx):
    # Migration default: addon_url present on ProxyConfig
    cfg = ProxyConfig(
        valetudo_host="h",
        valetudo_username="u",
        valetudo_password="p",
        vacuum_entity_id="vacuum.x",
    )
    assert cfg.addon_url


@case("F43-S21")
def _(ctx):
    # Optional discovery: empty url rejected until discovery fills it.
    with pytest.raises(ValueError):
        ProxyConfig(
            valetudo_host="h",
            valetudo_username="u",
            valetudo_password="p",
            vacuum_entity_id="vacuum.x",
            addon_url="",
        ).validate()


@case("F43-S22")
def _(ctx):
    p = _proxy()
    p.reload_options()
    assert p.max_reconnect_backoff_s == 30.0
    assert p.reconnect_attempts >= 1


@case("F43-S23")
def _(ctx):
    import rsb_core.ha_proxy as mod

    assert hasattr(mod, "AddonProxy")
    assert hasattr(mod, "ValetudoExecutor")
    assert hasattr(mod, "ProxyConfig")


@case("F43-S24")
def _(ctx):
    manifest = (
        ROOT / "custom_components/robots_second_brain/manifest.json"
    ).read_text(encoding="utf-8")
    assert "version" in manifest


@case("F43-S25")
def _(ctx):
    from tests.katalog_registry import REGISTRY

    for n in range(1, 11):
        assert f"F43-G{n:02d}" in REGISTRY
    for n in range(1, 26):
        assert f"F43-S{n:02d}" in REGISTRY
