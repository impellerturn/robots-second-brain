"""F39 — Sofort-Stop bei Abbruch + Routing-Neuplan bei Match-Drift."""

from __future__ import annotations

import asyncio
import math
from pathlib import Path

import pytest

from robots_second_brain.const import (
    DEFAULT_REROUTE_TRANSFORM_THETA_DEG,
    DEFAULT_REROUTE_TRANSFORM_XY_CM,
)
from robots_second_brain.navigation import NavigationController
from robots_second_brain.transform import MapTransform, transform_delta_exceeds
from robots_second_brain.valetudo_api import clear_robot_motion
from tests.fakes import FakeValetudoApi
from tests.katalog_registry import case

ROOT = Path(__file__).resolve().parents[2]
COORD_SRC = ROOT / "custom_components/robots_second_brain/coordinator.py"
NAV_SRC = ROOT / "custom_components/robots_second_brain/navigation.py"
SERVICES_SRC = ROOT / "custom_components/robots_second_brain/services.yaml"
MANIFEST_SRC = ROOT / "custom_components/robots_second_brain/manifest.json"


def _t(
    dx: float = 0.0,
    dy: float = 0.0,
    theta_deg: float = 0.0,
    conf: float = 0.9,
) -> MapTransform:
    return MapTransform(dx, dy, math.radians(theta_deg), conf)


# --- Gut -------------------------------------------------------------------


@case("F39-G01")
def _(ctx):
    a = _t(10, 20, 5.0)
    assert transform_delta_exceeds(a, a, xy_cm=30, theta_deg=4) is False


@case("F39-G02")
def _(ctx):
    base = _t(0, 0, 0)
    assert transform_delta_exceeds(base, _t(29, 0, 0), xy_cm=30, theta_deg=4) is False
    assert transform_delta_exceeds(base, _t(30, 0, 0), xy_cm=30, theta_deg=4) is True
    assert transform_delta_exceeds(base, _t(0, 40, 0), xy_cm=30, theta_deg=4) is True


@case("F39-G03")
def _(ctx):
    base = _t(0, 0, 0)
    assert transform_delta_exceeds(base, _t(0, 0, 3.0), xy_cm=30, theta_deg=4) is False
    assert transform_delta_exceeds(base, _t(0, 0, 4.0), xy_cm=30, theta_deg=4) is True


@case("F39-G04")
def _(ctx):
    a = _t(0, 0, 359.0)
    b = _t(0, 0, 1.0)  # shortest arc = 2°
    assert transform_delta_exceeds(a, b, xy_cm=30, theta_deg=4) is False


@case("F39-G05")
def _(ctx):
    assert transform_delta_exceeds(None, _t(), xy_cm=30, theta_deg=4) is True
    assert transform_delta_exceeds(_t(), None, xy_cm=30, theta_deg=4) is True


@case("F39-G06")
def _(ctx):
    async def _body() -> None:
        api = FakeValetudoApi()
        api.state_value = "going"
        api.stubborn_after_stop = True

        async def _sleep(_d: float) -> None:
            return None

        orig = asyncio.sleep
        asyncio.sleep = _sleep  # type: ignore[assignment]
        try:
            await clear_robot_motion(api, timeout=2.0, poll_s=0.0, reason="test")
        finally:
            asyncio.sleep = orig
        assert "stop" in api.basic_calls
        assert "pause" in api.basic_calls
        assert api.state_value == "paused"
        assert api.basic_calls.index("stop") < api.basic_calls.index("pause")

    asyncio.run(_body())


@case("F39-G07")
def _(ctx):
    text = NAV_SRC.read_text(encoding="utf-8")
    # Stop must appear before the rolling-loop cancel in cancel().
    # Signature may include kwargs (e.g. hold=); local ``task = self._task``.
    cancel_block = text.split("async def cancel(")[1].split("async def _rate_limited")[0]
    stop_pos = cancel_block.find('basic_control("stop")')
    task_pos = cancel_block.find("task.cancel()")
    assert stop_pos >= 0 and task_pos >= 0
    assert stop_pos < task_pos


