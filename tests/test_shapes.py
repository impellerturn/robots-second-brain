from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "robots_second_brain"


def _load(name: str, path: Path, package: str = "robots_second_brain"):
    if package not in sys.modules:
        pkg = types.ModuleType(package)
        pkg.__path__ = [str(PKG)]  # type: ignore[attr-defined]
        sys.modules[package] = pkg
    full = f"{package}.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, path, submodule_search_locations=[])
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


transform = _load("transform", PKG / "transform.py")
shapes = _load("shapes", PKG / "shapes.py")
zones = _load("zones", PKG / "zones.py")


def test_loose_rect_pads_and_snaps():
    # Tight box 10x8 → +50 slack → snap outward to 25
    poly = [[0, 0], [10, 0], [5, 8]]
    rects = shapes.polygon_to_rectangles(poly, slack_cm=50, snap_cm=25)
    assert len(rects) == 1
    x1, y1, x2, y2 = rects[0]
    assert x1 == -50
    assert y1 == -50
    assert x2 == 75  # 10+50=60 → ceil to 75
    assert y2 == 75  # 8+50=58 → ceil to 75
    # Overshoot from tight bbox [0,0,10,8] stays within ~50cm + snap grain
    assert 0 - x1 <= 50 + 25
    assert y2 - 8 <= 50 + 25


def test_zero_slack_is_tight_then_snap_only():
    poly = [[0, 0], [10, 0], [10, 10], [0, 10]]
    rects = shapes.polygon_to_rectangles(poly, slack_cm=0, snap_cm=25)
    assert rects[0] == [0, 0, 25, 25]


def test_room_default_is_loose():
    room = zones.Room(
        name="buero",
        label="Office",
        polygon_cm=[[100, 100], [200, 100], [180, 180], [100, 160]],
    )
    t = transform.MapTransform(0, 0, 0, 1.0)
    rects = room.to_live_rectangles(t)
    assert len(rects) == 1
    # Tight would be [100,100,200,180]; with slack 50 + snap 25 → expanded
    x1, y1, x2, y2 = rects[0]
    assert x1 <= 50
    assert y1 <= 50
    assert x2 >= 250
    assert y2 >= 230


def test_room_from_rectangle_shorthand():
    rooms = zones.rooms_from_service_data(
        [{"name": "flur", "rectangle": [10, 20, 30, 40]}]
    )
    assert rooms[0].polygon_cm == [[10, 20], [30, 20], [30, 40], [10, 40]]


def test_transform_then_loose_bbox():
    poly = [[0, 0], [10, 0], [10, 10], [0, 10]]
    t = transform.MapTransform(dx_cm=5, dy_cm=-2, theta_rad=0.0, confidence=1.0)
    rects = shapes.shapes_to_live_rectangles(poly, t, slack_cm=0, snap_cm=0)
    assert rects == [[5, -2, 15, 8]]
