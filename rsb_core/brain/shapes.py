"""Convert golden-map shapes (polygons) into Valetudo zone rectangles.

We intentionally stay coarse: one axis-aligned box around the transformed
polygon is enough. Overshooting the golden room by up to ~50 cm is fine and
avoids fiddly sampling / multi-rectangle covers.
"""

from __future__ import annotations

import math
from typing import Literal, Sequence

from rsb_core.brain.transform import MapTransform

Point = tuple[float, float]
Rect = list[float]  # [x1, y1, x2, y2]
CoverMode = Literal["bounding_box", "grid"]

# Allowed overshoot past the tight golden/live polygon outline (per side).
DEFAULT_ZONE_SLACK_CM = 50.0
# Snap box edges outward to this step so robot coords stay chunky.
DEFAULT_ZONE_SNAP_CM = 25.0


def _as_points(polygon: Sequence[Sequence[float]]) -> list[Point]:
    points: list[Point] = []
    for vertex in polygon:
        if len(vertex) < 2:
            raise ValueError(f"polygon vertex needs x,y — got {vertex}")
        points.append((float(vertex[0]), float(vertex[1])))
    if len(points) < 3:
        raise ValueError("polygon needs at least 3 points")
    return points


def bounding_box(points: Sequence[Point]) -> Rect:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def expand_rect(rect: Sequence[float], slack_cm: float) -> Rect:
    x1, y1, x2, y2 = map(float, rect)
    s = max(0.0, float(slack_cm))
    return [x1 - s, y1 - s, x2 + s, y2 + s]


def snap_rect_outward(rect: Sequence[float], snap_cm: float) -> Rect:
    """Push edges outward onto a coarse grid (never shrink the box)."""
    x1, y1, x2, y2 = map(float, rect)
    step = float(snap_cm)
    if step <= 0:
        return [x1, y1, x2, y2]
    return [
        math.floor(x1 / step) * step,
        math.floor(y1 / step) * step,
        math.ceil(x2 / step) * step,
        math.ceil(y2 / step) * step,
    ]


def loose_zone_rect(
    points: Sequence[Point],
    *,
    slack_cm: float = DEFAULT_ZONE_SLACK_CM,
    snap_cm: float = DEFAULT_ZONE_SNAP_CM,
) -> Rect:
    """Tight AABB → pad by slack → snap outward. One robot zone rectangle."""
    # Cap slack so we don't silently grow beyond the agreed tolerance.
    slack = min(max(0.0, float(slack_cm)), DEFAULT_ZONE_SLACK_CM)
    snap = min(max(0.0, float(snap_cm)), DEFAULT_ZONE_SLACK_CM)
    return snap_rect_outward(expand_rect(bounding_box(points), slack), snap)


def point_in_polygon(x: float, y: float, polygon: Sequence[Point]) -> bool:
    """Ray casting; boundary counts as inside."""
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if (yi > y) != (yj > y):
            denom = yj - yi
            if denom != 0:
                xcross = (xj - xi) * (y - yi) / denom + xi
                if x <= xcross:
                    inside = not inside
        if min(yi, yj) <= y <= max(yi, yj) and min(xi, xj) <= x <= max(xi, xj):
            if abs((xj - xi) * (y - yi) - (x - xi) * (yj - yi)) < 1e-6:
                return True
        j = i
    return inside


