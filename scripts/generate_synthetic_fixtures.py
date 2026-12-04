#!/usr/bin/env python3
"""Generate public synthetic Valetudo map fixtures (no real home geometry).

Layouts are intentionally non-sterile: skewed walls, shared house-level SLAM
warp (both golden and live), furniture-as-walls, chair-leg islands, and
forbidden-zone polygons.

Live↔golden residual is calibrated to private real fixtures after GT rigid
align (≈ floor agreement 0.93–0.98, wall NN median ~1 px / 5 cm). Both maps
share one house-level warp (visual non-sterile shape). Live walls then get
unstructured jitter only — coherent differential bow/shear between golden and
live looked “warpy” but created false basins the real maps do not show.

Folder names (katalog-stable angles):
  room_a_partial (−91°), full_map (+90°), hall_partial (+165°),
  room_b_absent (−178.8°), room_b_partial (−90.5°).
"""

from __future__ import annotations

import json
import math
import random
import shutil
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "testdata" / "synthetic"
PIXEL_SIZE = 5
MAP_SIZE = {"x": 5120, "y": 5120}
ROOM_INSET_PX = 2


def _png_bytes(width: int = 8, height: int = 8, rgb: tuple[int, int, int] = (180, 180, 180)) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


# --- raster helpers ---------------------------------------------------------


def _add_disk(pts: set[tuple[int, int]], cx: float, cy: float, r: float) -> None:
    ir = int(math.ceil(r))
    r2 = r * r
    for y in range(int(cy) - ir, int(cy) + ir + 1):
        for x in range(int(cx) - ir, int(cx) + ir + 1):
            if (x - cx) ** 2 + (y - cy) ** 2 <= r2:
                pts.add((x, y))


def _draw_segment(
    pts: set[tuple[int, int]],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    thickness: float = 1.2,
) -> None:
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length < 1e-6:
        _add_disk(pts, x0, y0, thickness)
        return
    steps = max(1, int(math.ceil(length * 2)))
    for i in range(steps + 1):
        t = i / steps
        _add_disk(pts, x0 + dx * t, y0 + dy * t, thickness)


def _draw_polyline(
    pts: set[tuple[int, int]],
    vertices: list[tuple[float, float]],
    *,
    closed: bool = True,
    thickness: float = 1.2,
) -> None:
    if len(vertices) < 2:
        return
    pairs = list(zip(vertices, vertices[1:]))
    if closed:
        pairs.append((vertices[-1], vertices[0]))
    for (x0, y0), (x1, y1) in pairs:
        _draw_segment(pts, x0, y0, x1, y1, thickness=thickness)


def _fill_polygon(pts: set[tuple[int, int]], vertices: list[tuple[float, float]]) -> None:
    if len(vertices) < 3:
        return
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    min_x, max_x = int(math.floor(min(xs))), int(math.ceil(max(xs)))
    min_y, max_y = int(math.floor(min(ys))), int(math.ceil(max(ys)))
    # Even-odd ray cast
    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            inside = False
            j = len(vertices) - 1
            for i in range(len(vertices)):
                xi, yi = vertices[i]
                xj, yj = vertices[j]
                if ((yi > y) != (yj > y)) and (
                    x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi
                ):
                    inside = not inside
                j = i
            if inside:
                pts.add((x, y))


def _inset_poly(
    vertices: list[tuple[float, float]], inset: float = float(ROOM_INSET_PX)
) -> list[tuple[float, float]]:
    """Naive centroid shrink — good enough for convex-ish room polys."""
    cx = sum(v[0] for v in vertices) / len(vertices)
    cy = sum(v[1] for v in vertices) / len(vertices)
    out: list[tuple[float, float]] = []
    for x, y in vertices:
        dx, dy = x - cx, y - cy
        dist = math.hypot(dx, dy) or 1.0
        scale = max(0.0, (dist - inset) / dist)
        out.append((cx + dx * scale, cy + dy * scale))
    return out


