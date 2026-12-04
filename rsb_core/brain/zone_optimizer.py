"""Heuristic cover of a room polygon by few axis-aligned live-frame rectangles.

Not an exact NP-hard solver: raster + maximal rectangles + greedy pick + merge.

Growth: up to 5 m past the target room into free space.
Foreign rooms (unselected / other robot): at most 50 cm penetration.
Forbidden rooms (e.g. shower): at most 10 cm penetration.
Own-zone soft overlap ~50 cm. Min edge 80 cm.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from collections.abc import Callable
from typing import Sequence

from rsb_core.brain.shapes import (
    Point,
    Rect,
    _as_points,
    bounding_box,
    point_in_polygon,
)
from rsb_core.brain.transform import MapTransform

DEFAULT_MIN_EDGE_CM = 80.0
DEFAULT_MIN_CORE_EDGE_CM = 80.0  # navigable core (zone ∩ room), both axes
DEFAULT_MIN_CORE_AREA_CM2 = 5000.0  # 0.5 m² minimum core area
DEFAULT_CELL_CM = 10.0
DEFAULT_SOFT_OVERLAP_CM = 50.0
DEFAULT_MAX_EXPAND_CM = 500.0  # 5 m into free space (no floor mask)
DEFAULT_FOREIGN_OVERLAP_CM = 50.0
DEFAULT_FORBIDDEN_OVERLAP_CM = 10.0


@dataclass(frozen=True)
class ZoneOptimizeResult:
    """Live-frame rectangles plus how many interior cells stay uncovered."""

    rects: list[Rect]
    uncovered_cells: int
    frame: str = "live"


def _point_to_segment_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    if dx == 0.0 and dy == 0.0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def point_distance_to_polygon(x: float, y: float, polygon: Sequence[Point]) -> float:
    """0 inside / on boundary; otherwise distance to nearest edge."""
    if point_in_polygon(x, y, polygon):
        return 0.0
    best = float("inf")
    n = len(polygon)
    for i in range(n):
        ax, ay = polygon[i]
        bx, by = polygon[(i + 1) % n]
        best = min(best, _point_to_segment_dist(x, y, ax, ay, bx, by))
    return best


def polygon_penetration_cm(x: float, y: float, polygon: Sequence[Point]) -> float:
    """Depth inside polygon (cm); 0 if outside or on the boundary strip."""
    if not polygon or not point_in_polygon(x, y, polygon):
        return 0.0
    best = float("inf")
    n = len(polygon)
    for i in range(n):
        ax, ay = polygon[i]
        bx, by = polygon[(i + 1) % n]
        best = min(best, _point_to_segment_dist(x, y, ax, ay, bx, by))
    return 0.0 if best == float("inf") else best


def rect_live_to_golden_aabb(rect: Sequence[float], transform: MapTransform) -> Rect:
    """Live AABB → golden AABB of the four inverted corners (for map overlay)."""
    if len(rect) != 4:
        raise ValueError("rectangle needs [x1,y1,x2,y2]")
    x1, y1, x2, y2 = map(float, rect)
    pts = [
        transform.invert_cm(x, y)
        for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))
    ]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


def _rect_area(rect: Sequence[float]) -> float:
    return max(0.0, float(rect[2]) - float(rect[0])) * max(0.0, float(rect[3]) - float(rect[1]))


def _rect_overlap_extent_cm(a: Sequence[float], b: Sequence[float]) -> float:
    """Smaller axis of the intersection AABB; 0 if no overlap."""
    ix1 = max(float(a[0]), float(b[0]))
    iy1 = max(float(a[1]), float(b[1]))
    ix2 = min(float(a[2]), float(b[2]))
    iy2 = min(float(a[3]), float(b[3]))
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    return min(ix2 - ix1, iy2 - iy1)


def _clip_rect_to_bbox(rect: Sequence[float], bbox: Sequence[float], pad: float = 0.0) -> Rect | None:
    """Intersect ``rect`` with ``bbox`` grown by ``pad``; None if empty."""
    x1 = max(float(rect[0]), float(bbox[0]) - pad)
    y1 = max(float(rect[1]), float(bbox[1]) - pad)
    x2 = min(float(rect[2]), float(bbox[2]) + pad)
    y2 = min(float(rect[3]), float(bbox[3]) + pad)
    if x2 <= x1 or y2 <= y1:
        return None
    return [x1, y1, x2, y2]


def _soft_overlap_extent(
    a: Sequence[float],
    b: Sequence[float],
    room_bbox: Sequence[float],
    soft: float,
) -> float:
    """Soft-cap extent of ``a`` vs ``b`` in room_bbox ± soft; 0 if either clips empty."""
    ca = _clip_rect_to_bbox(a, room_bbox, soft)
    cb = _clip_rect_to_bbox(b, room_bbox, soft)
    if ca is None or cb is None:
        return 0.0
    return _rect_overlap_extent_cm(ca, cb)


def _cells_in_rect(
    r0: int, c0: int, r1: int, c1: int, origin_x: float, origin_y: float, cell: float
) -> Rect:
    return [
        origin_x + c0 * cell,
        origin_y + r0 * cell,
        origin_x + c1 * cell,
        origin_y + r1 * cell,
    ]


def _histogram_candidates(allowed: list[list[bool]]) -> list[tuple[int, int, int, int]]:
    """Axis-aligned rectangles inside ``allowed`` via per-row histograms."""
    if not allowed or not allowed[0]:
        return []
    rows = len(allowed)
    cols = len(allowed[0])
    heights = [0] * cols
    found: set[tuple[int, int, int, int]] = set()
    for r in range(rows):
        for c in range(cols):
            heights[c] = heights[c] + 1 if allowed[r][c] else 0
        stack: list[int] = []
        for c in range(cols + 1):
            h = heights[c] if c < cols else 0
            while stack and heights[stack[-1]] > h:
                height = heights[stack.pop()]
                right = c
                left = stack[-1] + 1 if stack else 0
                top = r - height + 1
                bottom = r + 1
                if height > 0 and right > left:
                    found.add((top, left, bottom, right))
            stack.append(c)
    return sorted(found)


def _merge_pair(a: Rect, b: Rect) -> Rect | None:
    """Merge if the union is itself a rectangle (share full side or contained)."""
    ax1, ay1, ax2, ay2 = map(float, a)
    bx1, by1, bx2, by2 = map(float, b)
    if abs(ay1 - by1) < 1e-6 and abs(ay2 - by2) < 1e-6:
        if ax2 >= bx1 - 1e-6 and bx2 >= ax1 - 1e-6:
            return [min(ax1, bx1), ay1, max(ax2, bx2), ay2]
    if abs(ax1 - bx1) < 1e-6 and abs(ax2 - bx2) < 1e-6:
        if ay2 >= by1 - 1e-6 and by2 >= ay1 - 1e-6:
            return [ax1, min(ay1, by1), ax2, max(ay2, by2)]
    return None


def core_metrics_for_rect(
    rect: Sequence[float],
    interior: Sequence[Sequence[bool]],
    *,
    origin_x: float,
    origin_y: float,
    cell: float,
) -> tuple[float, float, float, int]:
    """Return (core_width_cm, core_height_cm, core_area_cm2, interior_cell_count).

    The core is the axis-aligned bbox of interior (room) cells inside ``rect``.
    """
    rows = len(interior)
    cols = len(interior[0]) if rows else 0
    x1, y1, x2, y2 = map(float, rect)
    c0 = max(0, int(math.floor((x1 - origin_x) / cell + 1e-9)))
    r0 = max(0, int(math.floor((y1 - origin_y) / cell + 1e-9)))
    c1 = min(cols, int(math.ceil((x2 - origin_x) / cell - 1e-9)))
    r1 = min(rows, int(math.ceil((y2 - origin_y) / cell - 1e-9)))
    min_r = max_r = min_c = max_c = None
    count = 0
    for r in range(r0, r1):
        for c in range(c0, c1):
            if not interior[r][c]:
                continue
            count += 1
            if min_r is None:
                min_r = max_r = r
                min_c = max_c = c
            else:
                min_r = min(min_r, r)
                max_r = max(max_r, r)
                min_c = min(min_c, c)
                max_c = max(max_c, c)
    if count == 0 or min_r is None:
        return 0.0, 0.0, 0.0, 0
    width = (max_c - min_c + 1) * cell
    height = (max_r - min_r + 1) * cell
    area = count * cell * cell
    return float(width), float(height), float(area), count


def core_is_navigable(
    rect: Sequence[float],
    interior: Sequence[Sequence[bool]],
    *,
    origin_x: float,
    origin_y: float,
    cell: float,
    min_core_edge_cm: float = DEFAULT_MIN_CORE_EDGE_CM,
    min_core_area_cm2: float = DEFAULT_MIN_CORE_AREA_CM2,
) -> bool:
    """True if zone ∩ room has enough size for robot navigation."""
    width, height, area, _count = core_metrics_for_rect(
        rect, interior, origin_x=origin_x, origin_y=origin_y, cell=cell
    )
    return (
        width >= min_core_edge_cm - 1e-6
        and height >= min_core_edge_cm - 1e-6
        and area >= min_core_area_cm2 - 1e-6
    )


def _rect_fully_allowed(
    rect: Sequence[float],
    allowed: list[list[bool]],
    origin_x: float,
    origin_y: float,
    cell: float,
) -> bool:
    rows = len(allowed)
    cols = len(allowed[0]) if rows else 0
    x1, y1, x2, y2 = map(float, rect)
    c0 = int(round((x1 - origin_x) / cell))
    r0 = int(round((y1 - origin_y) / cell))
    c1 = int(round((x2 - origin_x) / cell))
    r1 = int(round((y2 - origin_y) / cell))
    if c0 < 0 or r0 < 0 or c1 > cols or r1 > rows or c1 <= c0 or r1 <= r0:
        return False
    for r in range(r0, r1):
        for c in range(c0, c1):
            if not allowed[r][c]:
                return False
    return True


def _to_live_polys(
    polygons: Sequence[Sequence[Sequence[float]]] | None,
    transform: MapTransform,
) -> list[list[Point]]:
    out: list[list[Point]] = []
    for poly in polygons or []:
        if not poly or len(poly) < 3:
            continue
        try:
            golden = _as_points(poly)
        except ValueError:
            continue
        out.append([transform.apply_cm(p[0], p[1]) for p in golden])
    return out


def _max_penetration(x: float, y: float, polys: Sequence[Sequence[Point]]) -> float:
    best = 0.0
    for poly in polys:
        best = max(best, polygon_penetration_cm(x, y, poly))
    return best


def neighbor_polygons_for_room(
    rooms: Sequence[object],
    room_id: str,
    *,
    peer_room_ids: set[str] | None = None,
) -> tuple[list[list[list[float]]], list[list[list[float]]]]:
    """Split map rooms into foreign (≤50 cm) and forbidden (≤10 cm) polygons."""
    peers = set(peer_room_ids or ())
    peers.add(room_id)
    foreign: list[list[list[float]]] = []
    forbidden: list[list[list[float]]] = []
    for room in rooms:
        name = str(getattr(room, "name", "") or "")
        poly = getattr(room, "polygon_cm", None) or []
        if len(poly) < 3:
            continue
        if bool(getattr(room, "forbidden", False)):
            forbidden.append(list(poly))
            continue
        if name in peers:
            continue
        foreign.append(list(poly))
    return foreign, forbidden


def optimize_room_zones(
    polygon_golden_cm: Sequence[Sequence[float]],
    transform: MapTransform,
    *,
    min_edge_cm: float = DEFAULT_MIN_EDGE_CM,
    max_expand_cm: float = DEFAULT_MAX_EXPAND_CM,
    cell_cm: float = DEFAULT_CELL_CM,
    soft_overlap_cm: float = DEFAULT_SOFT_OVERLAP_CM,
    foreign_polygons_golden: Sequence[Sequence[Sequence[float]]] | None = None,
    forbidden_polygons_golden: Sequence[Sequence[Sequence[float]]] | None = None,
    foreign_overlap_cm: float = DEFAULT_FOREIGN_OVERLAP_CM,
    forbidden_overlap_cm: float = DEFAULT_FORBIDDEN_OVERLAP_CM,
    min_core_edge_cm: float = DEFAULT_MIN_CORE_EDGE_CM,
    min_core_area_cm2: float = DEFAULT_MIN_CORE_AREA_CM2,
    # Legacy alias: treated as max_expand when callers still pass slack_cm.
    slack_cm: float | None = None,
    completed_live_cm: Callable[[float, float], bool] | None = None,
    completed_fringe_cm: float = DEFAULT_FORBIDDEN_OVERLAP_CM,
) -> ZoneOptimizeResult:
    """Cover the room in the asset's live frame with few valid rectangles.

    Expand may grow up to 5 m into free space. Navigability is enforced on the
    core (zone ∩ room): both axes ≥ min_core_edge and area ≥ min_core_area.
    No floor-mask restriction — Valetudo walls stop tunneling.

    ``completed_live_cm`` marks live-frame points already finished on this
    mission. Those cells are not a cleaning target. A rectangle may overlap
    them by about ``completed_fringe_cm`` (same order as the forbidden fringe)
    and is dropped when its in-room area is mostly already finished.
    """
    if cell_cm <= 0:
        raise ValueError("cell_cm must be > 0")
    if min_edge_cm <= 0:
        raise ValueError("min_edge_cm must be > 0")
    expand_in = float(max_expand_cm if slack_cm is None else slack_cm)
    if expand_in <= 0:
        raise ValueError("max_expand_cm must be > 0")
    expand = min(expand_in, DEFAULT_MAX_EXPAND_CM)
    foreign_budget = min(max(0.0, float(foreign_overlap_cm)), DEFAULT_FOREIGN_OVERLAP_CM)
    forbidden_budget = min(
        max(0.0, float(forbidden_overlap_cm)), DEFAULT_FORBIDDEN_OVERLAP_CM
    )
    cell = float(cell_cm)
    min_edge = float(min_edge_cm)
    min_core_edge = float(min_core_edge_cm)
    min_core_area = float(min_core_area_cm2)
    soft_overlap = max(0.0, float(soft_overlap_cm))
    min_cells = max(1, int(math.ceil(min_edge / cell - 1e-9)))

    golden = _as_points(polygon_golden_cm)
    live_poly: list[Point] = [transform.apply_cm(p[0], p[1]) for p in golden]
    foreign_live = _to_live_polys(foreign_polygons_golden, transform)
    forbidden_live = _to_live_polys(forbidden_polygons_golden, transform)

    bx1, by1, bx2, by2 = bounding_box(live_poly)
    room_bbox: Rect = [bx1, by1, bx2, by2]
    pad = expand + cell
    origin_x = math.floor((bx1 - pad) / cell) * cell
    origin_y = math.floor((by1 - pad) / cell) * cell
    end_x = math.ceil((bx2 + pad) / cell) * cell
    end_y = math.ceil((by2 + pad) / cell) * cell
    cols = max(1, int(round((end_x - origin_x) / cell)))
    rows = max(1, int(round((end_y - origin_y) / cell)))

    interior = [[False] * cols for _ in range(rows)]
    allowed = [[False] * cols for _ in range(rows)]
    done_room = [[False] * cols for _ in range(rows)]
    fringe_cm = min(max(0.0, float(completed_fringe_cm)), DEFAULT_FORBIDDEN_OVERLAP_CM)

    def _completed_here(cx: float, cy: float) -> tuple[bool, bool]:
        """Return (completed, deep). Deep cells are more than the fringe inside."""
        if completed_live_cm is None or not completed_live_cm(cx, cy):
            return False, False
        if fringe_cm <= 0:
            return True, True
        for dx, dy in (
            (fringe_cm, 0.0),
            (-fringe_cm, 0.0),
            (0.0, fringe_cm),
            (0.0, -fringe_cm),
        ):
            if not completed_live_cm(cx + dx, cy + dy):
                return True, False
        return True, True

    for r in range(rows):
        cy = origin_y + (r + 0.5) * cell
        for c in range(cols):
            cx = origin_x + (c + 0.5) * cell
            dist = point_distance_to_polygon(cx, cy, live_poly)
            inside = dist <= 1e-6
            if not inside and dist > expand + 1e-6:
                continue
            # Forbidden zones clip both room core and expand (max ~10 cm fringe).
            if _max_penetration(cx, cy, forbidden_live) > forbidden_budget + 1e-6:
                continue
            completed, deep = _completed_here(cx, cy)
            if completed and inside:
                done_room[r][c] = True
            if completed and deep:
                # Already cleaned, and not just the thin edge a new rect may touch.
                continue
            if inside:
                if not completed:
                    interior[r][c] = True
                allowed[r][c] = True
                continue
            # Expansion into free space / shallow foreign fringe only.
            if _max_penetration(cx, cy, foreign_live) > foreign_budget + 1e-6:
                continue
            allowed[r][c] = True

    interior_count = sum(1 for r in range(rows) for c in range(cols) if interior[r][c])
    if interior_count == 0:
        # Nothing to cover inside the room; do not invent a navigable core.
        return ZoneOptimizeResult(rects=[], uncovered_cells=0)

    covered = [[False] * cols for _ in range(rows)]
    chosen: list[Rect] = []

    # Prefix sums for fast interior / uncovered counts inside candidate rects.
    # ps[r+1][c+1] = sum of interior cells in [0:r, 0:c]
    ps_int = [[0] * (cols + 1) for _ in range(rows + 1)]
    for r in range(rows):
        row_sum = 0
        for c in range(cols):
            row_sum += 1 if interior[r][c] else 0
            ps_int[r + 1][c + 1] = ps_int[r][c + 1] + row_sum

    def sum_interior(r0: int, c0: int, r1: int, c1: int) -> int:
        return (
            ps_int[r1][c1]
            - ps_int[r0][c1]
            - ps_int[r1][c0]
            + ps_int[r0][c0]
        )

    ps_done = [[0] * (cols + 1) for _ in range(rows + 1)]
    for r in range(rows):
        row_sum = 0
        for c in range(cols):
            row_sum += 1 if done_room[r][c] else 0
            ps_done[r + 1][c + 1] = ps_done[r][c + 1] + row_sum

    def sum_done(r0: int, c0: int, r1: int, c1: int) -> int:
        return (
            ps_done[r1][c1]
            - ps_done[r0][c1]
            - ps_done[r1][c0]
            + ps_done[r0][c0]
        )

    def mostly_open(r0: int, c0: int, r1: int, c1: int) -> bool:
        """In-room area of the rect must still be mostly uncleaned."""
        if completed_live_cm is None:
            return True
        open_n = sum_interior(r0, c0, r1, c1)
        room_n = open_n + sum_done(r0, c0, r1, c1)
        if room_n <= 0:
            return open_n > 0
        return open_n * 2 >= room_n

    def sum_covered(r0: int, c0: int, r1: int, c1: int) -> int:
        total = 0
        for rr in range(r0, r1):
            for cc in range(c0, c1):
                if interior[rr][cc] and covered[rr][cc]:
                    total += 1
        return total

    def uncovered_interior() -> int:
        return sum(
            1
            for r in range(rows)
            for c in range(cols)
            if interior[r][c] and not covered[r][c]
        )

    def mark_covered(rect: Sequence[float]) -> None:
        x1, y1, x2, y2 = map(float, rect)
        c0 = max(0, int(math.floor((x1 - origin_x) / cell + 1e-9)))
        r0 = max(0, int(math.floor((y1 - origin_y) / cell + 1e-9)))
        c1 = min(cols, int(math.ceil((x2 - origin_x) / cell - 1e-9)))
        r1 = min(rows, int(math.ceil((y2 - origin_y) / cell - 1e-9)))
        for rr in range(r0, r1):
            for cc in range(c0, c1):
                if interior[rr][cc]:
                    covered[rr][cc] = True

    def rect_core_ok(rect: Sequence[float]) -> bool:
        return core_is_navigable(
            rect,
            interior,
            origin_x=origin_x,
            origin_y=origin_y,
            cell=cell,
            min_core_edge_cm=min_core_edge,
            min_core_area_cm2=min_core_area,
        )

    def expand_seed(
        r0: int,
        c0: int,
        r1: int,
        c1: int,
        *,
        respect_soft: Sequence[Sequence[float]] | None = None,
    ) -> tuple[int, int, int, int]:
        """Grow an interior seed into allowed free space (up to the padded grid).

        When ``respect_soft`` is set, a growth step is kept only if the resulting
        centimetre rect stays within the soft-overlap cap vs those peers (room
        neighbourhood). That lets residual room strips get a zone after large
        free-space expands already claimed neighbouring bands.
        """
        peers = list(respect_soft) if respect_soft else []

        def _soft_ok(rr0: int, cc0: int, rr1: int, cc1: int) -> bool:
            if not peers:
                return True
            trial = _cells_in_rect(rr0, cc0, rr1, cc1, origin_x, origin_y, cell)
            return all(
                _soft_overlap_extent(trial, prev, room_bbox, soft_overlap)
                <= soft_overlap + 1e-6
                for prev in peers
            )

        changed = True
        while changed:
            changed = False
            # left
            if (
                c0 > 0
                and all(allowed[r][c0 - 1] for r in range(r0, r1))
                and _soft_ok(r0, c0 - 1, r1, c1)
            ):
                c0 -= 1
                changed = True
            # right
            if (
                c1 < cols
                and all(allowed[r][c1] for r in range(r0, r1))
                and _soft_ok(r0, c0, r1, c1 + 1)
            ):
                c1 += 1
                changed = True
            # top
            if (
                r0 > 0
                and all(allowed[r0 - 1][c] for c in range(c0, c1))
                and _soft_ok(r0 - 1, c0, r1, c1)
            ):
                r0 -= 1
                changed = True
            # bottom
            if (
                r1 < rows
                and all(allowed[r1][c] for c in range(c0, c1))
                and _soft_ok(r0, c0, r1 + 1, c1)
            ):
                r1 += 1
                changed = True
        return r0, c0, r1, c1

    # Seeds from the room interior only (keeps candidate count small), then expand.
    min_core_cells = max(1, int(math.ceil(min_core_edge / cell - 1e-9)))
    seeds = [
        cand
        for cand in _histogram_candidates(interior)
        if (cand[2] - cand[0]) >= min_core_cells
        and (cand[3] - cand[1]) >= min_core_cells
    ]
    ibx1, iby1, ibx2, iby2 = bounding_box(live_poly)
    if ibx2 - ibx1 >= min_core_edge - 1e-6 and iby2 - iby1 >= min_core_edge - 1e-6:
        tight = [
            math.floor(ibx1 / cell) * cell,
            math.floor(iby1 / cell) * cell,
            math.ceil(ibx2 / cell) * cell,
            math.ceil(iby2 / cell) * cell,
        ]
        c0 = int(round((tight[0] - origin_x) / cell))
        r0 = int(round((tight[1] - origin_y) / cell))
        c1 = int(round((tight[2] - origin_x) / cell))
        r1 = int(round((tight[3] - origin_y) / cell))
        c0, r0 = max(0, c0), max(0, r0)
        c1, r1 = min(cols, c1), min(rows, r1)
        if (
            c1 > c0
            and r1 > r0
            and _rect_fully_allowed(
                _cells_in_rect(r0, c0, r1, c1, origin_x, origin_y, cell),
                allowed,
                origin_x,
                origin_y,
                cell,
            )
        ):
            seeds.append((r0, c0, r1, c1))

    expanded: list[tuple[int, int, int, int]] = []
    for seed in seeds:
        er0, ec0, er1, ec1 = expand_seed(*seed)
        if (er1 - er0) < min_cells or (ec1 - ec0) < min_cells:
            continue
        # Keep only solid allowed rectangles (no forbidden holes inside).
        if not _rect_fully_allowed(
            _cells_in_rect(er0, ec0, er1, ec1, origin_x, origin_y, cell),
            allowed,
            origin_x,
            origin_y,
            cell,
        ):
            continue
        expanded.append((er0, ec0, er1, ec1))
    # Prefer larger cores first; hard-cap candidates for worst-case rooms.
    expanded = sorted(
        set(expanded),
        key=lambda t: -((t[2] - t[0]) * (t[3] - t[1])),
    )[:400]
    uniq = expanded

    max_iters = max(1, min(interior_count, len(uniq) + 2))
    for _ in range(max_iters):
        if uncovered_interior() == 0:
            break
        best: tuple | None = None
        best_rect: Rect | None = None
        for r0, c0, r1, c1 in uniq:
            rect = _cells_in_rect(r0, c0, r1, c1, origin_x, origin_y, cell)
            w = rect[2] - rect[0]
            h = rect[3] - rect[1]
            if w < min_edge - 1e-6 or h < min_edge - 1e-6:
                continue
            if not rect_core_ok(rect):
                continue
            if not mostly_open(r0, c0, r1, c1):
                continue
            interior_cells = sum_interior(r0, c0, r1, c1)
            if interior_cells <= 0:
                continue
            overlap_cells = sum_covered(r0, c0, r1, c1)
            new_cover = interior_cells - overlap_cells
            if new_cover <= 0:
                continue
            outside = (r1 - r0) * (c1 - c0) - interior_cells
            # Soft-overlap cap applies near the room (bbox ± soft), not to free-space
            # wings that fan out past the apartment and only collide outside.
            if any(
                _soft_overlap_extent(rect, prev, room_bbox, soft_overlap)
                > soft_overlap + 1e-6
                for prev in chosen
            ):
                continue
            overlap_penalty = overlap_cells * 0.25
            score = (
                new_cover - overlap_penalty - 0.15 * outside,
                -overlap_cells,
                -outside,
                -_rect_area(rect),
                -rect[0],
                -rect[1],
            )
            if best is None or score > best:
                best = score
                best_rect = rect
        if best_rect is None:
            break
        chosen.append(best_rect)
        mark_covered(best_rect)

    # Residual fill: soft-capped expands from uncovered interior cells.
    # Maximal free-space candidates often cannot sit beside already chosen
    # bands; local soft-aware growth still covers navigable leftovers.
    residual_iters = max(1, min(interior_count, 32))
    for _ in range(residual_iters):
        if uncovered_interior() == 0:
            break
        best: tuple | None = None
        best_rect: Rect | None = None
        stride = 2
        for rr in range(0, rows, stride):
            for cc in range(0, cols, stride):
                if not interior[rr][cc] or covered[rr][cc]:
                    continue
                gr0, gc0, gr1, gc1 = expand_seed(
                    rr, cc, rr + 1, cc + 1, respect_soft=chosen
                )
                if (gr1 - gr0) < min_cells or (gc1 - gc0) < min_cells:
                    continue
                rect = _cells_in_rect(gr0, gc0, gr1, gc1, origin_x, origin_y, cell)
                if rect[2] - rect[0] < min_edge - 1e-6:
                    continue
                if rect[3] - rect[1] < min_edge - 1e-6:
                    continue
                if not _rect_fully_allowed(rect, allowed, origin_x, origin_y, cell):
                    continue
                if not rect_core_ok(rect):
                    continue
                if not mostly_open(gr0, gc0, gr1, gc1):
                    continue
                interior_cells = sum_interior(gr0, gc0, gr1, gc1)
                if interior_cells <= 0:
                    continue
                overlap_cells = sum_covered(gr0, gc0, gr1, gc1)
                new_cover = interior_cells - overlap_cells
                if new_cover <= 0:
                    continue
                if any(
                    _soft_overlap_extent(rect, prev, room_bbox, soft_overlap)
                    > soft_overlap + 1e-6
                    for prev in chosen
                ):
                    continue
                outside = (gr1 - gr0) * (gc1 - gc0) - interior_cells
                score = (
                    new_cover - 0.25 * overlap_cells - 0.15 * outside,
                    -overlap_cells,
                    -outside,
                    -_rect_area(rect),
                    -rect[0],
                    -rect[1],
                )
                if best is None or score > best:
                    best = score
                    best_rect = rect
        if best_rect is None:
            break
        chosen.append(best_rect)
        mark_covered(best_rect)

    changed = True
    while changed and len(chosen) > 1:
        changed = False
        for i in range(len(chosen)):
            for j in range(i + 1, len(chosen)):
                merged = _merge_pair(chosen[i], chosen[j])
                if merged is None:
                    continue
                if merged[2] - merged[0] < min_edge - 1e-6:
                    continue
                if merged[3] - merged[1] < min_edge - 1e-6:
                    continue
                if not _rect_fully_allowed(merged, allowed, origin_x, origin_y, cell):
                    continue
                if not rect_core_ok(merged):
                    continue
                mc0 = max(0, int(math.floor((merged[0] - origin_x) / cell + 1e-9)))
                mr0 = max(0, int(math.floor((merged[1] - origin_y) / cell + 1e-9)))
                mc1 = min(cols, int(math.ceil((merged[2] - origin_x) / cell - 1e-9)))
                mr1 = min(rows, int(math.ceil((merged[3] - origin_y) / cell - 1e-9)))
                if not mostly_open(mr0, mc0, mr1, mc1):
                    continue
                others = [chosen[k] for k in range(len(chosen)) if k not in (i, j)]
                if any(
                    _soft_overlap_extent(merged, prev, room_bbox, soft_overlap)
                    > soft_overlap + 1e-6
                    for prev in others
                ):
                    continue
                chosen = [merged] + others
                changed = True
                break
            if changed:
                break

    chosen.sort(key=lambda r: (round(r[1], 3), round(r[0], 3), round(r[2], 3), round(r[3], 3)))
    return ZoneOptimizeResult(rects=chosen, uncovered_cells=uncovered_interior())
