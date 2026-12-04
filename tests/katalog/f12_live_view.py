"""F12 Live-Kartenansicht und Overlay — unit + frontend stubs."""

from __future__ import annotations

import copy
import math

from tests.katalog_registry import case, frontend_case
from rsb_core.brain.editor import (
    LiveOverlayError,
    editor_payload,
    live_walls_on_golden,
    map_view_model,
)
from robots_second_brain.map_io import parse_map
from robots_second_brain.transform import MapTransform


def _box_map(
    *,
    x0: int = 10,
    y0: int = 10,
    w: int = 20,
    h: int = 20,
    pixel_size: int = 5,
    robot_cm: tuple[float, float] | None = (100.0, 100.0),
    shift_px: tuple[int, int] = (0, 0),
) -> dict:
    sx, sy = shift_px
    floor: list[int] = []
    wall: list[int] = []
    for y in range(y0 + sy, y0 + sy + h):
        floor.extend([x0 + sx, y, w])
    # top + bottom wall runs
    wall.extend([x0 + sx, y0 + sy, w])
    wall.extend([x0 + sx, y0 + sy + h - 1, w])
    entities = []
    if robot_cm is not None:
        entities.append(
            {
                "type": "robot_position",
                "points": [robot_cm[0], robot_cm[1]],
                "metaData": {"angle": 0},
            }
        )
        entities.append(
            {
                "type": "charger_location",
                "points": [robot_cm[0], robot_cm[1]],
                "metaData": {},
            }
        )
    return {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 5120, "y": 5120},
        "pixelSize": pixel_size,
        "layers": [
            {
                "type": "floor",
                "compressedPixels": floor,
                "dimensions": {"pixelCount": max(1, len(floor) // 3)},
                "metaData": {},
            },
            {
                "type": "wall",
                "compressedPixels": wall,
                "dimensions": {"pixelCount": max(1, len(wall) // 3)},
                "metaData": {},
            },
        ],
        "entities": entities,
    }


# --- Frontend-covered F12 IDs (Playwright) ---
for _cid in (
    "F12-G01",
    "F12-G02",
    "F12-G03",
    "F12-G04",
    "F12-G05",
    "F12-G09",
    "F12-G10",
    "F12-S01",
    "F12-S02",
    "F12-S03",
    "F12-S05",
    "F12-S06",
    "F12-S07",
    "F12-S08",
    "F12-S10",
    "F12-S11",
    "F12-S12",
    "F12-S13",
    "F12-S16",
    "F12-S17",
    "F12-S18",
    "F12-S19",
    "F12-S20",
    "F12-S21",
    "F12-S22",
    "F12-S23",
    "F12-S24",
    "F12-S25",
):
    frontend_case(_cid)


@case("F12-G06")
def _(ctx):
    live = _box_map()
    payload = editor_payload(
        entry_id="e1",
        title="t",
        golden_raw=None,
        rooms=[],
        transform=None,
        live_raw=live,
        snapshot={},
    )
    assert payload["live"] is not None
    assert payload["live"]["pixel_size"] == 5
    assert "bbox_px" in payload["live"]
    assert "wall" in payload["live"] and "floor" in payload["live"]
    assert payload["golden"] is None
    assert payload["has_golden"] is False


@case("F12-G07")
def _(ctx):
    golden = _box_map()
    live = _box_map()
    t = MapTransform(0.0, 0.0, 0.0, 0.95)
    payload = editor_payload(
        entry_id="e1",
        title="t",
        golden_raw=golden,
        rooms=[],
        transform=t,
        live_raw=live,
        snapshot={"confidence": 0.95},
    )
    assert payload["live_on_golden"] is not None
    assert isinstance(payload["live_on_golden"]["wall"], list)
    assert len(payload["live_on_golden"]["wall"]) >= 3


@case("F12-G08")
def _(ctx):
    live = _box_map(robot_cm=(123.0, 456.0))
    payload = editor_payload(
        entry_id="e1",
        title="t",
        golden_raw=None,
        rooms=[],
        transform=None,
        live_raw=live,
        snapshot={},
    )
    assert payload["robot_on_live"] is not None
    assert payload["robot_on_live"]["x_cm"] == 123.0
    assert payload["robot_on_live"]["y_cm"] == 456.0
    assert payload["robot_on_golden"] is None


@case("F12-S04")
def _(ctx):
    # fetch_live false is coordinator policy; payload with live_raw=None must not invent live.
    golden = _box_map()
    payload = editor_payload(
        entry_id="e1",
        title="t",
        golden_raw=golden,
        rooms=[],
        transform=None,
        live_raw=None,
        snapshot={},
    )
    assert payload["live"] is None
    assert payload["robot_on_live"] is None
    assert payload["live_has_map"] is False


@case("F12-S09")
def _(ctx):
    golden = _box_map(pixel_size=5)
    live = _box_map(pixel_size=10)
    t = MapTransform(0.0, 0.0, 0.0, 0.9)
    payload = editor_payload(
        entry_id="e1",
        title="t",
        golden_raw=golden,
        rooms=[],
        transform=t,
        live_raw=live,
        snapshot={},
    )
    assert payload["live_on_golden"] is None
    assert payload["live_on_golden_error"]
    assert "pixelSize" in payload["live_on_golden_error"] or "mismatch" in payload[
        "live_on_golden_error"
    ]


@case("F12-S14")
def _(ctx):
    golden = _box_map()
    live = copy.deepcopy(golden)
    t = MapTransform(0.0, 0.0, 0.0, 1.0)
    overlay = live_walls_on_golden(live, t, golden_pixel_size=5)
    gview = map_view_model(golden)
    # Identity: projected walls should match golden wall cells.
    assert overlay["wall"] == gview["wall"]


@case("F12-S15")
def _(ctx):
    golden = _box_map(x0=10, y0=10)
    # Live shifted +4 px in x → +20 cm
    live = _box_map(x0=10, y0=10, shift_px=(4, 0), robot_cm=(120.0, 100.0))
    t = MapTransform(dx_cm=20.0, dy_cm=0.0, theta_rad=0.0, confidence=0.9)
    overlay = live_walls_on_golden(live, t, golden_pixel_size=5)
    gview = map_view_model(golden)
    assert overlay["wall"] == gview["wall"]
    # robot invert
    payload = editor_payload(
        entry_id="e1",
        title="t",
        golden_raw=golden,
        rooms=[],
        transform=t,
        live_raw=live,
        snapshot={},
    )
    assert payload["robot_on_golden"]["projected"] is True
    assert abs(payload["robot_on_golden"]["x_cm"] - 100.0) < 1e-6