def _cabinet(
    wall: set[tuple[int, int]],
    floor: set[tuple[int, int]],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    skew: float = 0.0,
) -> list[tuple[float, float]]:
    """Axis box with optional parallelogram skew → wall blob + floor carve."""
    poly = [
        (x0, y0),
        (x1 + skew, y0),
        (x1, y1),
        (x0 - skew, y1),
    ]
    _fill_polygon(wall, poly)
    _draw_polyline(wall, poly, closed=True, thickness=1.0)
    # Remove interior floor under furniture footprint
    foot: set[tuple[int, int]] = set()
    _fill_polygon(foot, _inset_poly(poly, 0.5))
    floor -= foot
    return poly


def _chair_legs(
    wall: set[tuple[int, int]],
    rng: random.Random,
    cx: float,
    cy: float,
    *,
    span: float = 8.0,
) -> None:
    """Four small leg islands — typical Valetudo clutter."""
    for dx, dy in ((-span, -span), (span, -span), (-span, span), (span, span)):
        jx = rng.uniform(-1.2, 1.2)
        jy = rng.uniform(-1.2, 1.2)
        _add_disk(wall, cx + dx + jx, cy + dy + jy, rng.uniform(0.8, 1.6))


# --- SLAM / odometry warp ---------------------------------------------------


def _warp_points(
    pts: set[tuple[int, int]],
    *,
    cx: float,
    cy: float,
    bow: float,
    shear: float,
    twist_deg: float,
    seed: int,
    jitter_px: float = 0.35,
) -> set[tuple[int, int]]:
    """Mild non-linear warp mimicking odometry drift + SLAM bow.

    For each pixel relative to (cx,cy):
      1) rotate by twist
      2) apply shear x' = x + shear*y
      3) radial bow: r' = r * (1 + bow * (r/R)^2)
      4) deterministic jitter (±jitter_px)
    """
    rng = random.Random(seed)
    if not pts:
        return set()
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    R = max(1.0, math.hypot(max(xs) - min(xs), max(ys) - min(ys)) * 0.55)
    th = math.radians(twist_deg)
    cos_t, sin_t = math.cos(th), math.sin(th)
    out: set[tuple[int, int]] = set()
    j = float(jitter_px)
    for x, y in pts:
        dx, dy = x - cx, y - cy
        rx = cos_t * dx - sin_t * dy
        ry = sin_t * dx + cos_t * dy
        sx = rx + shear * ry
        sy = ry
        r = math.hypot(sx, sy)
        scale = 1.0 + bow * (r / R) ** 2
        sx *= scale
        sy *= scale
        if j > 0:
            sx += rng.uniform(-j, j)
            sy += rng.uniform(-j, j)
        out.add((int(round(cx + sx)), int(round(cy + sy))))
    return out


def _warp_poly(
    vertices: list[tuple[float, float]],
    *,
    cx: float,
    cy: float,
    bow: float,
    shear: float,
    twist_deg: float,
) -> list[tuple[float, float]]:
    th = math.radians(twist_deg)
    cos_t, sin_t = math.cos(th), math.sin(th)
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    R = max(1.0, math.hypot(max(xs) - min(xs), max(ys) - min(ys)) * 0.55)
    out: list[tuple[float, float]] = []
    for x, y in vertices:
        dx, dy = x - cx, y - cy
        rx = cos_t * dx - sin_t * dy
        ry = sin_t * dx + cos_t * dy
        sx = rx + shear * ry
        sy = ry
        r = math.hypot(sx, sy)
        scale = 1.0 + bow * (r / R) ** 2
        out.append((cx + sx * scale, cy + sy * scale))
    return out


