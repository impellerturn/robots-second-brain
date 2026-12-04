"""HTTP contract smoke for addon_robots_second_brain/run.py (F42)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_addon_http_health_state_command(tmp_path, monkeypatch):
    monkeypatch.setenv("RSB_STORAGE", str(tmp_path / "data"))
    monkeypatch.setenv("RSB_BRIDGE_TOKEN", "t-bridge")
    monkeypatch.setenv("RSB_AUTH_TOKEN", "t-auth")
    monkeypatch.setenv("RSB_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("RSB_MATCH_BACKEND", "remote")
    monkeypatch.setenv("RSB_MATCH_URL", "http://gpu-matcher.test:8090")

    # Import after env so options pick up env defaults.
    import importlib
    import sys

    sys.path.insert(0, str(ROOT))
    mod = importlib.import_module("addon_robots_second_brain.run")
    importlib.reload(mod)
    app, brain = mod.build_app()
    assert brain.config.bridge_token == "t-bridge"

    async with TestClient(TestServer(app)) as client:
        r = await client.get("/health")
        assert r.status == 200
        body = await r.json()
        assert body["ok"] is True

        r = await client.get("/v1/state")
        assert r.status == 200
        state = await r.json()
        assert "session" in state

        r = await client.post(
            "/v1/commands/navigate_to_point",
            json={"x_cm": 11, "y_cm": 22},
            headers={"Authorization": "Bearer t-auth"},
        )
        assert r.status == 200
        assert (await r.json())["started"] is True

        r = await client.post(
            "/v1/commands/cancel_navigation",
            json={},
            headers={"Authorization": "Bearer wrong"},
        )
        assert r.status == 401
