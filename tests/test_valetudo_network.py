"""Network-level ValetudoApi tests via FakeSession (aiohttp-compatible mock)."""

from __future__ import annotations

import asyncio

import pytest
from aiohttp import ClientPayloadError

import robots_second_brain.valetudo_api as valetudo_api_mod
from robots_second_brain.valetudo_api import ValetudoApi, ValetudoApiError
from tests.network_fakes import FakeResponse, FakeSession

HOST = "127.0.0.1:18080"
MAP_URL = f"http://{HOST}/api/v2/robot/state/map"
STATE_URL = f"http://{HOST}/api/v2/robot/state"


@pytest.fixture(autouse=True)
def _fast_retry_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr(valetudo_api_mod.asyncio, "sleep", _sleep)


@pytest.mark.asyncio
async def test_f01_s03_timeout_raises_api_error() -> None:
    """F01-S03 / F04-S20 — inject asyncio.TimeoutError on map GET."""
    session = FakeSession()
    session.add("GET", MAP_URL, exception=asyncio.TimeoutError())
    api = ValetudoApi(session, HOST, "valetudo", "pw", timeout_seconds=0.1)  # type: ignore[arg-type]
    with pytest.raises(ValetudoApiError, match="timed out"):
        await api.get_map()


@pytest.mark.asyncio
async def test_f01_s16_partial_body_abort() -> None:
    """F01-S16 — truncated / payload error aborts as ValetudoApiError."""
    session = FakeSession()
    session.add("GET", MAP_URL, exception=ClientPayloadError())
    api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
    with pytest.raises(ValetudoApiError, match="failed"):
        await api.get_map()


@pytest.mark.asyncio
async def test_f04_s20_timeout_on_state() -> None:
    """F04-S20 — timeout on robot state endpoint."""
    session = FakeSession()
    session.add("GET", STATE_URL, exception=TimeoutError())
    api = ValetudoApi(session, HOST, "valetudo", "pw", timeout_seconds=0.05)  # type: ignore[arg-type]
    with pytest.raises(ValetudoApiError, match="timed out"):
        await api.get_state()


@pytest.mark.asyncio
async def test_map_success_with_json_body(golden_raw) -> None:
    session = FakeSession()
    session.add(
        "GET",
        MAP_URL,
        response=FakeResponse(payload=golden_raw, content_type="application/json"),
    )
    api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
    data = await api.get_map()
    assert "layers" in data


@pytest.mark.asyncio
async def test_http_400_raises() -> None:
    session = FakeSession()
    session.add(
        "GET",
        MAP_URL,
        response=FakeResponse(status=400, body="bad request", content_type="text/plain"),
    )
    api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
    with pytest.raises(ValetudoApiError, match="400"):
        await api.get_map()


@pytest.mark.asyncio
async def test_truncated_json_body_does_not_crash() -> None:
    session = FakeSession()
    session.add(
        "GET",
        MAP_URL,
        response=FakeResponse(
            status=200,
            body="{not-json",
            content_type="application/json",
            json_error=ValueError("broken json"),
        ),
    )
    api = ValetudoApi(session, HOST, "valetudo", "pw")  # type: ignore[arg-type]
    data = await api.get_map()
    assert data == {}