def _snap_live_translation_to_golden(
    live_walls: set[tuple[int, int]],
    golden_walls: set[tuple[int, int]],
    live_floors: set[tuple[int, int]],
    *,
    radius_px: int = 8,
) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    """Integer translation snap maximizing live-wall hits on golden walls.

    Partial crops + house warp can leave a few-pixel bias so the stored katalog
    rigid is not the likelihood peak. A small translational snap (no rotation)
    keeps transform.json valid without a full scorer search.
    """
    if not live_walls or not golden_walls:
        return live_walls, live_floors
    gold = golden_walls
    sample = list(live_walls)
    step = max(1, len(sample) // 600)
    sample = sample[::step]
    best = (0, 0, -1)
    for dx in range(-radius_px, radius_px + 1):
        for dy in range(-radius_px, radius_px + 1):
            hit = 0
            for x, y in sample:
                if (x + dx, y + dy) in gold:
                    hit += 1
            if hit > best[2]:
                best = (dx, dy, hit)
    dx, dy, _ = best
    if dx == 0 and dy == 0:
        return live_walls, live_floors

    def _shift(pts: set[tuple[int, int]]) -> set[tuple[int, int]]:
        return {(x + dx, y + dy) for x, y in pts}

    return _shift(live_walls), _shift(live_floors)


# --- layouts (ideal geometry, then warped) ----------------------------------


def _layout_room_a_partial(rng: random.Random) -> dict:
    """Skewed square + diagonal stub; cabinet + chair."""
    ox, oy = 380.0, 340.0
    # Skewed room_a (~8° lean)
    room_a = [
        (ox, oy + 8),
        (ox + 145, oy - 6),
        (ox + 152, oy + 138),
        (ox + 6, oy + 148),
    ]
    stub = [
        (ox + 145, oy + 48),
        (ox + 198, oy + 38),
        (ox + 205, oy + 88),
        (ox + 150, oy + 96),
    ]
    floor: set[tuple[int, int]] = set()
    wall: set[tuple[int, int]] = set()
    _fill_polygon(floor, room_a)
    _fill_polygon(floor, stub)
    _draw_polyline(wall, room_a, thickness=1.4)
    _draw_polyline(wall, stub, thickness=1.3)
    # doorway gap (erase a bit of shared wall)
    for y in range(int(oy + 55), int(oy + 85)):
        for x in range(int(ox + 140), int(ox + 155)):
            wall.discard((x, y))
    cab = _cabinet(wall, floor, ox + 12, oy + 18, ox + 48, oy + 55, skew=4)
    _chair_legs(wall, rng, ox + 95, oy + 90, span=7)
    _chair_legs(wall, rng, ox + 70, oy + 110, span=6)
    return {
        "floor": floor,
        "wall": wall,
        "rooms": {
            "room_a": room_a,
            "hall": stub,
            "room_blocked": cab,
        },
        "forbidden": ("room_blocked",),
        "crop": ("bbox", ox, oy, ox + 155, oy + 150),  # room_a only-ish
        "charger": (ox + 70, oy + 130),
        "robot": (ox + 55, oy + 70),
        "center": (ox + 90, oy + 80),
        # Shared house warp (visual). Live residual ≈ real SLAM noise.
        "warp_house": dict(bow=0.035, shear=0.04, twist_deg=-2.5, seed=11),
        # room_a partial is sensitive to coherent live↔golden bow/shear (false
        # ~50 cm basin). Keep residual as light wall jitter only.
        "warp_live_residual": dict(
            bow=0.0, shear=0.0, twist_deg=0.0, seed=21, jitter_px=1.0
        ),
    }


def _layout_full_map(rng: random.Random) -> dict:
    """U-shape with angled hall bridge and sofa block."""
    ox, oy = 350.0, 290.0
    room_a = [
        (ox, oy + 35),
        (ox + 105, oy + 28),
        (ox + 112, oy + 165),
        (ox - 4, oy + 170),
    ]
    hall = [
        (ox + 95, oy + 5),
        (ox + 175, oy - 8),
        (ox + 185, oy + 55),
        (ox + 100, oy + 68),
    ]
    room_b = [
        (ox + 170, oy + 30),
        (ox + 295, oy + 42),
        (ox + 288, oy + 168),
        (ox + 162, oy + 158),
    ]
    floor: set[tuple[int, int]] = set()
    wall: set[tuple[int, int]] = set()
    for poly in (room_a, hall, room_b):
        _fill_polygon(floor, poly)
        _draw_polyline(wall, poly, thickness=1.35)
    for y in range(int(oy + 40), int(oy + 60)):
        wall.discard((int(ox + 105), y))
        wall.discard((int(ox + 170), y))
    sofa = _cabinet(wall, floor, ox + 20, oy + 120, ox + 90, oy + 155, skew=-6)
    _cabinet(wall, floor, ox + 200, oy + 45, ox + 275, oy + 70, skew=5)
    _chair_legs(wall, rng, ox + 55, oy + 80, span=7)
    _chair_legs(wall, rng, ox + 230, oy + 110, span=8)
    return {
        "floor": floor,
        "wall": wall,
        "rooms": {
            "room_a": room_a,
            "hall": hall,
            "room_b": room_b,
            "room_blocked": sofa,
        },
        "forbidden": ("room_blocked",),
        "crop": None,
        "charger": (ox + 35, oy + 155),
        "robot": (ox + 60, oy + 95),
        "center": (ox + 150, oy + 95),
        "warp_house": dict(bow=0.028, shear=-0.03, twist_deg=1.2, seed=31),
        "warp_live_residual": dict(
            bow=0.0, shear=0.0, twist_deg=0.0, seed=41, jitter_px=1.2
        ),
    }


def _layout_hall_partial(rng: random.Random) -> dict:
    """Long skewed corridor between two rooms — classic false-attractor length."""
    ox, oy = 290.0, 400.0
    room_a = [
        (ox, oy),
        (ox + 75, oy - 12),
        (ox + 82, oy + 68),
        (ox + 5, oy + 78),
    ]
    hall = [
        (ox + 72, oy + 18),
        (ox + 270, oy - 5),
        (ox + 278, oy + 38),
        (ox + 78, oy + 55),
    ]
    room_b = [
        (ox + 268, oy - 20),
        (ox + 355, oy - 8),
        (ox + 348, oy + 75),
        (ox + 260, oy + 70),
    ]
    floor: set[tuple[int, int]] = set()
    wall: set[tuple[int, int]] = set()
    for poly in (room_a, hall, room_b):
        _fill_polygon(floor, poly)
        _draw_polyline(wall, poly, thickness=1.3)
    for x in range(int(ox + 72), int(ox + 82)):
        for y in range(int(oy + 25), int(oy + 48)):
            wall.discard((x, y))
    for x in range(int(ox + 260), int(ox + 272)):
        for y in range(int(oy + 15), int(oy + 45)):
            wall.discard((x, y))
    shelf = _cabinet(wall, floor, ox + 140, oy + 8, ox + 210, oy + 28, skew=8)
    _chair_legs(wall, rng, ox + 40, oy + 40, span=6)
    _chair_legs(wall, rng, ox + 310, oy + 35, span=7)
    return {
        "floor": floor,
        "wall": wall,
        "rooms": {
            "room_a": room_a,
            "hall": hall,
            "room_b": room_b,
            "room_blocked": shelf,
        },
        "forbidden": ("room_blocked",),
        "crop": ("bbox", ox + 60, oy - 10, ox + 285, oy + 60),
        "charger": (ox + 25, oy + 60),
        "robot": (ox + 40, oy + 35),
        "center": (ox + 180, oy + 30),
        "warp_house": dict(bow=0.04, shear=0.07, twist_deg=3.0, seed=51),
        "warp_live_residual": dict(
            bow=0.0, shear=0.0, twist_deg=0.0, seed=61, jitter_px=1.3
        ),
    }


def _layout_room_b_absent(rng: random.Random) -> dict:
    """T-shape with diagonal stem (room_b); live crops stem away."""
    ox, oy = 385.0, 270.0
    room_a = [
        (ox, oy + 5),
        (ox + 120, oy - 10),
        (ox + 128, oy + 95),
        (ox + 8, oy + 105),
    ]
    hall = [
        (ox + 115, oy + 25),
        (ox + 185, oy + 10),
        (ox + 195, oy + 70),
        (ox + 120, oy + 78),
    ]
    room_b = [
        (ox + 35, oy + 95),
        (ox + 105, oy + 88),
        (ox + 125, oy + 210),
        (ox + 45, oy + 218),
    ]
    floor: set[tuple[int, int]] = set()
    wall: set[tuple[int, int]] = set()
    for poly in (room_a, hall, room_b):
        _fill_polygon(floor, poly)
        _draw_polyline(wall, poly, thickness=1.35)
    for x in range(int(ox + 50), int(ox + 95)):
        for y in range(int(oy + 90), int(oy + 105)):
            wall.discard((x, y))
    for y in range(int(oy + 35), int(oy + 65)):
        wall.discard((int(ox + 118), y))
    keepout = _cabinet(wall, floor, ox + 15, oy + 20, ox + 55, oy + 50, skew=3)
    _chair_legs(wall, rng, ox + 85, oy + 55, span=7)
    _chair_legs(wall, rng, ox + 80, oy + 150, span=6)
    return {
        "floor": floor,
        "wall": wall,
        "rooms": {
            "room_a": room_a,
            "hall": hall,
            "room_b": room_b,
            "room_blocked": keepout,
        },
        "forbidden": ("room_blocked",),
        "crop": ("bbox", ox, oy - 15, ox + 200, oy + 100),  # no room_b stem
        "charger": (ox + 55, oy + 85),
        "robot": (ox + 75, oy + 45),
        "center": (ox + 100, oy + 100),
        "warp_house": dict(bow=0.032, shear=-0.045, twist_deg=-1.8, seed=71),
        # Small live crop: mild wall jitter.
        "warp_live_residual": dict(
            bow=0.0, shear=0.0, twist_deg=0.0, seed=81, jitter_px=0.8
        ),
    }


def _layout_room_b_partial(rng: random.Random) -> dict:
    """Stacked rooms with dogleg hall; live = room_b only."""
    ox, oy = 400.0, 250.0
    room_a = [
        (ox + 35, oy),
        (ox + 140, oy + 12),
        (ox + 135, oy + 85),
        (ox + 28, oy + 78),
    ]
    hall = [
        (ox + 95, oy + 75),
        (ox + 145, oy + 80),
        (ox + 155, oy + 135),
        (ox + 90, oy + 140),
    ]
    room_b = [
        (ox - 5, oy + 130),
        (ox + 190, oy + 118),
        (ox + 200, oy + 235),
        (ox + 10, oy + 245),
    ]
    floor: set[tuple[int, int]] = set()
    wall: set[tuple[int, int]] = set()
    for poly in (room_a, hall, room_b):
        _fill_polygon(floor, poly)
        _draw_polyline(wall, poly, thickness=1.35)
    for y in range(int(oy + 78), int(oy + 90)):
        for x in range(int(ox + 100), int(ox + 130)):
            wall.discard((x, y))
    for y in range(int(oy + 130), int(oy + 145)):
        for x in range(int(ox + 100), int(ox + 140)):
            wall.discard((x, y))
    desk = _cabinet(wall, floor, ox + 30, oy + 160, ox + 100, oy + 195, skew=-7)
    _chair_legs(wall, rng, ox + 90, oy + 45, span=6)
    _chair_legs(wall, rng, ox + 140, oy + 200, span=8)
    return {
        "floor": floor,
        "wall": wall,
        "rooms": {
            "room_a": room_a,
            "hall": hall,
            "room_b": room_b,
            "room_blocked": desk,
        },
        "forbidden": ("room_blocked",),
        "crop": ("bbox", ox - 10, oy + 125, ox + 205, oy + 250),
        "charger": (ox + 70, oy + 70),
        "robot": (ox + 85, oy + 40),
        "center": (ox + 100, oy + 140),
        "warp_house": dict(bow=0.038, shear=0.05, twist_deg=2.2, seed=91),
        "warp_live_residual": dict(
            bow=0.0, shear=0.0, twist_deg=0.0, seed=101, jitter_px=1.2
        ),
    }


LAYOUTS = {
    "room_a_partial": _layout_room_a_partial,
    "full_map": _layout_full_map,
    "hall_partial": _layout_hall_partial,
    "room_b_absent": _layout_room_b_absent,
    "room_b_partial": _layout_room_b_partial,
}


# --- Valetudo JSON ----------------------------------------------------------


def _px_to_cm(x: float, y: float) -> tuple[float, float]:
    return float(x * PIXEL_SIZE), float(y * PIXEL_SIZE)


def _cm_to_px(x: float, y: float) -> tuple[int, int]:
    return int(round(x / PIXEL_SIZE)), int(round(y / PIXEL_SIZE))


def _apply_set(
    pts: set[tuple[int, int]],
    theta_deg: float,
    dx_cm: float,
    dy_cm: float,
) -> set[tuple[int, int]]:
    th = math.radians(theta_deg)
    cos_t, sin_t = math.cos(th), math.sin(th)
    out: set[tuple[int, int]] = set()
    for x, y in pts:
        gx, gy = _px_to_cm(x, y)
        lx = cos_t * gx - sin_t * gy + dx_cm
        ly = sin_t * gx + cos_t * gy + dy_cm
        out.add(_cm_to_px(lx, ly))
    return out


def _layer(type_: str, pts: set[tuple[int, int]]) -> dict:
    flat: list[int] = []
    for x, y in sorted(pts):
        flat.extend((x, y))
    xs = [p[0] for p in pts] or [0]
    ys = [p[1] for p in pts] or [0]
    n = max(len(pts), 1)
    return {
        "__class": "MapLayer",
        "type": type_,
        "metaData": {"area": len(pts) * PIXEL_SIZE * PIXEL_SIZE},
        "pixels": flat,
        "compressedPixels": [],
        "dimensions": {
            "x": {
                "min": min(xs),
                "max": max(xs),
                "mid": (min(xs) + max(xs)) // 2,
                "avg": sum(xs) // n,
            },
            "y": {
                "min": min(ys),
                "max": max(ys),
                "mid": (min(ys) + max(ys)) // 2,
                "avg": sum(ys) // n,
            },
            "pixelCount": len(pts),
        },
    }


def _entity_point(type_: str, px: tuple[float, float], angle: float | None = None) -> dict:
    cm = list(_px_to_cm(*px))
    meta: dict = {}
    if angle is not None:
        meta["angle"] = angle
    return {"__class": "PointMapEntity", "metaData": meta, "points": cm, "type": type_}


def _map(
    floor: set[tuple[int, int]],
    wall: set[tuple[int, int]],
    *,
    charger_px: tuple[float, float] | None,
    robot_px: tuple[float, float] | None,
    nonce: str,
) -> dict:
    entities: list[dict] = []
    if charger_px is not None:
        entities.append(_entity_point("charger_location", charger_px))
    if robot_px is not None:
        entities.append(_entity_point("robot_position", robot_px, angle=90))
    return {
        "__class": "ValetudoMap",
        "metaData": {
            "vendorMapId": 1,
            "version": 2,
            "nonce": nonce,
            "totalLayerArea": len(floor) * PIXEL_SIZE * PIXEL_SIZE,
            "synthetic": True,
            "synthetic_style": "slam_warped",
        },
        "size": dict(MAP_SIZE),
        "pixelSize": PIXEL_SIZE,
        "layers": [_layer("floor", floor), _layer("wall", wall)],
        "entities": entities,
    }


def _crop_bbox(
    pts: set[tuple[int, int]], x0: float, y0: float, x1: float, y1: float
) -> set[tuple[int, int]]:
    return {
        p
        for p in pts
        if x0 <= p[0] <= x1 and y0 <= p[1] <= y1
    }


def _rooms_json(meta: dict, warp_kwargs: dict, cx: float, cy: float) -> list[dict]:
    forbidden = set(meta.get("forbidden") or ())
    out: list[dict] = []
    for name, poly in meta["rooms"].items():
        warped = _warp_poly(poly, cx=cx, cy=cy, **{k: warp_kwargs[k] for k in ("bow", "shear", "twist_deg")})
        inset = _inset_poly(warped, float(ROOM_INSET_PX))
        corners = [list(_px_to_cm(x, y)) for x, y in inset]
        out.append(
            {
                "name": name,
                "label": name,
                "polygon_cm": corners,
                "iterations": 1,
                "cover_mode": "bounding_box",
                "slack_cm": 50.0,
                "snap_cm": 25.0,
                "grid_cm": 50.0,
                "forbidden": name in forbidden,
                "meta": {"synthetic": True},
            }
        )
    return out


def _warp_bbox(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    cx: float,
    cy: float,
    bow: float,
    shear: float,
    twist_deg: float,
    pad: float = 4.0,
) -> tuple[float, float, float, float]:
    """Axis-aligned bbox of house-warped crop corners (plus pad)."""
    corners = _warp_poly(
        [(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
        cx=cx,
        cy=cy,
        bow=bow,
        shear=shear,
        twist_deg=twist_deg,
    )
    xs = [p[0] for p in corners]
    ys = [p[1] for p in corners]
    return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


def _write_fixture(
    name: str,
    *,
    layout: str,
    theta_deg: float,
    dx_cm: float,
    dy_cm: float,
    confidence: float,
    live_charger: bool,
    readme: str,
) -> None:
    rng = random.Random(hash(name) & 0xFFFFFFFF)
    meta = LAYOUTS[layout](rng)
    cx, cy = meta["center"]
    wh = meta["warp_house"]
    wr = meta["warp_live_residual"]

    # 1) Shared house warp — golden and live start from the same non-sterile shape.
    floor_shared = _warp_points(meta["floor"], cx=cx, cy=cy, **wh)
    wall_shared = _warp_points(meta["wall"], cx=cx, cy=cy, **wh)
    floor_g, wall_g = floor_shared, wall_shared

    # 2) Live residual on walls only (real maps: floors stay ~94%+ agreed; walls
    #    carry the centimetre-scale SLAM noise). Floor occupancy is copied from
    #    the shared house shape so GT floor-agreement stays realistic.
    floor_live_src = set(floor_shared)
    wall_live_src = _warp_points(wall_shared, cx=cx, cy=cy, **wr)
    crop = meta.get("crop")
    if crop and crop[0] == "bbox":
        _, x0, y0, x1, y1 = crop
        bx0, by0, bx1, by1 = _warp_bbox(
            x0,
            y0,
            x1,
            y1,
            cx=cx,
            cy=cy,
            bow=wh["bow"],
            shear=wh["shear"],
            twist_deg=wh["twist_deg"],
        )
        floor_live_src = _crop_bbox(floor_live_src, bx0, by0, bx1, by1)
        wall_live_src = _crop_bbox(wall_live_src, bx0, by0, bx1, by1)
    # 3) Translational snap so katalog rigid stays the geometric/likelihood GT.
    wall_live_src, floor_live_src = _snap_live_translation_to_golden(
        wall_live_src, wall_shared, floor_live_src
    )

    floor_l = _apply_set(floor_live_src, theta_deg, dx_cm, dy_cm)
    wall_l = _apply_set(wall_live_src, theta_deg, dx_cm, dy_cm)

    charger_g = meta["charger"]
    robot_g = meta["robot"]
    # Same R as map warp: a single-point polygon would get R≈1 and explode.
    floor_xs = [p[0] for p in meta["floor"]]
    floor_ys = [p[1] for p in meta["floor"]]
    entity_R = max(
        1.0,
        math.hypot(max(floor_xs) - min(floor_xs), max(floor_ys) - min(floor_ys)) * 0.55,
    )

    def _warp_pt(pt: tuple[float, float], w: dict) -> tuple[float, float]:
        th = math.radians(w["twist_deg"])
        cos_t, sin_t = math.cos(th), math.sin(th)
        dx, dy = pt[0] - cx, pt[1] - cy
        rx = cos_t * dx - sin_t * dy
        ry = sin_t * dx + cos_t * dy
        sx = rx + w["shear"] * ry
        sy = ry
        r = math.hypot(sx, sy)
        scale = 1.0 + w["bow"] * (r / entity_R) ** 2
        return (cx + sx * scale, cy + sy * scale)

    def _compose_pt(pt: tuple[float, float]) -> tuple[float, float]:
        return _warp_pt(_warp_pt(pt, wh), wr)

    charger_g_w = _warp_pt(charger_g, wh)
    robot_g_w = _warp_pt(robot_g, wh)
    charger_l_w = _compose_pt(charger_g)
    robot_l_w = _compose_pt(robot_g)
    charger_l = _apply_set(
        {(int(round(charger_l_w[0])), int(round(charger_l_w[1])))},
        theta_deg,
        dx_cm,
        dy_cm,
    ).pop()
    robot_l = _apply_set(
        {(int(round(robot_l_w[0])), int(round(robot_l_w[1])))},
        theta_deg,
        dx_cm,
        dy_cm,
    ).pop()

    dest = OUT / name
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    golden = _map(
        floor_g,
        wall_g,
        charger_px=charger_g_w,
        robot_px=robot_g_w,
        nonce=f"syn-golden-{name}",
    )
    live = _map(
        floor_l,
        wall_l,
        charger_px=charger_l if live_charger else None,
        robot_px=robot_l,
        nonce=f"syn-live-{name}",
    )
    transform = {
        "dx_cm": dx_cm,
        "dy_cm": dy_cm,
        "theta_deg": theta_deg,
        "theta_rad": math.radians(theta_deg),
        "confidence": confidence,
        "label": "ground_truth_correct",
        "source": "synthetic_generator",
        "notes": (
            "Synthetic fixture: shared house warp + mild live residual "
            "(calibrated to real private GT residuals); not a real dwelling."
        ),
        "synthetic": True,
        "layout": layout,
        "warp_house": {k: wh[k] for k in ("bow", "shear", "twist_deg")},
        "warp_live_residual": {
            k: wr[k]
            for k in ("bow", "shear", "twist_deg", "jitter_px")
            if k in wr
        },
    }
    (dest / "golden_map.json").write_text(json.dumps(golden), encoding="utf-8")
    (dest / "live_map.json").write_text(json.dumps(live), encoding="utf-8")
    (dest / "transform.json").write_text(json.dumps(transform, indent=2) + "\n", encoding="utf-8")
    (dest / "rooms.json").write_text(
        json.dumps(_rooms_json(meta, wh, cx, cy), indent=2) + "\n", encoding="utf-8"
    )
    (dest / "overlay_gt.png").write_bytes(_png_bytes())
    (dest / "README.md").write_text(
        f"# Synthetic fixture `{name}`\n\n{readme}\n\n"
        f"Layout `{layout}` with SLAM/odometry warp, skewed walls, furniture "
        f"blobs and forbidden zones. Room polys inset ~{ROOM_INSET_PX} px.\n"
        f"GT transform: θ={theta_deg}°, dx={dx_cm}, dy={dy_cm}.\n"
        "Generated by `scripts/generate_synthetic_fixtures.py`.\n",
        encoding="utf-8",
    )
    print(
        f"wrote {dest} walls_g={len(wall_g)} floor_g={len(floor_g)} "
        f"walls_l={len(wall_l)} floor_l={len(floor_l)}"
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "README.md").write_text(
        "# Synthetic fixtures\n\n"
        "Public stand-ins that mimic vacuum SLAM maps: skewed walls, mild "
        "odometry/SLAM warp (golden vs live differ), furniture as wall blobs, "
        "chair-leg islands, and forbidden-zone polygons.\n\n"
        "| Folder | Idea |\n"
        "|--------|------|\n"
        "| `room_a_partial` | Skewed room_a + stub; cabinet + chairs |\n"
        "| `full_map` | U-shape with angled hall; sofa keep-out |\n"
        "| `hall_partial` | Long skewed corridor; shelf keep-out |\n"
        "| `room_b_absent` | T-shape; live omits room_b stem |\n"
        "| `room_b_partial` | Stacked dogleg; live = room_b + desk |\n\n"
        "```bash\npython3 scripts/generate_synthetic_fixtures.py\n```\n",
        encoding="utf-8",
    )

    _write_fixture(
        "room_a_partial",
        layout="room_a_partial",
        theta_deg=-91.0,
        dx_cm=800.0,
        dy_cm=4800.0,
        confidence=0.75,
        live_charger=False,
        readme="Partial live over skewed room_a; ~−91°.",
    )
    _write_fixture(
        "full_map",
        layout="full_map",
        theta_deg=90.0,
        dx_cm=4200.0,
        dy_cm=600.0,
        confidence=0.35,
        live_charger=True,
        readme="Full U-map with angled bridge; ~+90°.",
    )
    _write_fixture(
        "hall_partial",
        layout="hall_partial",
        theta_deg=165.0,
        dx_cm=2500.0,
        dy_cm=3200.0,
        confidence=0.60,
        live_charger=False,
        readme="Corridor-heavy partial; ~+165°.",
    )
    _write_fixture(
        "room_b_absent",
        layout="room_b_absent",
        theta_deg=-178.8,
        dx_cm=5100.0,
        dy_cm=3900.0,
        confidence=0.85,
        live_charger=True,
        readme="T-shape; live without room_b stem; ~−178.8°.",
    )
    _write_fixture(
        "room_b_partial",
        layout="room_b_partial",
        theta_deg=-90.5,
        dx_cm=620.0,
        dy_cm=4900.0,
        confidence=0.72,
        live_charger=False,
        readme="Stacked layout; live = room_b only; ~−90.5°.",
    )


if __name__ == "__main__":
    main()
