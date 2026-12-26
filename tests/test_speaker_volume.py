"""Speaker volume: mute on our commands, restore for a physical button."""

from __future__ import annotations

import asyncio

from robots_second_brain.valetudo_api import ValetudoApi, ValetudoApiError


def _api(calls: list[tuple]) -> ValetudoApi:
    api = object.__new__(ValetudoApi)
    api._saved_speaker_volume = None
    api._speaker_unsupported = False
    api._speaker_hold_s = 0.0
    api._speaker_restore_task = None
    api.on_motion_command = None
    api.on_basic_control = None

    async def _request_json(method, path, **kwargs):
        body = kwargs.get("json")
        calls.append((method, path, body))
        if method == "GET" and path.endswith("SpeakerVolumeControlCapability"):
            return {"volume": 70}
        if method == "GET" and path.endswith("missing"):
            raise ValetudoApiError("GET missing -> 404: no")
        return {}

    api._request_json = _request_json  # type: ignore[method-assign]
    return api


def test_goto_mutes_only_around_the_command() -> None:
    calls: list[tuple] = []
    api = _api(calls)
    asyncio.run(api.goto(10, 20))
    asyncio.run(api.goto(30, 40))
    sets = [
        body["value"]
        for _m, path, body in calls
        if body and body.get("action") == "set_volume"
    ]
    assert sets == [0, 70, 0, 70]
    actions = [
        "volume" if body and body.get("action") == "set_volume" else "goto"
        for _m, path, body in calls
        if (body and body.get("action") == "set_volume")
        or path.endswith("GoToLocationCapability")
    ]
    assert actions == ["volume", "goto", "volume", "volume", "goto", "volume"]


def test_volume_returns_even_when_the_command_fails() -> None:
    calls: list[tuple] = []
    api = _api(calls)

    async def _request_json(method, path, **kwargs):
        body = kwargs.get("json")
        calls.append((method, path, body))
        if method == "GET" and "SpeakerVolume" in path:
            return {"volume": 40}
        if path.endswith("GoToLocationCapability"):
            raise ValetudoApiError("PUT goto -> 500: no")
        return {}

    api._request_json = _request_json  # type: ignore[method-assign]
    try:
        asyncio.run(api.goto(1, 2))
    except ValetudoApiError:
        pass
    sets = [
        body["value"]
        for _m, _p, body in calls
        if body and body.get("action") == "set_volume"
    ]
    assert sets == [0, 40]


def test_restore_puts_the_saved_volume_back() -> None:
    calls: list[tuple] = []
    api = _api(calls)
    asyncio.run(api.quiet_speaker())
    calls.clear()
    asyncio.run(api.restore_speaker())
    assert calls[-1][2] == {"action": "set_volume", "value": 70}


def test_missing_speaker_does_not_break_goto() -> None:
    api = object.__new__(ValetudoApi)
    api._saved_speaker_volume = None
    api._speaker_unsupported = False
    api._speaker_hold_s = 0.0
    api._speaker_restore_task = None
    api.on_motion_command = None

    async def _request_json(method, path, **kwargs):
        if "SpeakerVolume" in path:
            raise ValetudoApiError(f"{method} {path} -> 404: none")
        return {}

    api._request_json = _request_json  # type: ignore[method-assign]
    asyncio.run(api.goto(1, 1))
    asyncio.run(api.goto(2, 2))
    assert api._speaker_unsupported is True


def test_volume_stays_down_until_the_announcement_can_finish() -> None:
    calls: list[tuple] = []
    api = _api(calls)
    api._speaker_hold_s = 0.05

    async def _run() -> None:
        await api.goto(10, 20)
        sets = [
            body["value"]
            for _m, _p, body in calls
            if body and body.get("action") == "set_volume"
        ]
        assert sets == [0]
        await asyncio.sleep(0.12)
        sets = [
            body["value"]
            for _m, _p, body in calls
            if body and body.get("action") == "set_volume"
        ]
        assert sets == [0, 70]

    asyncio.run(_run())


def test_a_second_command_keeps_the_speaker_down() -> None:
    calls: list[tuple] = []
    api = _api(calls)
    api._speaker_hold_s = 0.08

    async def _run() -> None:
        await api.goto(10, 20)
        await api.goto(30, 40)
        sets = [
            body["value"]
            for _m, _p, body in calls
            if body and body.get("action") == "set_volume"
        ]
        assert sets == [0, 0]
        await asyncio.sleep(0.16)
        sets = [
            body["value"]
            for _m, _p, body in calls
            if body and body.get("action") == "set_volume"
        ]
        assert sets == [0, 0, 70]

    asyncio.run(_run())
