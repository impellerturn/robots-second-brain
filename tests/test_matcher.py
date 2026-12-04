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
    """Load a module file under a fake package so relative imports work."""
    if package not in sys.modules:
        pkg = types.ModuleType(package)
        pkg.__path__ = [str(PKG)]  # type: ignore[attr-defined]
        sys.modules[package] = pkg
    full = f"{package}.{name}"
    spec = importlib.util.spec_from_file_location(full, path, submodule_search_locations=[])
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


map_io = _load("map_io", PKG / "map_io.py")
transform = _load("transform", PKG / "transform.py")
from rsb_core.brain import matcher  # noqa: E402


def test_decompress_pixels():
    assert map_io.decompress_pixels([10, 20, 3]) == [(10, 20), (11, 20), (12, 20)]


def test_load_golden_map():
    data = json.loads(GOLDEN.read_text(encoding="utf-8"))
    m = map_io.parse_map(data)
    assert m.pixel_size == 5
    assert m.wall is not None and len(m.wall.pixels) > 1000
    assert m.floor is not None and len(m.floor.pixels) > 10000
    assert m.charger_cm is not None
    minx, miny, maxx, maxy = m.bbox_px()
    assert maxx > minx and maxy > miny


def test_identity_match_on_golden():
    data = json.loads(GOLDEN.read_text(encoding="utf-8"))
    golden = map_io.parse_map(data)
    result = matcher.match_maps(golden, golden)
    assert abs(result.dx_cm) < 1e-6
    assert abs(result.dy_cm) < 1e-6
    assert result.confidence > 0.9


def test_transform_apply():
    t = transform.MapTransform(dx_cm=10, dy_cm=-5, theta_rad=0.0, confidence=1.0)
    assert t.apply_cm(100, 200) == (110, 195)
    assert t.apply_rect_cm(0, 0, 10, 20) == [10, -5, 20, 15]


def test_transform_invert_roundtrip():
    t = transform.MapTransform(dx_cm=12, dy_cm=-8, theta_rad=0.3, confidence=1.0)
    live = t.apply_cm(1500, 2200)
    back = t.invert_cm(*live)
    assert abs(back[0] - 1500) < 1e-6
    assert abs(back[1] - 2200) < 1e-6
