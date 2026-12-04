"""F40 — RobotIO domain interface (Addon brain talks only through this)."""

from __future__ import annotations

import asyncio
import inspect
import math

import pytest

from rsb_core import FakeRobotIO, RobotIO, RobotIOError
from rsb_core.robot_io import RobotIOKind, assert_robot_io
from tests.katalog_registry import case


def _run(coro):
    return asyncio.run(coro)


@case("F40-G01")
def _(ctx):
    for name in (
        "get_map",
        "get_state",
        "goto",
        "basic_control",
        "start_zone_cleanup",
        "clear_motion",
    ):
        assert hasattr(RobotIO, name)
    assert issubclass(RobotIOError, Exception)
    assert callable(FakeRobotIO)


@case("F40-G02")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        m = await io.get_map()
        assert "layers" in m
        assert "pixelSize" in m

    _run(_body())


@case("F40-G03")
def _(ctx):
    io = FakeRobotIO()
    io.state_value = "docked"
    assert _run(io.get_state()) == "docked"


@case("F40-G04")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        await io.goto(120.0, 340.0)
        assert io.goto_calls == [(120.0, 340.0)]

    _run(_body())


@case("F40-G05")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        await io.basic_control("stop")
        await io.basic_control("pause")
        assert io.basic_calls == ["stop", "pause"]

    _run(_body())


@case("F40-G06")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        await io.start_zone_cleanup([[0.0, 0.0, 100.0, 80.0]])
        assert io.zone_calls == [[[0.0, 0.0, 100.0, 80.0]]]

    _run(_body())


@case("F40-G07")
def _(ctx):
    io = FakeRobotIO()
    io.state_value = "going"
    io.stubborn_after_stop = True

    async def _body():
        await io.clear_motion(only_returning=False)
        assert await io.get_state() == "paused"
        assert "stop" in io.basic_calls
        assert "pause" in io.basic_calls

    _run(_body())


@case("F40-G08")
def _(ctx):
    import rsb_core.robot_io as rio

    src = inspect.getsource(rio)
    # Domain module must not import HTTP client for Valetudo.
    assert "aiohttp" not in src
    assert "import urllib" not in src
    assert "http://" not in src
    assert "BasicAuth" not in src


@case("F40-G09")
def _(ctx):
    err = RobotIOError("t", kind=RobotIOKind.TIMEOUT)
    assert err.kind is RobotIOKind.TIMEOUT
    err2 = RobotIOError("r", kind=RobotIOKind.REJECTED)
    assert err2.kind is RobotIOKind.REJECTED
    err3 = RobotIOError("u", kind=RobotIOKind.UNAVAILABLE)
    assert err3.kind is RobotIOKind.UNAVAILABLE


@case("F40-G10")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        # Serial lock: nested-style sequential ops stay ordered.
        await io.goto(1, 2)
        m = await io.get_map()
        assert m
        assert io.goto_calls[-1] == (1.0, 2.0)

    _run(_body())


@case("F40-S01")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        with pytest.raises(RobotIOError) as ei:
            await io.basic_control("fly")
        assert ei.value.kind is RobotIOKind.REJECTED

    _run(_body())


@case("F40-S02")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        with pytest.raises(RobotIOError):
            await io.goto(math.nan, 1.0)
        with pytest.raises(RobotIOError):
            await io.goto(1.0, math.inf)
        assert io.goto_calls == []

    _run(_body())


@case("F40-S03")
def _(ctx):
    io = FakeRobotIO()
    io.fail_get_map_timeout = True

    async def _body():
        with pytest.raises(RobotIOError) as ei:
            await io.get_map()
        assert ei.value.kind is RobotIOKind.TIMEOUT

    _run(_body())


@case("F40-S04")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        with pytest.raises(RobotIOError) as ei:
            await io.start_zone_cleanup([])
        assert ei.value.kind is RobotIOKind.REJECTED

    _run(_body())


@case("F40-S05")
def _(ctx):
    io = FakeRobotIO(timeout_budget_s=0.0)
    io.state_value = "going"
    # Never clear: stop leaves going when stubborn, and budget is 0.
    io.stubborn_after_stop = True

    async def _body():
        # With 0 budget, first loop may still run once; force permanent going
        # by making pause also leave going.
        orig = io.basic_control

        async def _sticky(action: str) -> None:
            await orig(action)
            io.state_value = "going"

        io.basic_control = _sticky  # type: ignore[method-assign]
        with pytest.raises(RobotIOError) as ei:
            await io.clear_motion()
        assert ei.value.kind is RobotIOKind.TIMEOUT

    _run(_body())


