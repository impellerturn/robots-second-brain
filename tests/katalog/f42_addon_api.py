"""F42 — Addon Command/State/Editor API."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from rsb_core.addon_api import AddonApp, AddonConfig, CommandError
from tests.katalog_registry import case


def _app(**kwargs) -> AddonApp:
    cfg = AddonConfig(**kwargs) if kwargs else AddonConfig()
    return AddonApp(config=cfg)


@case("F42-G01")
def _(ctx):
    app = _app()
    res = app.handle(
        "POST",
        "/v1/commands/navigate_to_point",
        body={"x_cm": 10, "y_cm": 20},
        headers={"Authorization": "Bearer cmd-token"},
    )
    assert res["started"] is True
    assert app.session["phase"] == "navigating"
    assert app.navigation["via"] == "plan_route"


@case("F42-G02")
def _(ctx):
    app = _app()
    res = app.handle(
        "POST",
        "/v1/commands/return_to_dock",
        body={},
        headers={"Authorization": "Bearer cmd-token"},
    )
    assert res["started"] is True
    assert app.navigation["goal"] == "dock"


@case("F42-G03")
def _(ctx):
    app = _app()
    app.handle(
        "POST",
        "/v1/commands/navigate_to_point",
        body={"x_cm": 1, "y_cm": 1},
        headers={"Authorization": "Bearer cmd-token"},
    )
    res = app.handle(
        "POST",
        "/v1/commands/cancel_navigation",
        body={},
        headers={"Authorization": "Bearer cmd-token"},
    )
    assert res["cancelled"] is True
    assert app.navigation["progress"] == "cancelled"


@case("F42-G04")
def _(ctx):
    st = _app().get_state()
    for key in ("session", "navigation", "match", "voice"):
        assert key in st


@case("F42-G05")
def _(ctx):
    ed = _app().get_editor()
    assert "has_golden" in ed
    assert "rooms" in ed
    assert "session" in ed


@case("F42-G06")
def _(ctx):
    app = _app(match_backend="remote", match_url="http://gpu-matcher.test:8090")
    res = app.call_match({"live": {}, "golden": {}})
    assert res["ok"] is True
    assert app.match_calls[-1]["url"] == "http://gpu-matcher.test:8090"


@case("F42-G07")
def _(ctx):
    app = _app()
    res = app.save_golden({"pixelSize": 5, "layers": []})
    assert res.get("persisted") is False
    assert res.get("stateless") is True
    assert not (Path(app.config.storage_dir) / "golden.json").is_file()
    assert app.get_editor()["has_golden"] is True


@case("F42-G08")
def _(ctx):
    ready = _app().ready()
    assert ready["ok"] is True
    assert ready["bridge_connected"] is True
    assert ready.get("stateless") is True
    assert ready.get("storage_writable") is False


@case("F42-G09")
def _(ctx):
    app = _app(match_mode="grid")
    app.call_match({})
    assert app.match_calls[-1]["mode"] == "grid"


@case("F42-G10")
def _(ctx):
    app = _app()
    hdr = {"Authorization": "Bearer cmd-token"}
    app.handle("POST", "/v1/commands/navigate_to_point", body={"x_cm": 1, "y_cm": 1}, headers=hdr)
    app.handle("POST", "/v1/commands/navigate_to_point", body={"x_cm": 2, "y_cm": 2}, headers=hdr)
    assert app.navigation["goal_live_cm"] == [2.0, 2.0]


@case("F42-S01")
def _(ctx):
    app = _app()
    app.bridge.hub.disconnect(fail_safe=False)
    with pytest.raises(CommandError) as ei:
        app.handle(
            "POST",
            "/v1/commands/navigate_to_point",
            body={"x_cm": 1, "y_cm": 1},
            headers={"Authorization": "Bearer cmd-token"},
        )
    assert ei.value.status == 503


@case("F42-S02")
def _(ctx):
    with pytest.raises(CommandError) as ei:
        _app().parse_body("{bad")
    assert ei.value.status == 400


@case("F42-S03")
def _(ctx):
    with pytest.raises(CommandError) as ei:
        _app().handle("GET", "/v1/nope")
    assert ei.value.status == 404


@case("F42-S04")
def _(ctx):
    app = _app()
    app.match_unreachable = True
    with pytest.raises(CommandError):
        app.call_match({})
    assert "error" in app.get_state()["match"]


@case("F42-S05")
def _(ctx):
    fields = {f.name for f in dataclasses.fields(AddonConfig)}
    assert "valetudo_password" not in fields
    assert "password" not in fields


@case("F42-S06")
def _(ctx):
    app = _app()
    app.save_golden({"pixelSize": 5, "layers": [], "v": 1})
    path = Path(app.config.storage_dir) / "golden.json"
    assert not path.is_file()
    # Second save replaces RAM only; still no disk file (HA Store owns durability).
    app.save_golden({"pixelSize": 5, "layers": [], "v": 2})
    assert not path.is_file()
    assert app._golden and app._golden.get("v") == 2


@case("F42-S07")
def _(ctx):
    app = _app()
    app.last_error = "get_map_fail"
    ed = app.get_editor()
    assert ed.get("error")


@case("F42-S08")
def _(ctx):
    app = _app()
    hdr = {"Authorization": "Bearer cmd-token"}
    app.handle("POST", "/v1/commands/start_mission", body={}, headers=hdr)
    with pytest.raises(CommandError) as ei:
        app.handle("POST", "/v1/commands/start_mission", body={}, headers=hdr)
    assert ei.value.status == 409


@case("F42-S09")
def _(ctx):
    with pytest.raises(CommandError):
        AddonConfig(refresh_interval_s=-1).validate()


@case("F42-S10")
def _(ctx):
    # Auth token is always required (not only on open bind).
    with pytest.raises(CommandError):
        AddonConfig(auth_token=None).validate()
    with pytest.raises(CommandError):
        AddonConfig(auth_token="").validate()


@case("F42-S11")
def _(ctx):
    app = _app(match_backend="embedded", match_url=None)
    # embedded may omit url
    app.config.match_url = None
    res = app.call_match({})
    assert res["ok"] is True


@case("F42-S12")
def _(ctx):
    with pytest.raises(CommandError) as ei:
        _app().handle(
            "POST",
            "/v1/commands/cancel_navigation",
            body={},
            headers={"Authorization": "Bearer wrong"},
        )
    assert ei.value.status == 401


@case("F42-S13")
def _(ctx):
    app = _app()
    with pytest.raises(CommandError) as ei:
        app.save_golden({"name": "ok", "blob": "x" * 5_000_001})
    assert ei.value.status == 413


@case("F42-S14")
def _(ctx):
    assert _app().get_state()["schema_version"] == 1


@case("F42-S15")
def _(ctx):
    res = _app().handle(
        "POST",
        "/v1/commands/cancel_navigation",
        body={},
        headers={"Authorization": "Bearer cmd-token"},
    )
    assert res["ok"] is True


@case("F42-S16")
def _(ctx):
    with pytest.raises(CommandError) as ei:
        _app().handle(
            "POST",
            "/v1/commands/navigate_to_room",
            body={"room_id": "__missing__"},
            headers={"Authorization": "Bearer cmd-token"},
        )
    assert ei.value.status == 404


@case("F42-S17")
def _(ctx):
    app = _app()
    app.save_golden({"pixelSize": 5, "layers": []})
    ed1 = app.get_editor()
    ed2 = app.get_editor()
    assert ed1["has_golden"] == ed2["has_golden"]


@case("F42-S18")
def _(ctx):
    app = _app()
    app.match_unreachable = True
    with pytest.raises(CommandError):
        app.call_match({})
    assert app.get_state()["match"].get("error")


@case("F42-S19")
def _(ctx):
    with pytest.raises(CommandError):
        AddonConfig(match_backend="remote", match_url=None).validate()


@case("F42-S20")
def _(ctx):
    with pytest.raises(CommandError) as ei:
        _app().handle("GET", "/v1/commands/cancel_navigation")
    assert ei.value.status == 405


@case("F42-S21")
def _(ctx):
    with pytest.raises(CommandError):
        AddonConfig(
            match_backend="embedded",
            bind_host="127.0.0.1",
            auth_token=None,
        ).validate()
    with pytest.raises(CommandError):
        AddonConfig(
            match_backend="embedded",
            bridge_token="",
            auth_token="cmd-token",
        ).validate()


@case("F42-S22")
def _(ctx):
    with pytest.raises(CommandError) as ei:
        _app().save_golden({"name": "../etc/passwd", "pixelSize": 5, "layers": []})
    assert ei.value.status == 400


@case("F42-S23")
def _(ctx):
    st = _app().get_state()
    assert "sentence" in st["voice"] or "phase" in st["voice"]


@case("F42-S24")
def _(ctx):
    import rsb_core.addon_api as mod

    assert hasattr(mod, "AddonApp")
    assert hasattr(mod, "AddonConfig")
    assert hasattr(mod, "CommandError")


@case("F42-S25")
def _(ctx):
    from tests.katalog_registry import REGISTRY

    for n in range(1, 11):
        assert f"F42-G{n:02d}" in REGISTRY
    for n in range(1, 26):
        assert f"F42-S{n:02d}" in REGISTRY