@case("F39-G08")
def _(ctx):
    api = FakeValetudoApi()
    nav = NavigationController(api)  # type: ignore[arg-type]
    nav.set_map_fusion_context(None, _t(1, 2, 0))
    nav._route_transform = nav.planning_transform
    newer = _t(50, 0, 0)
    nav.update_planning_transform(newer)
    assert nav.planning_transform == newer
    assert nav._route_transform != newer  # route baseline unchanged until replan


@case("F39-G09")
def _(ctx):
    assert DEFAULT_REROUTE_TRANSFORM_XY_CM == 30.0
    assert DEFAULT_REROUTE_TRANSFORM_THETA_DEG == 4.0


@case("F39-G10")
def _(ctx):
    async def _body() -> None:
        api = FakeValetudoApi()
        api.state_value = "going"
        api.stubborn_after_stop = True
        await clear_robot_motion(
            api, timeout=1.0, poll_s=0.0, reason="dock", only_returning=True
        )
        assert api.basic_calls == []
        assert api.state_value == "going"

    asyncio.run(_body())


# --- Schlecht --------------------------------------------------------------


@case("F39-S01")
def _(ctx):
    a = _t(0, 0, 0, conf=0.5)
    b = _t(0, 0, 0, conf=0.99)
    assert transform_delta_exceeds(a, b, xy_cm=30, theta_deg=4) is False


@case("F39-S02")
def _(ctx):
    with pytest.raises(ValueError):
        NavigationController(FakeValetudoApi(), reroute_transform_xy_cm=-1)  # type: ignore[arg-type]


@case("F39-S03")
def _(ctx):
    with pytest.raises(ValueError):
        NavigationController(FakeValetudoApi(), reroute_transform_theta_deg=-0.1)  # type: ignore[arg-type]


@case("F39-S04")
def _(ctx):
    assert transform_delta_exceeds(None, None, xy_cm=30, theta_deg=4) is False


@case("F39-S05")
def _(ctx):
    async def _body() -> None:
        api = FakeValetudoApi()
        api.state_value = "going"
        api.stubborn_after_stop = True

        # Never escalate: override pause to no-op by making stop always "work"
        # but keep going — use timeout 0 so loop exits immediately after one try.
        async def _sleep(_d: float) -> None:
            return None

        orig = asyncio.sleep
        asyncio.sleep = _sleep  # type: ignore[assignment]
        try:
            await clear_robot_motion(api, timeout=0.0, poll_s=0.0, reason="to")
        finally:
            asyncio.sleep = orig
        # No exception; may or may not have called stop depending on deadline.

    asyncio.run(_body())


@case("F39-S06")
def _(ctx):
    async def _body() -> None:
        api = FakeValetudoApi()
        api.state_value = "cleaning"
        await clear_robot_motion(
            api, timeout=1.0, poll_s=0.0, reason="dock", only_returning=True
        )
        assert api.basic_calls == []

    asyncio.run(_body())


@case("F39-S07")
def _(ctx):
    text = COORD_SRC.read_text(encoding="utf-8")
    assert "clear_robot_motion" in text
    assert 'reason="user cancel"' in text
    assert "only_returning=False" in text


@case("F39-S08")
def _(ctx):
    text = COORD_SRC.read_text(encoding="utf-8")
    block = text.split("async def _stop_dock_return_until_clear")[1].split(
        "async def _async_ensure_robot_idle"
    )[0]
    assert "only_returning=True" in block


@case("F39-S09")
def _(ctx):
    text = NAV_SRC.read_text(encoding="utf-8")
    assert "match drift" in text


@case("F39-S10")
def _(ctx):
    text = NAV_SRC.read_text(encoding="utf-8")
    assert "goal_golden" in text
    assert "planning_transform.apply_cm" in text


