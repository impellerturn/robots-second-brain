"""Unit tests for HA AddonClient + RobotOpsExecutor (F43 productive wiring)."""

from __future__ import annotations

import asyncio

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from robots_second_brain.addon_client import AddonClient, AddonClientError
from robots_second_brain.robot_ops_executor import RobotOpsExecutor
from tests.fakes import FakeValetudoApi


@pytest.mark.asyncio
async def test_addon_client_command_roundtrip():
    async def health(_req):
        return web.json_response({"ok": True})

    async def cmd(req):
        assert req.headers.get("Authorization") == "Bearer tok"
        body = await req.json()
        return web.json_response({"ok": True, "echo": body})

    app = web.Application()
    app.router.add_get("/health", health)
    app.router.add_post("/v1/commands/{name}", cmd)

    async with TestClient(TestServer(app)) as client:
        # Build AddonClient against the test server base URL.
        base = str(client.make_url("/")).rstrip("/")
        ac = AddonClient(client.session, base, auth_token="tok")
        assert (await ac.health())["ok"] is True
        res = await ac.command("navigate_to_point", {"x_cm": 1, "y_cm": 2})
        assert res["echo"]["x_cm"] == 1


@pytest.mark.asyncio
async def test_addon_client_unreachable_status():
    app = web.Application()

    async def boom(_req):
        return web.json_response({"error": "nope"}, status=503)

    app.router.add_get("/health", boom)
    async with TestClient(TestServer(app)) as client:
        ac = AddonClient(client.session, str(client.make_url("/")).rstrip("/"))
        with pytest.raises(AddonClientError) as ei:
            await ac.health()
        assert ei.value.status == 503


def test_robot_ops_executor_goto_and_clear():
    api = FakeValetudoApi()
    api.state_value = "going"
    api.stubborn_after_stop = True
    ex = RobotOpsExecutor(api)

    async def _body():
        res = await ex.handle("goto", {"x_cm": 10, "y_cm": 20})
        assert res["ok"] is True
        assert api.goto_calls == [(10.0, 20.0)]
        # Fake goto arrives instantly (idle); re-arm motion for clear_motion.
        api.state_value = "going"
        res = await ex.handle("clear_motion", {"only_returning": False})
        assert res["ok"] is True
        assert api.state_value == "paused"
        bad = await ex.handle("nope", {})
        assert bad["ok"] is False

    asyncio.run(_body())