@case("F40-S06")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        await io.goto(10, 20)
        await io.goto(30, 40)
        assert io.goto_calls == [(10.0, 20.0), (30.0, 40.0)]

    _run(_body())


@case("F40-S07")
def _(ctx):
    io = FakeRobotIO()
    io.state_value = "going"

    async def _body():
        await io.clear_motion(only_returning=True)
        assert io.basic_calls == []
        assert await io.get_state() == "going"

    _run(_body())


@case("F40-S08")
def _(ctx):
    io = FakeRobotIO()
    io.fail_unavailable = True

    async def _body():
        with pytest.raises(RobotIOError) as ei:
            await io.get_state()
        assert ei.value.kind is RobotIOKind.UNAVAILABLE

    _run(_body())


@case("F40-S09")
def _(ctx):
    io = FakeRobotIO(map_data={"pixelSize": 5})

    async def _body():
        with pytest.raises(RobotIOError):
            await io.get_map()

    _run(_body())


@case("F40-S10")
def _(ctx):
    with pytest.raises(ValueError):
        FakeRobotIO(timeout_budget_s=-1)


@case("F40-S11")
def _(ctx):
    class Incomplete:
        async def get_map(self):
            return {}

    with pytest.raises(TypeError):
        assert_robot_io(Incomplete())
    assert_robot_io(FakeRobotIO())


@case("F40-S12")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        await io.start_zone_cleanup([[100.0, 80.0, 0.0, 0.0]])
        assert io.zone_calls[0][0] == [0.0, 0.0, 100.0, 80.0]

    _run(_body())


@case("F40-S13")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        await io.goto(1, 1)
        await io.clear_motion()
        # After clear, motion should be idle/paused — further goto still allowed (retarget later).
        assert await io.get_state() in {"idle", "paused", "docked", "error"}

    _run(_body())


@case("F40-S14")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        await io.basic_control("home")
        assert io.basic_calls[-1] == "home"
        assert await io.get_state() == "returning"

    _run(_body())


@case("F40-S15")
def _(ctx):
    huge = {"pixelSize": 5, "layers": [{"type": "floor", "pixels": list(range(5000))}]}
    io = FakeRobotIO(map_data=huge, max_map_bytes=100)

    async def _body():
        with pytest.raises(RobotIOError):
            await io.get_map()

    _run(_body())


@case("F40-S16")
def _(ctx):
    io = FakeRobotIO()
    io.state_value = "going-äöü"
    assert _run(io.get_state()) == "going-äöü"


@case("F40-S17")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        a = await io.get_map()
        b = await io.get_map()
        assert set(a) == set(b)
        assert "layers" in a and "pixelSize" in a

    _run(_body())


@case("F40-S18")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        await io.basic_control("start")
        assert await io.get_state() == "cleaning"

    _run(_body())


@case("F40-S19")
def _(ctx):
    io = FakeRobotIO()
    io.close()

    async def _body():
        with pytest.raises(RobotIOError) as ei:
            await io.goto(0, 0)
        assert ei.value.kind is RobotIOKind.UNAVAILABLE

    _run(_body())


@case("F40-S20")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        with pytest.raises(RobotIOError):
            await io.start_zone_cleanup({"x": 1})  # type: ignore[arg-type]

    _run(_body())


@case("F40-S21")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        await io.goto(0.0, 0.0)
        assert io.goto_calls == [(0.0, 0.0)]

    _run(_body())


@case("F40-S22")
def _(ctx):
    io = FakeRobotIO()

    async def _body():
        await io.basic_control("pause")
        assert await io.get_state() == "paused"

    _run(_body())


@case("F40-S23")
def _(ctx):
    io = FakeRobotIO()
    assert not hasattr(io, "host")
    assert not hasattr(io, "password")
    assert not hasattr(io, "username")
    # Protocol annotations must not require credentials.
    hints = getattr(RobotIO, "__annotations__", {})
    assert "host" not in hints


@case("F40-S24")
def _(ctx):
    import rsb_core.robot_io as mod

    assert hasattr(mod, "RobotIO")
    assert hasattr(mod, "RobotIOError")
    assert hasattr(mod, "FakeRobotIO")


@case("F40-S25")
def _(ctx):
    from tests.katalog_registry import REGISTRY

    for n in range(1, 11):
        assert f"F40-G{n:02d}" in REGISTRY
    for n in range(1, 26):
        assert f"F40-S{n:02d}" in REGISTRY