def sample_polygon_zones(
    polygon: Sequence[Sequence[float]],
    *,
    step_cm: float = 50.0,
) -> list[Rect]:
    """Cover a room polygon with equal zones on a fixed grid.

    The step is the zone size (the 50 cm rule). A cell is kept when its centre
    lies inside the polygon, so an L-shape does not become one bounding box.
    A tiny polygon that contains no cell centre still yields the one cell that
    holds its centroid.
    """
    points = _as_points(polygon)
    step = float(step_cm)
    if step <= 0:
        raise ValueError("step_cm must be > 0")
    x1, y1, x2, y2 = bounding_box(points)
    gx0 = math.floor(x1 / step) * step
    gy0 = math.floor(y1 / step) * step
    gx1 = math.ceil(x2 / step) * step
    gy1 = math.ceil(y2 / step) * step
    if gx1 <= gx0:
        gx1 = gx0 + step
    if gy1 <= gy0:
        gy1 = gy0 + step
    rects: list[Rect] = []
    y = gy0
    while y < gy1 - 1e-6:
        x = gx0
        while x < gx1 - 1e-6:
            if point_in_polygon(x + step / 2, y + step / 2, points):
                rects.append([x, y, x + step, y + step])
            x += step
        y += step
    if rects:
        return rects
    cx = sum(p[0] for p in points) / len(points)
    cy = sum(p[1] for p in points) / len(points)
    ox = math.floor(cx / step) * step
    oy = math.floor(cy / step) * step
    return [[ox, oy, ox + step, oy + step]]


def rect_golden_to_live(rect: Sequence[float], transform: MapTransform) -> Rect:
    """Axis-aligned golden zone → axis-aligned live zone (rotation included)."""
    if len(rect) != 4:
        raise ValueError("rectangle needs [x1,y1,x2,y2]")
    x1, y1, x2, y2 = map(float, rect)
    pts = [
        transform.apply_cm(x, y)
        for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))
    ]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


def polygon_to_rectangles(
    polygon: Sequence[Sequence[float]],
    *,
    mode: CoverMode = "bounding_box",
    slack_cm: float = DEFAULT_ZONE_SLACK_CM,
    snap_cm: float = DEFAULT_ZONE_SNAP_CM,
    grid_cm: float | None = None,
) -> list[Rect]:
    """Cover a polygon with robot rectangles (default: one loose box)."""
    points = _as_points(polygon)
    if mode != "grid":
        return [loose_zone_rect(points, slack_cm=slack_cm, snap_cm=snap_cm)]

    # Optional legacy/advanced: coarse grid cover, still padded once at the end.
    step = float(grid_cm if grid_cm is not None else max(snap_cm, 25.0))
    if step <= 0:
        raise ValueError("grid_cm must be > 0")
    x1, y1, x2, y2 = bounding_box(points)
    rects: list[Rect] = []
    y = y1
    while y < y2 - 1e-9:
        y_next = min(y + step, y2)
        x = x1
        while x < x2 - 1e-9:
            x_next = min(x + step, x2)
            # Cell center inside polygon → keep (coarse; slack handles the rest)
            cx, cy = (x + x_next) / 2, (y + y_next) / 2
            if point_in_polygon(cx, cy, points):
                rects.append(loose_zone_rect([(x, y), (x_next, y), (x_next, y_next), (x, y_next)], slack_cm=0, snap_cm=snap_cm))
            x = x_next
        y = y_next
    return rects or [loose_zone_rect(points, slack_cm=slack_cm, snap_cm=snap_cm)]


def rectangle_as_polygon(rect: Sequence[float]) -> list[list[float]]:
    """Legacy [x1,y1,x2,y2] → closed polygon ring (without repeating first point)."""
    if len(rect) != 4:
        raise ValueError("rectangle needs [x1,y1,x2,y2]")
    x1, y1, x2, y2 = map(float, rect)
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def transform_polygon(
    polygon: Sequence[Sequence[float]],
    transform: MapTransform,
) -> list[Point]:
    return [transform.apply_cm(float(p[0]), float(p[1])) for p in _as_points(polygon)]


def shapes_to_live_rectangles(
    polygon: Sequence[Sequence[float]],
    transform: MapTransform,
    *,
    mode: CoverMode = "bounding_box",
    slack_cm: float = DEFAULT_ZONE_SLACK_CM,
    snap_cm: float = DEFAULT_ZONE_SNAP_CM,
    grid_cm: float | None = None,
) -> list[Rect]:
    """Transform polygon golden→live, then one loose robot rectangle (default)."""
    live_poly = transform_polygon(polygon, transform)
    return polygon_to_rectangles(
        live_poly,
        mode=mode,
        slack_cm=slack_cm,
        snap_cm=snap_cm,
        grid_cm=grid_cm,
    )
