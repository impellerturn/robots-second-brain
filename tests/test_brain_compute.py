"""Addon compute runs the planning math outside Home Assistant."""

from __future__ import annotations

from rsb_core.addon_api import AddonApp, AddonConfig
from rsb_core.compute import run_compute


def _floor() -> dict:
    return {
        "pixelSize": 10,
        "size": {"x": 40, "y": 20},
        "layers": [
            {"type": "floor", "compressedPixels": [0, 5, 40]},
            {"type": "wall", "compressedPixels": []},
        ],
        "entities": [],
    }


def test_route_and_zones_run_in_rsb_core():
    route = run_compute(
        "route",
        {
            "live": _floor(),
            "start_cm": [20, 55],
            "goal_cm": [300, 55],
            "spacing_cm": 80,
            "robot_radius_cm": 0,
        },
    )
    assert route["ok"] is True
    assert len(route["drive_live_cm"]) >= 2

    zones = run_compute(
        "zones",
        {
            "polygon_golden_cm": [[0, 0], [300, 0], [300, 300], [0, 300]],
            "transform": {"dx_cm": 0, "dy_cm": 0, "theta_rad": 0, "confidence": 1},
        },
    )
    assert zones["ok"] is True
    assert zones["zones"]


def test_addon_handle_compute_is_authorized():
    app = AddonApp(config=AddonConfig(auth_token="cmd-token", match_backend="embedded"))
    denied = None
    try:
        app.handle("POST", "/v1/compute/zones", body={}, headers={})
    except Exception as exc:  # noqa: BLE001
        denied = exc
    assert denied is not None
    out = app.handle(
        "POST",
        "/v1/compute/zones",
        body={
            "polygon_golden_cm": [[0, 0], [300, 0], [300, 300], [0, 300]],
            "transform": {"dx_cm": 0, "dy_cm": 0, "theta_rad": 0, "confidence": 1},
        },
        headers={"Authorization": "Bearer cmd-token"},
    )
    assert out["ok"] is True
    assert out["zones"]
