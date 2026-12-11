"""HTTP contract smoke for deploy/brain/run.py (F42)."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_brain_http_health_state_command(tmp_path, monkeypatch):
    monkeypatch.setenv("RSB_BRIDGE_TOKEN", "t-bridge-token-16")
    monkeypatch.setenv("RSB_AUTH_TOKEN", "t-access-token-16")
    monkeypatch.setenv("RSB_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("RSB_MATCH_BACKEND", "embedded")
    monkeypatch.setenv("RSB_ALLOW_INSECURE_HTTP", "1")

    sys.path.insert(0, str(ROOT))
    mod = importlib.import_module("deploy.brain.run")
    importlib.reload(mod)
    app, brain = mod.build_app()
    assert brain.config.bridge_token == "t-bridge-token-16"
    assert brain.ready().get("stateless") is True

    async with TestClient(TestServer(app)) as client:
        r = await client.get("/health")
        assert r.status == 200
        body = await r.json()
        assert body["ok"] is True

        r = await client.get("/v1/state")
        assert r.status == 401

        r = await client.get(
            "/v1/state",
            headers={"Authorization": "Bearer t-access-token-16"},
        )
        assert r.status == 200
        state = await r.json()
        assert "session" in state

        r = await client.post(
            "/v1/commands/navigate_to_point",
            json={"x_cm": 11, "y_cm": 22},
            headers={"Authorization": "Bearer t-access-token-16"},
        )
        assert r.status == 200
        assert (await r.json())["started"] is True

        r = await client.post(
            "/v1/commands/cancel_navigation",
            json={},
            headers={"Authorization": "Bearer wrong"},
        )
        assert r.status == 401