@case("F39-S11")
def _(ctx):
    base = _t(0, 0, 0)
    tiny = _t(5, 5, 1.0)
    assert transform_delta_exceeds(
        base, tiny, xy_cm=DEFAULT_REROUTE_TRANSFORM_XY_CM, theta_deg=DEFAULT_REROUTE_TRANSFORM_THETA_DEG
    ) is False


@case("F39-S12")
def _(ctx):
    text = NAV_SRC.read_text(encoding="utf-8")
    # Transform replan gated by do_reroute like obstacle replan.
    assert "transform_delta_exceeds" in text
    drift_block = text.split("F39 match-drift")[1].split("F14 live re-routing")[0]
    assert "do_reroute" in drift_block


@case("F39-S13")
def _(ctx):
    text = COORD_SRC.read_text(encoding="utf-8")
    assert "update_planning_transform" in text
    assert "navigation.busy" in text


@case("F39-S14")
def _(ctx):
    text = (
        Path(__file__).resolve().parents[2]
        / "custom_components/robots_second_brain/valetudo_api.py"
    ).read_text(encoding="utf-8")
    assert 'action = "pause" if used_pause else "stop"' in text


@case("F39-S15")
def _(ctx):
    text = NAV_SRC.read_text(encoding="utf-8")
    assert "self._route_transform = self.planning_transform" in text


@case("F39-S16")
def _(ctx):
    a = _t(0, 0, 0)
    b = _t(0, 0, 180.0)
    assert transform_delta_exceeds(a, b, xy_cm=30, theta_deg=4) is True


@case("F39-S17")
def _(ctx):
    assert transform_delta_exceeds(_t(), _t(30, 0, 0), xy_cm=30, theta_deg=4) is True


@case("F39-S18")
def _(ctx):
    assert transform_delta_exceeds(_t(), _t(0, 0, 4), xy_cm=30, theta_deg=4) is True


@case("F39-S19")
def _(ctx):
    async def _body() -> None:
        api = FakeValetudoApi()
        api.state_value = "returning"
        api.stubborn_after_stop = True
        await api.basic_control("stop")
        assert api.state_value == "returning"
        await api.basic_control("pause")
        assert api.state_value == "paused"

    asyncio.run(_body())


@case("F39-S20")
def _(ctx):
    async def _body() -> None:
        api = FakeValetudoApi()
        nav = NavigationController(api)  # type: ignore[arg-type]
        await nav.cancel()
        assert nav.progress.status == "cancelled"
        assert "stop" in api.basic_calls

    asyncio.run(_body())


@case("F39-S21")
def _(ctx):
    text = SERVICES_SRC.read_text(encoding="utf-8")
    cancel = text.split("cancel_navigation:")[1].split("return_to_dock:")[0]
    assert "Pause" in cancel or "pause" in cancel.lower()


@case("F39-S22")
def _(ctx):
    import json

    ver = json.loads(MANIFEST_SRC.read_text(encoding="utf-8"))["version"]
    parts = [int(p) for p in ver.split(".")]
    assert parts >= [0, 9, 70]


@case("F39-S23")
def _(ctx):
    text = NAV_SRC.read_text(encoding="utf-8")
    drift_block = text.split("F39 match-drift")[1].split("F14 live re-routing")[0]
    assert "reroute_min_interval_s" in drift_block


@case("F39-S24")
def _(ctx):
    text = NAV_SRC.read_text(encoding="utf-8")
    # Replan path runs even when goal_golden is None (guard around apply_cm).
    assert "goal_golden is not None" in text
    assert "_plan_fused_or_live" in text.split("F39 match-drift")[1]


@case("F39-S25")
def _(ctx):
    from tests.katalog_registry import REGISTRY

    for i in range(1, 11):
        assert f"F39-G{i:02d}" in REGISTRY
    for i in range(1, 26):
        assert f"F39-S{i:02d}" in REGISTRY
