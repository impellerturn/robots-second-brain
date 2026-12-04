from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path

from tests.fixture_paths import fixture_dir

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "robots_second_brain"
GOLDEN = fixture_dir("full_map") / "golden_map.json"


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


from rsb_core.brain import editor, map_io, transform


def test_map_view_model_from_golden():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    view = editor.map_view_model(raw)
    assert view["pixel_size"] == 5
    assert len(view["wall"]) > 0
    assert view["charger_cm"] is not None


def test_robot_projected_onto_golden():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    live = map_io.parse_map(raw)
    # Pretend live map is shifted +30 cm in x
    t = transform.MapTransform(dx_cm=30, dy_cm=0, theta_rad=0.0, confidence=0.9)
    # live robot equals golden robot + shift
    assert live.robot_cm is not None
    # Build a fake live map by mutating robot? robot_on_golden uses live as-is.
    # If transform maps golden→live with +30x, invert of live robot should be live-30.
    pose = editor.robot_on_golden(live, t)
    assert pose is not None
    assert pose["projected"] is True
    assert abs(pose["x_cm"] - (live.robot_cm[0] - 30)) < 1e-6


def test_editor_payload_includes_live_and_overlay():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    t = transform.MapTransform(0.0, 0.0, 0.0, 0.99)
    payload = editor.editor_payload(
        entry_id="e",
        title="t",
        golden_raw=raw,
        rooms=[],
        transform=t,
        live_raw=raw,
        snapshot={"confidence": 0.99},
    )
    assert payload["live"] is not None
    assert payload["live_on_golden"] is not None
    assert payload["robot_on_live"] is not None
    assert payload["robot_on_golden"]["projected"] is True


def test_live_walls_on_golden_rejects_pixel_size_mismatch():
    raw = json.loads(GOLDEN.read_text(encoding="utf-8"))
    bad = json.loads(GOLDEN.read_text(encoding="utf-8"))
    bad["pixelSize"] = 10
    t = transform.MapTransform(0.0, 0.0, 0.0, 1.0)
    try:
        editor.live_walls_on_golden(bad, t, golden_pixel_size=5)
        raise AssertionError("expected LiveOverlayError")
    except editor.LiveOverlayError:
        pass
