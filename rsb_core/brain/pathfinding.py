"""A* pathfinding on Valetudo floor pixels → GoTo waypoints in cm.

Routes must stay on freespace (floor). If no floor path exists, planning
raises ``NoPathError`` — never invent a straight cut through walls.
"""

from __future__ import annotations

import heapq
import math
from typing import TYPE_CHECKING, Iterable, Sequence

from dataclasses import dataclass, replace

from rsb_core.brain.const import (
    DEFAULT_GOTO_MIN_SPACING_CM,
    DEFAULT_GOTO_SPACING_CM,
    DEFAULT_PATH_SIMPLIFY_EPSILON_CM,
    DEFAULT_PROBE_APPROACH_STANDOFF_CM,
    DEFAULT_PROBE_BEYOND_CM,
    DEFAULT_ROLLING_MIN_LEAD_CM,
    DEFAULT_ROBOT_RADIUS_CM,
    DEFAULT_ZONE_CENTER_ARRIVAL_CM,
)
from rsb_core.brain.map_io import MapLayer, ValetudoMap
from rsb_core.brain.shapes import point_in_polygon, rect_golden_to_live

if TYPE_CHECKING:
    from rsb_core.brain.transform import MapTransform

Point = tuple[float, float]


class NoPathError(ValueError):
    """No walkable floor path between start and goal (normal planning failure)."""


def map_without_forbidden_polygons(
    valetudo_map: ValetudoMap,
    polygons_cm: Sequence[Sequence[Sequence[float]]],
    *,
    keep_cm: Sequence[Point] | None = None,
) -> ValetudoMap:
    """Return a copy of ``valetudo_map`` with forbidden polygons punched from floor.

    Cells whose centre lies inside any polygon are removed so A*/carrot planning
    cannot place waypoints on stairs or other no-go areas (F25). ``keep_cm``
    points (e.g. the robot pose) stay walkable even if they fall inside a zone.
    """
    if not polygons_cm or not valetudo_map.floor:
        return valetudo_map

    polys: list[list[Point]] = []
    for raw in polygons_cm:
        if not raw or len(raw) < 3:
            continue
        polys.append([(float(p[0]), float(p[1])) for p in raw])
    if not polys:
        return valetudo_map

    ps = valetudo_map.pixel_size
    keep_cells: set[tuple[int, int]] = set()
    if keep_cm:
        for pt in keep_cells_from_points(keep_cm, ps):
            keep_cells.add(pt)

    kept: list[tuple[int, int]] = []
    for x, y in valetudo_map.floor.pixels:
        if (x, y) in keep_cells:
            kept.append((x, y))
            continue
        cx = (x + 0.5) * ps
        cy = (y + 0.5) * ps
        if any(point_in_polygon(cx, cy, poly) for poly in polys):
            continue
        kept.append((x, y))

    if len(kept) == len(valetudo_map.floor.pixels):
        return valetudo_map

    new_layers: list[MapLayer] = []
    for layer in valetudo_map.layers:
        if layer.type == "floor":
            new_layers.append(
                MapLayer(type="floor", pixels=kept, area=len(kept))
            )
        else:
            new_layers.append(layer)
    return replace(valetudo_map, layers=new_layers)


def keep_cells_from_points(
    points_cm: Sequence[Point], pixel_size: int
) -> list[tuple[int, int]]:
    """Nearest integer floor cells for keep-points (robot pose etc.)."""
    if pixel_size <= 0:
        return []
    out: list[tuple[int, int]] = []
    for pt in points_cm:
        out.append((int(round(pt[0] / pixel_size)), int(round(pt[1] / pixel_size))))
    return out


def fuse_occupancy_sets(
    *,
    base_floor: set[tuple[int, int]],
    base_wall: set[tuple[int, int]],
    overlay_floor: set[tuple[int, int]],
    overlay_wall: set[tuple[int, int]],
) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    """Apply F31 fusion rules on pixel sets in one shared frame.

    1. Start from base floor/walls (typically golden).
    2. Add overlay walls (live): block cells, remove floor there.
    3. Overlay freespace clears occupied: add floor, remove walls.
    """
    floor = set(base_floor)
    wall = set(base_wall)
    for cell in overlay_wall:
        wall.add(cell)
        floor.discard(cell)
    for cell in overlay_floor:
        floor.add(cell)
        wall.discard(cell)
    return floor, wall


def _live_pixels_to_golden(
    live_pixels: Iterable[tuple[int, int]],
    *,
    live_ps: int,
    golden_ps: int,
    transform: "MapTransform",
) -> set[tuple[int, int]]:
    """Project live pixel indices into golden pixel indices via cm transform."""
    if live_ps <= 0 or golden_ps <= 0:
        raise ValueError("pixel_size must be > 0")
    out: set[tuple[int, int]] = set()
    for lx, ly in live_pixels:
        cx = (lx + 0.5) * live_ps
        cy = (ly + 0.5) * live_ps
        gx, gy = transform.invert_cm(cx, cy)
        out.add((int(math.floor(gx / golden_ps)), int(math.floor(gy / golden_ps))))
    return out


def _golden_pixels_to_live(
    golden_pixels: Iterable[tuple[int, int]],
    *,
    golden_ps: int,
    live_ps: int,
    transform: "MapTransform",
) -> set[tuple[int, int]]:
    """Project golden pixel indices into live pixel indices (old→new for update)."""
    if live_ps <= 0 or golden_ps <= 0:
        raise ValueError("pixel_size must be > 0")
    out: set[tuple[int, int]] = set()
    for gx, gy in golden_pixels:
        cx = (gx + 0.5) * golden_ps
        cy = (gy + 0.5) * golden_ps
        lx, ly = transform.apply_cm(cx, cy)
        out.add((int(math.floor(lx / live_ps)), int(math.floor(ly / live_ps))))
    return out


def _replace_floor_wall_layers(
    template: ValetudoMap,
    floor: set[tuple[int, int]],
    wall: set[tuple[int, int]],
) -> ValetudoMap:
    new_layers: list[MapLayer] = []
    saw_floor = False
    saw_wall = False
    for layer in template.layers:
        if layer.type == "floor":
            new_layers.append(
                MapLayer(type="floor", pixels=sorted(floor), area=len(floor))
            )
            saw_floor = True
        elif layer.type == "wall":
            new_layers.append(
                MapLayer(type="wall", pixels=sorted(wall), area=len(wall))
            )
            saw_wall = True
        else:
            new_layers.append(layer)
    if not saw_floor:
        new_layers.insert(
            0, MapLayer(type="floor", pixels=sorted(floor), area=len(floor))
        )
    if not saw_wall:
        new_layers.append(
            MapLayer(type="wall", pixels=sorted(wall), area=len(wall))
        )
    return replace(template, layers=new_layers)


def fuse_maps_for_routing(
    golden_map: ValetudoMap,
    live_map: ValetudoMap,
    transform: "MapTransform",
) -> ValetudoMap:
    """Fuse golden + live into a planning map in the **golden** frame (F31).

    Live walls are projected into golden and added; live freespace clears golden
    occupied cells. Used by GoTo / section planning.
    """
    if not golden_map.floor:
        raise ValueError("Golden map has no floor layer for routing fusion")
    if not live_map.floor:
        raise ValueError("Live map has no floor layer for routing fusion")

    gps = golden_map.pixel_size
    lps = live_map.pixel_size
    if gps <= 0 or lps <= 0:
        raise ValueError("pixel_size must be > 0")

    base_floor = set(golden_map.floor.pixels)
    base_wall = set(golden_map.wall.pixels) if golden_map.wall else set()
    overlay_wall = (
        _live_pixels_to_golden(
            live_map.wall.pixels,
            live_ps=lps,
            golden_ps=gps,
            transform=transform,
        )
        if live_map.wall
        else set()
    )
    overlay_floor = _live_pixels_to_golden(
        live_map.floor.pixels,
        live_ps=lps,
        golden_ps=gps,
        transform=transform,
    )
    floor, wall = fuse_occupancy_sets(
        base_floor=base_floor,
        base_wall=base_wall,
        overlay_floor=overlay_floor,
        overlay_wall=overlay_wall,
    )
    return _replace_floor_wall_layers(golden_map, floor, wall)


def fuse_maps_for_golden_backbone(
    golden_map: ValetudoMap,
    live_map: ValetudoMap,
    transform: "MapTransform",
    *,
    sticky_cells_golden: Sequence[tuple[int, int]] | None = None,
) -> ValetudoMap:
    """Golden-frame planning map for F46: door-like live walls stay soft.

    Live walls that land on golden floor (and were not golden walls) are ignored
    so a closed door does not seal the backbone. Live walls outside golden floor
    stay hard. Sticky cells (failed probes) are hard-blocked for this run.
    Live freespace still clears golden occupied cells.
    """
    if not golden_map.floor:
        raise ValueError("Golden map has no floor layer for backbone fusion")
    if not live_map.floor:
        raise ValueError("Live map has no floor layer for backbone fusion")

    gps = golden_map.pixel_size
    lps = live_map.pixel_size
    if gps <= 0 or lps <= 0:
        raise ValueError("pixel_size must be > 0")

    base_floor = set(golden_map.floor.pixels)
    base_wall = set(golden_map.wall.pixels) if golden_map.wall else set()
    overlay_wall_raw = (
        _live_pixels_to_golden(
            live_map.wall.pixels,
            live_ps=lps,
            golden_ps=gps,
            transform=transform,
        )
        if live_map.wall
        else set()
    )
    # Soft: live wall on golden doorway floor does not seal the corridor.
    overlay_wall = {
        cell
        for cell in overlay_wall_raw
        if cell not in base_floor or cell in base_wall
    }
    overlay_floor = _live_pixels_to_golden(
        live_map.floor.pixels,
        live_ps=lps,
        golden_ps=gps,
        transform=transform,
    )
    floor, wall = fuse_occupancy_sets(
        base_floor=base_floor,
        base_wall=base_wall,
        overlay_floor=overlay_floor,
        overlay_wall=overlay_wall,
    )
    for cell in sticky_cells_golden or ():
        c = (int(cell[0]), int(cell[1]))
        wall.add(c)
        floor.discard(c)
    return _replace_floor_wall_layers(golden_map, floor, wall)


def fuse_maps_for_golden_update(
    old_golden: ValetudoMap,
    live_map: ValetudoMap,
    old_to_new: "MapTransform",
) -> ValetudoMap:
    """Fuse old golden + live into the **live** frame for the new golden (F01/F31).

    Same occupancy rules as routing fusion, but the result lives in live/new
    coordinates so rooms migrated with ``old_to_new`` stay consistent.
    Template (size, entities, meta) comes from the live map.
    """
    if not old_golden.floor:
        raise ValueError("Old golden map has no floor layer for update fusion")
    if not live_map.floor:
        raise ValueError("Live map has no floor layer for update fusion")

    gps = old_golden.pixel_size
    lps = live_map.pixel_size
    if gps <= 0 or lps <= 0:
        raise ValueError("pixel_size must be > 0")

    base_floor = _golden_pixels_to_live(
        old_golden.floor.pixels,
        golden_ps=gps,
        live_ps=lps,
        transform=old_to_new,
    )
    base_wall = (
        _golden_pixels_to_live(
            old_golden.wall.pixels,
            golden_ps=gps,
            live_ps=lps,
            transform=old_to_new,
        )
        if old_golden.wall
        else set()
    )
    overlay_wall = set(live_map.wall.pixels) if live_map.wall else set()
    overlay_floor = set(live_map.floor.pixels)
    floor, wall = fuse_occupancy_sets(
        base_floor=base_floor,
        base_wall=base_wall,
        overlay_floor=overlay_floor,
        overlay_wall=overlay_wall,
    )
    return _replace_floor_wall_layers(live_map, floor, wall)


def robot_radius_px(pixel_size: int, robot_radius_cm: float) -> int:
    """Convert robot radius in cm to whole pixels (ceil), 0 disables footprint."""
    if pixel_size <= 0:
        raise ValueError("pixel_size must be > 0")
    if robot_radius_cm < 0:
        raise ValueError("robot_radius_cm must be >= 0")
    if robot_radius_cm == 0:
        return 0
    return max(1, int(math.ceil(robot_radius_cm / float(pixel_size))))


def cell_has_footprint_clearance(
    floor: set[tuple[int, int]],
    cell: tuple[int, int],
    radius_px: int,
    *,
    wall: set[tuple[int, int]] | None = None,
) -> bool:
    """True if the robot disk centered on ``cell`` stays on floor and off walls."""
    if radius_px <= 0:
        return cell in floor and (wall is None or cell not in wall)
    blocked = wall or set()
    cx, cy = cell
    r2 = radius_px * radius_px
    for dy in range(-radius_px, radius_px + 1):
        for dx in range(-radius_px, radius_px + 1):
            if dx * dx + dy * dy > r2:
                continue
            n = (cx + dx, cy + dy)
            if n in blocked or n not in floor:
                return False
    return True


def erode_freespace(
    floor: set[tuple[int, int]],
    *,
    radius_px: int,
    wall: set[tuple[int, int]] | None = None,
) -> set[tuple[int, int]]:
    """Keep only floor cells where the robot footprint fits (F15).

    This is equivalent to growing walls/obstacles by the robot radius and then
    planning for the robot center.
    """
    if radius_px <= 0:
        return set(floor)
    return {
        cell
        for cell in floor
        if cell_has_footprint_clearance(floor, cell, radius_px, wall=wall)
    }


def _nearest_floor_cell(
    floor: set[tuple[int, int]],
    x_px: float,
    y_px: float,
    *,
    max_radius: int = 40,
) -> tuple[int, int] | None:
    tx, ty = int(round(x_px)), int(round(y_px))
    if (tx, ty) in floor:
        return tx, ty
    for radius in range(1, max_radius + 1):
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                if max(abs(dx), abs(dy)) != radius:
                    continue
                cand = (tx + dx, ty + dy)
                if cand in floor:
                    return cand
    return None


def bresenham_cells(
    a: tuple[int, int],
    b: tuple[int, int],
) -> list[tuple[int, int]]:
    """Inclusive grid cells on the straight segment from a to b."""
    x0, y0 = a
    x1, y1 = b
    cells: list[tuple[int, int]] = []
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        cells.append((x, y))
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy
    return cells


def segment_on_floor(
    floor: set[tuple[int, int]],
    a: tuple[int, int],
    b: tuple[int, int],
    *,
    wall: set[tuple[int, int]] | None = None,
) -> bool:
    """True if every cell on the a→b chord lies on floor and not on wall."""
    blocked = wall or set()
    for cell in bresenham_cells(a, b):
        if cell in blocked or cell not in floor:
            return False
    return True


def remaining_route_blocked(
    live_map: ValetudoMap,
    robot_cm: Point,
    remaining_cm: Sequence[Point],
    *,
    snap_radius: int = 40,
    robot_radius_cm: float = DEFAULT_ROBOT_RADIUS_CM,
) -> bool:
    """True if the remaining *live-executable* GoTo chain is blocked (F14/F15).

    Waypoints beyond current live coverage (fused/golden suffix into an unscanned
    room) are not treated as a live blockage — that is exploration, not an
    obstacle. Only the longest prefix that still snaps onto footprint-cleared
    live floor is checked.
    """
    if not remaining_cm:
        return False
    if not live_map.floor:
        return True
    ps = live_map.pixel_size
    floor = set(live_map.floor.pixels)
    wall = set(live_map.wall.pixels) if live_map.wall else set()
    clear = erode_freespace(
        floor, radius_px=robot_radius_px(ps, robot_radius_cm), wall=wall
    )
    if not clear:
        return True
    robot_cell = _nearest_floor_cell(
        clear, robot_cm[0] / ps, robot_cm[1] / ps, max_radius=snap_radius
    )
    if robot_cell is None:
        return True

    cells: list[tuple[int, int]] = []
    for pt in remaining_cm:
        cell = _nearest_floor_cell(
            clear, pt[0] / ps, pt[1] / ps, max_radius=snap_radius
        )
        if cell is None or cell in wall:
            # Unmapped / golden-only suffix — stop checking further.
            break
        cells.append(cell)

    if not cells:
        # Entire remaining route is off live floor → not a live obstacle.
        return False

    def _leg_blocked(a: tuple[int, int], b: tuple[int, int]) -> bool:
        # Straight chord is the fast path. String-pulled / fused waypoints often
        # cut a corner of eroded clearance while the cells stay A*-connected —
        # that is not a new obstacle (a corner cut used to abort the route).
        if segment_on_floor(clear, a, b, wall=wall):
            return False
        if a == b:
            return False
        return not bool(astar(clear, a, b))

    if _leg_blocked(robot_cell, cells[0]):
        return True
    for a, b in zip(cells, cells[1:]):
        if _leg_blocked(a, b):
            return True
    return False


def _point_on_clear_floor(
    clear: set[tuple[int, int]],
    point_cm: Point,
    *,
    pixel_size: int,
    snap_radius: int = 40,
) -> bool:
    return (
        _nearest_floor_cell(
            clear, point_cm[0] / pixel_size, point_cm[1] / pixel_size, max_radius=snap_radius
        )
        is not None
    )


def _furthest_clear_on_segment(
    clear: set[tuple[int, int]],
    a: Point,
    b: Point,
    *,
    pixel_size: int,
    snap_radius: int = 40,
    samples: int = 16,
) -> Point | None:
    """Furthest sample from a toward b that still snaps to cleared live floor."""
    if _point_on_clear_floor(clear, a, pixel_size=pixel_size, snap_radius=snap_radius):
        best: Point | None = a
    else:
        best = None
    if samples < 1:
        samples = 1
    for i in range(1, samples + 1):
        t = i / float(samples)
        pt = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        if _point_on_clear_floor(clear, pt, pixel_size=pixel_size, snap_radius=snap_radius):
            best = pt
        elif best is not None:
            break
    return best


def furthest_path_point_on_live(
    path_cm: Sequence[Point],
    live_map: ValetudoMap,
    *,
    robot_radius_cm: float = DEFAULT_ROBOT_RADIUS_CM,
    # Exact cell snap: "on the live map" must not reach outside coverage.
    snap_radius: int = 0,
) -> Point | None:
    """Furthest point along ``path_cm`` that still lies on the live cleared floor (F17).

    Walks the polyline and, on the first segment that leaves live coverage,
    returns the deepest still-clear sample toward that frontier.
    """
    if not path_cm:
        return None
    if not live_map.floor:
        return None
    ps = live_map.pixel_size
    floor = set(live_map.floor.pixels)
    wall = set(live_map.wall.pixels) if live_map.wall else set()
    clear = erode_freespace(
        floor, radius_px=robot_radius_px(ps, robot_radius_cm), wall=wall
    )
    if not clear:
        return None

    best: Point | None = None
    if _point_on_clear_floor(clear, path_cm[0], pixel_size=ps, snap_radius=snap_radius):
        best = path_cm[0]
    for a, b in zip(path_cm, path_cm[1:]):
        sample = _furthest_clear_on_segment(
            clear, a, b, pixel_size=ps, snap_radius=snap_radius
        )
        if sample is None:
            break
        best = sample
        if not _point_on_clear_floor(clear, b, pixel_size=ps, snap_radius=snap_radius):
            break
    return best


def path_arc_length_cm(path_cm: Sequence[Point]) -> float:
    total = 0.0
    for a, b in zip(path_cm, path_cm[1:]):
        total += math.hypot(b[0] - a[0], b[1] - a[1])
    return total


def point_at_arc_length(
    path_cm: Sequence[Point],
    distance_cm: float,
) -> Point | None:
    """Point at ``distance_cm`` along the polyline from the first vertex."""
    if not path_cm:
        return None
    if distance_cm <= 0:
        return path_cm[0]
    remaining = distance_cm
    for a, b in zip(path_cm, path_cm[1:]):
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        if seg <= 1e-9:
            continue
        if remaining <= seg:
            t = remaining / seg
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        remaining -= seg
    return path_cm[-1]


def path_progress_cm(path_cm: Sequence[Point], point_cm: Point) -> float:
    """Approximate arc-length progress of ``point_cm`` along ``path_cm``."""
    if not path_cm:
        return 0.0
    best_d = float("inf")
    best_prog = 0.0
    prog = 0.0
    for a, b in zip(path_cm, path_cm[1:]):
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        if seg <= 1e-9:
            continue
        t = max(
            0.0,
            min(
                1.0,
                (
                    (point_cm[0] - a[0]) * (b[0] - a[0])
                    + (point_cm[1] - a[1]) * (b[1] - a[1])
                )
                / (seg * seg),
            ),
        )
        proj = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        d = math.hypot(point_cm[0] - proj[0], point_cm[1] - proj[1])
        if d < best_d:
            best_d = d
            best_prog = prog + t * seg
        prog += seg
    d_end = math.hypot(point_cm[0] - path_cm[-1][0], point_cm[1] - path_cm[-1][1])
    if d_end < best_d:
        return path_arc_length_cm(path_cm)
    return best_prog


def select_rolling_carrot(
    path_cm: Sequence[Point],
    robot_cm: Point,
    live_map: ValetudoMap,
    *,
    robot_radius_cm: float = DEFAULT_ROBOT_RADIUS_CM,
    min_lead_cm: float = DEFAULT_ROLLING_MIN_LEAD_CM,
    snap_radius: int = 0,
    goal_cm: Point | None = None,
    arrival_cm: float = 45.0,
) -> Point | None:
    """Pick a far live-map GoTo target on our path (F17).

    Intermediate GoTos must sit at least ``min_lead_cm`` from the robot (hard).
    A short live frontier is **not** emitted — callers wait for map growth.
    Exception: the real ``goal_cm`` (or when remaining distance to goal is
    already ≤ ``min_lead_cm``) may be closer for the final approach.
    """
    if not path_cm:
        return None
    if min_lead_cm < 0:
        raise ValueError("min_lead_cm must be >= 0")

    furthest = furthest_path_point_on_live(
        path_cm,
        live_map,
        robot_radius_cm=robot_radius_cm,
        snap_radius=snap_radius,
    )
    if furthest is None:
        return None

    goal: Point = goal_cm if goal_cm is not None else path_cm[-1]
    arrival = max(float(arrival_cm), 1.0)
    dist_f = math.hypot(furthest[0] - robot_cm[0], furthest[1] - robot_cm[1])
    dist_goal = math.hypot(goal[0] - robot_cm[0], goal[1] - robot_cm[1])
    furthest_is_goal = (
        math.hypot(furthest[0] - goal[0], furthest[1] - goal[1]) <= arrival
    )

    if dist_f >= min_lead_cm:
        return furthest

    # Prefer a point at min_lead on the live prefix when the frontier reaches it.
    along = point_at_arc_length([robot_cm, *path_cm], min_lead_cm)
    if along is not None and (
        path_progress_cm(path_cm, along)
        <= path_progress_cm(path_cm, furthest) + 1.0
    ):
        dist_along = math.hypot(along[0] - robot_cm[0], along[1] - robot_cm[1])
        if dist_along >= min_lead_cm - 1e-6:
            return along

    # Final approach only: allow a short GoTo to the real goal.
    if furthest_is_goal or dist_goal <= min_lead_cm:
        return goal if dist_goal <= min_lead_cm else furthest

    return None


def astar(
    floor: set[tuple[int, int]],
    start: tuple[int, int],
    goal: tuple[int, int],
) -> list[tuple[int, int]] | None:
    """8-connected A* on pixel cells. Returns path including start and goal."""
    if start not in floor or goal not in floor:
        return None

    def heuristic(a: tuple[int, int], b: tuple[int, int]) -> float:
        return math.hypot(a[0] - b[0], a[1] - b[1])

    open_heap: list[tuple[float, tuple[int, int]]] = [(0.0, start)]
    came_from: dict[tuple[int, int], tuple[int, int]] = {}
    g_score: dict[tuple[int, int], float] = {start: 0.0}
    closed: set[tuple[int, int]] = set()

    while open_heap:
        _, current = heapq.heappop(open_heap)
        if current in closed:
            continue
        if current == goal:
            path = [current]
            while current in came_from:
                current = came_from[current]
                path.append(current)
            path.reverse()
            return path
        closed.add(current)
        cx, cy = current
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                neighbor = (cx + dx, cy + dy)
                if neighbor not in floor or neighbor in closed:
                    continue
                step = math.hypot(dx, dy)
                tentative = g_score[current] + step
                if tentative >= g_score.get(neighbor, float("inf")):
                    continue
                came_from[neighbor] = current
                g_score[neighbor] = tentative
                heapq.heappush(open_heap, (tentative + heuristic(neighbor, goal), neighbor))
    return None


def downsample_floor(
    pixels: Iterable[tuple[int, int]],
    *,
    step: int,
) -> set[tuple[int, int]]:
    """Keep cells on a coarser grid for faster planning.

    Note: coarse 8-connected A* can jump thin walls — prefer ``grid_step_px=1``
    for navigation, or use ``plan_goto_waypoints`` which plans on fine floor.
    """
    if step <= 1:
        return set(pixels)
    return {(x // step * step, y // step * step) for x, y in pixels}


def _point_line_distance_px(
    point: tuple[int, int],
    start: tuple[int, int],
    end: tuple[int, int],
) -> float:
    """Perpendicular distance from ``point`` to the line through start→end."""
    x0, y0 = point
    x1, y1 = start
    x2, y2 = end
    dx = x2 - x1
    dy = y2 - y1
    if dx == 0 and dy == 0:
        return math.hypot(x0 - x1, y0 - y1)
    t = ((x0 - x1) * dx + (y0 - y1) * dy) / float(dx * dx + dy * dy)
    proj_x = x1 + t * dx
    proj_y = y1 + t * dy
    return math.hypot(x0 - proj_x, y0 - proj_y)


def simplify_path_px(
    path_px: Sequence[tuple[int, int]],
    *,
    epsilon_px: float,
    floor: set[tuple[int, int]] | None = None,
) -> list[tuple[int, int]]:
    """Douglas-Peucker simplify; never keep a chord that leaves ``floor`` (F16)."""
    if len(path_px) <= 2:
        return list(path_px)
    if epsilon_px < 0:
        raise ValueError("epsilon_px must be >= 0")

    pts = list(path_px)

    def _rec(segment: list[tuple[int, int]]) -> list[tuple[int, int]]:
        if len(segment) <= 2:
            return list(segment)
        start, end = segment[0], segment[-1]
        chord_ok = floor is None or segment_on_floor(floor, start, end)
        max_d = -1.0
        idx = -1
        for i in range(1, len(segment) - 1):
            d = _point_line_distance_px(segment[i], start, end)
            if d > max_d:
                max_d = d
                idx = i
        must_split = (not chord_ok) or (idx >= 0 and max_d > epsilon_px)
        if not must_split:
            return [start, end]
        if idx < 0:
            idx = len(segment) // 2
        left = _rec(segment[: idx + 1])
        right = _rec(segment[idx:])
        return left[:-1] + right

    return _rec(pts)


def string_pull_path_px(
    path_px: Sequence[tuple[int, int]],
    *,
    floor: set[tuple[int, int]] | None = None,
) -> list[tuple[int, int]]:
    """Keep only bend points: jump to the furthest cell with a clear chord."""
    if len(path_px) <= 2:
        return list(path_px)
    n = len(path_px)
    kept = [0]
    i = 0
    while i < n - 1:
        furthest = i + 1
        for j in range(i + 1, n):
            if floor is not None and not segment_on_floor(floor, path_px[i], path_px[j]):
                break
            furthest = j
        if furthest <= i:
            furthest = i + 1
        kept.append(furthest)
        i = furthest
    return [path_px[k] for k in kept]


def densify_path_cm(
    path_cm: Sequence[Point],
    *,
    spacing_cm: float,
    min_spacing_cm: float,
) -> list[Point]:
    """Insert intermediate points on long clear legs; never denser than min_spacing."""
    if not path_cm:
        return []
    if len(path_cm) == 1:
        return [path_cm[0]]
    if spacing_cm <= 0:
        raise ValueError("spacing_cm must be > 0")
    if min_spacing_cm < 0:
        raise ValueError("min_spacing_cm must be >= 0")
    min_sp = min(min_spacing_cm, spacing_cm)

    out: list[Point] = [path_cm[0]]
    for dest in path_cm[1:]:
        prev = out[-1]
        dist = math.hypot(dest[0] - prev[0], dest[1] - prev[1])
        if dist <= spacing_cm or dist < 1e-6:
            if dest != out[-1]:
                out.append(dest)
            continue
        steps = max(1, int(math.floor(dist / spacing_cm)))
        for s in range(1, steps):
            t = (s * spacing_cm) / dist
            pt = (prev[0] + t * (dest[0] - prev[0]), prev[1] + t * (dest[1] - prev[1]))
            if math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) >= min_sp:
                out.append(pt)
        if dest != out[-1]:
            # Drop a near-duplicate densify point before the vertex.
            if (
                len(out) > 1
                and math.hypot(dest[0] - out[-1][0], dest[1] - out[-1][1]) < min_sp
            ):
                out[-1] = dest
            else:
                out.append(dest)
    return out


def enforce_min_spacing_cm(
    path_cm: Sequence[Point],
    *,
    min_spacing_cm: float,
) -> list[Point]:
    """Drop intermediate points closer than ``min_spacing_cm``; always keep ends."""
    if len(path_cm) <= 2:
        return list(path_cm)
    if min_spacing_cm <= 0:
        return list(path_cm)
    out: list[Point] = [path_cm[0]]
    goal = path_cm[-1]
    for pt in path_cm[1:-1]:
        if math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) >= min_spacing_cm:
            out.append(pt)
    if goal != out[-1]:
        if (
            len(out) > 1
            and math.hypot(goal[0] - out[-1][0], goal[1] - out[-1][1]) < min_spacing_cm
        ):
            out[-1] = goal
        else:
            out.append(goal)
    return out


def path_to_waypoints_cm(
    path_px: Sequence[tuple[int, int]],
    *,
    pixel_size: int,
    spacing_cm: float = DEFAULT_GOTO_SPACING_CM,
    floor: set[tuple[int, int]] | None = None,
    min_spacing_cm: float = DEFAULT_GOTO_MIN_SPACING_CM,
    simplify_epsilon_cm: float = DEFAULT_PATH_SIMPLIFY_EPSILON_CM,
) -> list[Point]:
    """Thin a pixel path into GoTo waypoints (F16).

    1. Collapse near-collinear A* stairs (Douglas-Peucker) when the chord stays
       on floor — removes pointless zig-zag segments.
    2. String-pull to the furthest clear cell (only real bend points remain).
    3. Densify very long legs to about ``spacing_cm``, but never place
       consecutive intermediate points closer than ``min_spacing_cm`` (≥70 cm).
    """
    if not path_px:
        return []
    if len(path_px) == 1:
        x, y = path_px[0]
        return [(x * pixel_size, y * pixel_size)]
    if pixel_size <= 0:
        raise ValueError("pixel_size must be > 0")

    epsilon_px = max(0.0, simplify_epsilon_cm / float(pixel_size))
    simplified = simplify_path_px(path_px, epsilon_px=epsilon_px, floor=floor)
    pulled = string_pull_path_px(simplified, floor=floor)
    path_cm = [(p[0] * pixel_size, p[1] * pixel_size) for p in pulled]
    # Densify long clear legs to ~spacing_cm. Do NOT globally enforce min
    # spacing afterwards — that would drop tight bend vertices and re-introduce
    # wall cuts on short detours.
    return densify_path_cm(
        path_cm, spacing_cm=spacing_cm, min_spacing_cm=min_spacing_cm
    )


def polygon_centroid(polygon: Sequence[Sequence[float]]) -> Point:
    xs = [float(p[0]) for p in polygon]
    ys = [float(p[1]) for p in polygon]
    return sum(xs) / len(xs), sum(ys) / len(ys)


def point_near_floor(
    valetudo_map: ValetudoMap,
    point_cm: Point,
    *,
    grid_step_px: int = 1,
    max_radius: int = 40,
) -> bool:
    """True if point_cm snaps to a walkable floor cell within max_radius."""
    if not valetudo_map.floor:
        return False
    ps = valetudo_map.pixel_size
    floor = downsample_floor(valetudo_map.floor.pixels, step=max(1, grid_step_px))
    return (
        _nearest_floor_cell(
            floor, point_cm[0] / ps, point_cm[1] / ps, max_radius=max_radius
        )
        is not None
    )


def snap_point_to_floor_cm(
    valetudo_map: ValetudoMap,
    point_cm: Point,
    *,
    max_radius: int = 80,
) -> Point | None:
    """Nearest walkable floor cell to ``point_cm``, or None if none within radius."""
    if not valetudo_map.floor:
        return None
    ps = valetudo_map.pixel_size
    cell = _nearest_floor_cell(
        set(valetudo_map.floor.pixels),
        float(point_cm[0]) / ps,
        float(point_cm[1]) / ps,
        max_radius=max_radius,
    )
    if cell is None:
        return None
    return cell[0] * ps, cell[1] * ps


def plan_goto_waypoints(
    live_map: ValetudoMap,
    start_cm: Point,
    goal_cm: Point,
    *,
    grid_step_px: int = 1,
    spacing_cm: float = DEFAULT_GOTO_SPACING_CM,
    robot_radius_cm: float = DEFAULT_ROBOT_RADIUS_CM,
    min_spacing_cm: float = DEFAULT_GOTO_MIN_SPACING_CM,
    simplify_epsilon_cm: float = DEFAULT_PATH_SIMPLIFY_EPSILON_CM,
) -> list[Point]:
    """Plan GoTo waypoints on footprint-cleared floor freespace (F15/F16).

    The search grid is the floor eroded by ``robot_radius_cm`` so the robot
    body does not clip walls. ``robot_radius_cm=0`` disables the footprint.
    Waypoints are string-pulled and spaced at least ``min_spacing_cm`` apart
    when the floor allows (F16).

    Raises:
        ValueError: missing floor / start or goal not near clear floor.
        NoPathError: start and goal are clear but not connected (normal error).
    """
    if not live_map.floor:
        raise ValueError("Live map has no floor layer — robot has no session map yet")

    ps = live_map.pixel_size
    # Always search on the fine floor so thin walls cannot be jumped (F06-S22).
    # grid_step_px > 1 is accepted for API compat but ignored for the search grid.
    _ = grid_step_px
    floor = set(live_map.floor.pixels)
    wall = set(live_map.wall.pixels) if live_map.wall else set()
    radius_px = robot_radius_px(ps, robot_radius_cm)
    clear = erode_freespace(floor, radius_px=radius_px, wall=wall)
    if not clear:
        raise NoPathError(
            "No footprint-cleared freespace — corridors narrower than the robot"
        )

    start = _nearest_floor_cell(clear, start_cm[0] / ps, start_cm[1] / ps)
    goal = _nearest_floor_cell(clear, goal_cm[0] / ps, goal_cm[1] / ps)
    if start is None or goal is None:
        raise ValueError(
            "Start or goal not near footprint-cleared walkable floor"
        )

    if start == goal:
        return [(start[0] * ps, start[1] * ps)]

    path = astar(clear, start, goal)
    if not path:
        raise NoPathError(
            "No footprint-cleared freespace path between start and goal"
        )

    waypoints = path_to_waypoints_cm(
        path,
        pixel_size=ps,
        spacing_cm=spacing_cm,
        floor=clear,
        min_spacing_cm=min_spacing_cm,
        simplify_epsilon_cm=simplify_epsilon_cm,
    )
    if not waypoints:
        raise NoPathError("Path thinning produced an empty waypoint list")
    return waypoints


def _live_executable_prefix(
    golden_wps: Sequence[Point],
    live_map: ValetudoMap,
    transform: "MapTransform",
    *,
    robot_radius_cm: float,
) -> list[Point]:
    """Keep the longest fused/golden path prefix that still sits on live floor."""
    if not live_map.floor:
        raise ValueError("Live map has no floor layer — cannot execute sections")
    ps = live_map.pixel_size
    floor = set(live_map.floor.pixels)
    wall = set(live_map.wall.pixels) if live_map.wall else set()
    clear = erode_freespace(
        floor,
        radius_px=robot_radius_px(ps, robot_radius_cm),
        wall=wall,
    )
    live_wps: list[Point] = []
    for gp in golden_wps:
        lp = transform.apply_cm(gp[0], gp[1])
        cell = _nearest_floor_cell(clear if clear else floor, lp[0] / ps, lp[1] / ps)
        if cell is None:
            break
        live_wps.append((cell[0] * ps, cell[1] * ps))
    return live_wps


def drive_path_from_plan(
    waypoints_live_cm: Sequence[Point],
    golden_path_cm: Sequence[Point] | None,
    transform: "MapTransform | None",
    goal_live_cm: Point,
) -> list[Point]:
    """Prefer the full fused golden path in live frame for rolling GoTo (F17/F31).

    The live-executable prefix alone ends at the current scan frontier; if that
    were the driven route, map growth could not push the carrot further toward
    the goal. Projecting the full fused path lets ``furthest_path_point_on_live``
    advance as free space appears.
    """
    goal = (float(goal_live_cm[0]), float(goal_live_cm[1]))
    if golden_path_cm and transform is not None:
        drive = [transform.apply_cm(p[0], p[1]) for p in golden_path_cm]
        if not drive:
            drive = [goal]
        elif drive[-1] != goal:
            drive.append(goal)
        return drive
    drive = [(float(p[0]), float(p[1])) for p in waypoints_live_cm]
    if not drive:
        return [goal]
    if drive[-1] != goal:
        drive.append(goal)
    return drive


@dataclass(frozen=True)
class LiveBlockProbe:
    """First live blockage on a golden backbone path (F46 door probe)."""

    approach_cm: Point  # live cm — staging point still on live clear
    beyond_cm: Point  # live cm — GoTo target past the blockage
    block_cells_golden: tuple[tuple[int, int], ...]
    path_index: int  # index into densified golden path at first blocked sample


def _live_clear_sets(
    live_map: ValetudoMap,
    *,
    robot_radius_cm: float,
) -> tuple[set[tuple[int, int]], set[tuple[int, int]], set[tuple[int, int]], int]:
    if not live_map.floor:
        raise ValueError("Live map has no floor layer")
    ps = live_map.pixel_size
    floor = set(live_map.floor.pixels)
    wall = set(live_map.wall.pixels) if live_map.wall else set()
    clear = erode_freespace(
        floor, radius_px=robot_radius_px(ps, robot_radius_cm), wall=wall
    )
    return floor, wall, clear, ps


def first_live_block_on_golden_path(
    path_golden_cm: Sequence[Point],
    live_map: ValetudoMap,
    transform: "MapTransform",
    *,
    robot_radius_cm: float = DEFAULT_ROBOT_RADIUS_CM,
    approach_standoff_cm: float = DEFAULT_PROBE_APPROACH_STANDOFF_CM,
    beyond_distance_cm: float = DEFAULT_PROBE_BEYOND_CM,
    robot_golden_cm: Point | None = None,
    sample_step_cm: float = 5.0,
    skip_probed_cells: Sequence[tuple[int, int]] | None = None,
) -> LiveBlockProbe | None:
    """Find the first live wall/clearance block along a golden backbone path.

    Returns approach (live, before door) and beyond (live projection of a golden
    point past the door). Blocks already marked sticky are skipped so the same
    geometry is not probed twice in one run.
    """
    if not path_golden_cm:
        return None
    if robot_radius_cm < 0:
        raise ValueError("robot_radius_cm must be >= 0")
    floor, wall, clear, ps = _live_clear_sets(
        live_map, robot_radius_cm=robot_radius_cm
    )
    if not clear:
        clear = floor
    skip = {(int(c[0]), int(c[1])) for c in (skip_probed_cells or ())}

    step = max(float(sample_step_cm), 1.0)
    densified = densify_path_cm(
        path_golden_cm,
        spacing_cm=step,
        min_spacing_cm=min(step, DEFAULT_GOTO_MIN_SPACING_CM),
    )
    if len(densified) < 2:
        densified = [(float(p[0]), float(p[1])) for p in path_golden_cm]
    if len(densified) < 2:
        return None

    # Progress along densified path; optionally skip geometry already behind robot.
    start_i = 0
    if robot_golden_cm is not None:
        robot_prog = path_progress_cm(densified, robot_golden_cm)
        for i, pt in enumerate(densified):
            if path_progress_cm(densified, pt) + 1e-6 >= robot_prog:
                start_i = i
                break

    blocked_i: int | None = None
    block_cells: list[tuple[int, int]] = []
    for i in range(start_i, len(densified)):
        gp = densified[i]
        lp = transform.apply_cm(gp[0], gp[1])
        gx = int(round(gp[0] / ps))
        gy = int(round(gp[1] / ps))
        gcell = (gx, gy)
        if gcell in skip:
            continue
        live_cell = _nearest_floor_cell(
            clear if clear else floor, lp[0] / ps, lp[1] / ps, max_radius=2
        )
        # Hard live wall cell (even if nearest clear snap fails) counts as block.
        wall_hit = False
        lx = int(round(lp[0] / ps))
        ly = int(round(lp[1] / ps))
        if (lx, ly) in wall:
            wall_hit = True
        if live_cell is None or wall_hit:
            blocked_i = i
            # Collect a short run of blocked cells and thicken sideways so a
            # door column cannot be slipped around by a one-cell sticky line.
            thicken = max(1, int(math.ceil(robot_radius_cm / max(ps, 1))) + 1)
            for j in range(i, min(len(densified), i + 8)):
                gj = densified[j]
                cx = int(round(gj[0] / ps))
                cy = int(round(gj[1] / ps))
                for dx in range(-thicken, thicken + 1):
                    for dy in range(-thicken, thicken + 1):
                        block_cells.append((cx + dx, cy + dy))
            break

    if blocked_i is None:
        return None

    # Approach: walk backward from block until live-clear and standoff distance.
    block_prog = path_arc_length_cm(densified[: blocked_i + 1])
    approach_target_prog = max(0.0, block_prog - max(approach_standoff_cm, 1.0))
    approach_g = point_at_arc_length(densified, approach_target_prog) or densified[
        max(0, blocked_i - 1)
    ]
    approach_l = transform.apply_cm(approach_g[0], approach_g[1])
    # Snap approach onto live clear if possible.
    acell = _nearest_floor_cell(
        clear, approach_l[0] / ps, approach_l[1] / ps, max_radius=40
    )
    if acell is not None:
        approach_l = (acell[0] * ps, acell[1] * ps)
    else:
        # Search earlier samples for a clear staging point.
        for i in range(blocked_i - 1, -1, -1):
            cand_l = transform.apply_cm(densified[i][0], densified[i][1])
            cell = _nearest_floor_cell(
                clear, cand_l[0] / ps, cand_l[1] / ps, max_radius=2
            )
            if cell is not None and (cell[0], cell[1]) not in wall:
                approach_l = (cell[0] * ps, cell[1] * ps)
                approach_g = densified[i]
                break

    # Beyond: arc length past the blockage along the golden path.
    beyond_prog = block_prog + max(beyond_distance_cm, approach_standoff_cm + 1.0)
    total = path_arc_length_cm(densified)
    beyond_g = point_at_arc_length(densified, min(beyond_prog, total)) or densified[-1]
    beyond_l = transform.apply_cm(beyond_g[0], beyond_g[1])

    # Deduplicate sticky cells while preserving order.
    seen: set[tuple[int, int]] = set()
    uniq: list[tuple[int, int]] = []
    for c in block_cells:
        if c not in seen:
            seen.add(c)
            uniq.append(c)

    if math.hypot(
        approach_l[0] - beyond_l[0], approach_l[1] - beyond_l[1]
    ) < 1.0:
        # Force beyond further along the path when standoff collapsed.
        beyond_g = (
            point_at_arc_length(
                densified, min(total, block_prog + max(beyond_distance_cm, 20.0))
            )
            or densified[-1]
        )
        beyond_l = transform.apply_cm(beyond_g[0], beyond_g[1])

    return LiveBlockProbe(
        approach_cm=(float(approach_l[0]), float(approach_l[1])),
        beyond_cm=(float(beyond_l[0]), float(beyond_l[1])),
        block_cells_golden=tuple(uniq),
        path_index=int(blocked_i),
    )


def plan_golden_backbone(
    live_map: ValetudoMap,
    start_live_cm: Point,
    goal_live_cm: Point,
    *,
    golden_map: ValetudoMap,
    transform: "MapTransform",
    goal_golden_cm: Point | None = None,
    grid_step_px: int = 1,
    spacing_cm: float = DEFAULT_GOTO_SPACING_CM,
    robot_radius_cm: float = DEFAULT_ROBOT_RADIUS_CM,
    min_spacing_cm: float = DEFAULT_GOTO_MIN_SPACING_CM,
    forbidden_live_cm: Sequence[Sequence[Sequence[float]]] | None = None,
    forbidden_golden_cm: Sequence[Sequence[Sequence[float]]] | None = None,
    sticky_cells_golden: Sequence[tuple[int, int]] | None = None,
) -> tuple[list[Point], list[Point], str]:
    """Plan on golden backbone: soft live walls on golden floor (F46).

    Returns ``(waypoints_live_cm, path_golden_cm, \"golden_probe\")``.
    """
    if robot_radius_cm < 0:
        raise ValueError("robot_radius_cm must be >= 0")
    if not golden_map.floor:
        raise ValueError("Golden map has no floor layer for golden backbone")
    live_plan = map_without_forbidden_polygons(
        live_map,
        forbidden_live_cm or (),
        keep_cm=[start_live_cm],
    )
    start_g = transform.invert_cm(start_live_cm[0], start_live_cm[1])
    goal_g = goal_golden_cm or transform.invert_cm(goal_live_cm[0], goal_live_cm[1])
    backbone = fuse_maps_for_golden_backbone(
        golden_map,
        live_map,
        transform,
        sticky_cells_golden=sticky_cells_golden,
    )
    backbone_plan = map_without_forbidden_polygons(
        backbone,
        forbidden_golden_cm or (),
        keep_cm=[start_g],
    )
    golden_wps = plan_goto_waypoints(
        backbone_plan,
        start_g,
        goal_g,
        grid_step_px=grid_step_px,
        spacing_cm=spacing_cm,
        robot_radius_cm=robot_radius_cm,
        min_spacing_cm=min_spacing_cm,
    )
    if not golden_wps:
        raise NoPathError("Golden backbone planning returned an empty path")
    live_wps = _live_executable_prefix(
        golden_wps,
        live_plan,
        transform,
        robot_radius_cm=robot_radius_cm,
    )
    if not live_wps:
        # Still return golden path; drive_path_from_plan projects full polyline.
        live_wps = [transform.apply_cm(golden_wps[0][0], golden_wps[0][1])]
    return live_wps, list(golden_wps), "golden_probe"


def plan_point_goto_sections(
    live_map: ValetudoMap,
    start_live_cm: Point,
    goal_live_cm: Point,
    *,
    golden_map: ValetudoMap | None = None,
    transform: MapTransform | None = None,
    goal_golden_cm: Point | None = None,
    grid_step_px: int = 1,
    spacing_cm: float = DEFAULT_GOTO_SPACING_CM,
    robot_radius_cm: float = DEFAULT_ROBOT_RADIUS_CM,
    min_spacing_cm: float = DEFAULT_GOTO_MIN_SPACING_CM,
    forbidden_live_cm: Sequence[Sequence[Sequence[float]]] | None = None,
    forbidden_golden_cm: Sequence[Sequence[Sequence[float]]] | None = None,
) -> tuple[list[Point], list[Point], str]:
    """Plan GoTo waypoints with live+golden fusion when both are available (F31).

    Returns ``(waypoints_live_cm, path_golden_cm, strategy)`` where strategy is
    ``fused_sections``, ``direct_live``, or ``sections_frontier``.

    With golden+transform: plan on the fused map (live walls added, live freespace
    clears golden occupied), then keep the live-executable prefix. Without golden,
    plan on live only. Forbidden polygons (F25) are punched out before planning.
    Callers that drive with a rolling carrot should pass the result through
    ``drive_path_from_plan`` so the route includes the fused suffix.
    """
    live_plan = map_without_forbidden_polygons(
        live_map,
        forbidden_live_cm or (),
        keep_cm=[start_live_cm],
    )

    if golden_map is not None and transform is not None:
        if not golden_map.floor:
            raise ValueError("Golden map has no floor layer for section navigation")
        start_g = transform.invert_cm(start_live_cm[0], start_live_cm[1])
        goal_g = goal_golden_cm or transform.invert_cm(
            goal_live_cm[0], goal_live_cm[1]
        )
        fused = fuse_maps_for_routing(golden_map, live_map, transform)
        fused_plan = map_without_forbidden_polygons(
            fused,
            forbidden_golden_cm or (),
            keep_cm=[start_g],
        )
        golden_wps = plan_goto_waypoints(
            fused_plan,
            start_g,
            goal_g,
            grid_step_px=grid_step_px,
            spacing_cm=spacing_cm,
            robot_radius_cm=robot_radius_cm,
            min_spacing_cm=min_spacing_cm,
        )
        if not golden_wps:
            raise NoPathError("Fused section planning returned an empty path")
        live_wps = _live_executable_prefix(
            golden_wps,
            live_plan,
            transform,
            robot_radius_cm=robot_radius_cm,
        )
        if not live_wps:
            raise NoPathError("No reachable live section toward goal (frontier empty)")
        return live_wps, list(golden_wps), "fused_sections"

    try:
        live_wps = plan_goto_waypoints(
            live_plan,
            start_live_cm,
            goal_live_cm,
            grid_step_px=grid_step_px,
            spacing_cm=spacing_cm,
            robot_radius_cm=robot_radius_cm,
            min_spacing_cm=min_spacing_cm,
        )
        return live_wps, [], "direct_live"
    except (ValueError, NoPathError) as err:
        raise NoPathError(
            "Goal not reachable on live map and no golden map/transform for "
            "fused section navigation"
        ) from err


def goal_inside_room_live(
    live_map: ValetudoMap,
    room_polygon_live: Sequence[Sequence[float]],
    *,
    require_floor: bool = True,
) -> Point:
    """Pick a walkable goal inside the live room polygon (centroid or nearest floor).

    When ``require_floor`` is true (default), raise if no floor cell lies inside
    the polygon (F06-S11).
    """
    cx, cy = polygon_centroid(room_polygon_live)
    return clamp_goal_to_room_floor(
        live_map,
        room_polygon_live,
        (cx, cy),
        require_floor=require_floor,
    )


def clamp_goal_to_room_floor(
    live_map: ValetudoMap,
    room_polygon_live: Sequence[Sequence[float]],
    preferred_cm: Point,
    *,
    require_floor: bool = True,
) -> Point:
    """Snap a preferred goal onto walkable floor **inside** the room polygon (F06-G09).

    Cleaning-zone AABBs can expand past walls; their centre must not become the
    GoTo target or the robot aims outside the house and never arrives.
    """
    poly = [(float(p[0]), float(p[1])) for p in room_polygon_live]
    px, py = float(preferred_cm[0]), float(preferred_cm[1])
    cx, cy = polygon_centroid(room_polygon_live)
    if not live_map.floor:
        if require_floor:
            raise ValueError("Live map has no floor layer for room goal")
        if point_in_polygon(px, py, poly):
            return px, py
        return cx, cy

    ps = live_map.pixel_size
    floor = set(live_map.floor.pixels)

    def _best_inside(near: Point) -> Point | None:
        # Prefer a floor cell near ``near`` that still lies inside the polygon.
        cell = _nearest_floor_cell(
            floor, near[0] / ps, near[1] / ps, max_radius=60
        )
        if cell is not None:
            gx, gy = cell[0] * ps, cell[1] * ps
            if point_in_polygon(gx, gy, poly):
                return gx, gy
        best: Point | None = None
        best_d = float("inf")
        nx, ny = near
        for x, y in live_map.floor.pixels:
            fx, fy = x * ps, y * ps
            if not point_in_polygon(fx, fy, poly):
                continue
            d = (fx - nx) ** 2 + (fy - ny) ** 2
            if d < best_d:
                best_d = d
                best = (fx, fy)
        return best

    for candidate in ((px, py), (cx, cy)):
        hit = _best_inside(candidate)
        if hit is not None:
            return hit
    if require_floor:
        raise ValueError("Room polygon has no walkable interior floor cell")
    return cx, cy


def point_in_axis_rect(x: float, y: float, rect: Sequence[float]) -> bool:
    """True if (x,y) lies inside an axis-aligned ``[x1,y1,x2,y2]`` rectangle."""
    if len(rect) != 4:
        return False
    x1, y1, x2, y2 = (float(v) for v in rect)
    return min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2)


def zone_centers_live_cm(
    zones: Sequence[dict | Sequence[float]] | None,
    *,
    frame: str = "live",
    transform: "MapTransform | None" = None,
) -> list[tuple[float, float]]:
    """Live-frame centres of zone rects (mission dicts or bare ``[x1,y1,x2,y2]``)."""
    centers: list[tuple[float, float]] = []
    for zone in zones or []:
        if isinstance(zone, dict):
            rect = zone.get("rect_cm") or []
        else:
            rect = zone
        if len(rect) != 4:
            continue
        if frame == "live":
            live_rect = [float(v) for v in rect]
        else:
            if transform is None:
                continue
            live_rect = [float(v) for v in rect_golden_to_live(rect, transform)]
        centers.append(
            (
                0.5 * (live_rect[0] + live_rect[2]),
                0.5 * (live_rect[1] + live_rect[3]),
            )
        )
    return centers


def robot_near_any_zone_center_live(
    robot_live_cm: Sequence[float] | None,
    zones: Sequence[dict | Sequence[float]] | None,
    *,
    frame: str = "live",
    transform: "MapTransform | None" = None,
    radius_cm: float = DEFAULT_ZONE_CENTER_ARRIVAL_CM,
) -> bool:
    """True when the live robot is within ``radius_cm`` of any zone centre.

    Kept for helpers/tests; mission/clean Anfahrt uses room-centre arrival
    (F08-G06). Zone rects may be mission dicts or bare ``[x1,y1,x2,y2]``.
    ``frame="golden"`` maps rects through ``transform`` first.
    """
    if robot_live_cm is None or len(robot_live_cm) < 2:
        return False
    rx = float(robot_live_cm[0])
    ry = float(robot_live_cm[1])
    limit = float(radius_cm)
    limit_sq = limit * limit
    for cx, cy in zone_centers_live_cm(zones, frame=frame, transform=transform):
        dx = rx - cx
        dy = ry - cy
        if dx * dx + dy * dy <= limit_sq:
            return True
    return False


def goal_inside_zone_live(
    live_map: ValetudoMap,
    zone_rect_cm: Sequence[float],
    room_polygon_live: Sequence[Sequence[float]] | None = None,
    *,
    robot_radius_cm: float = DEFAULT_ROBOT_RADIUS_CM,
) -> Point:
    """Pick a footprint-cleared free cell inside a cleaning-zone AABB (F06-G09).

    Zone centres often land on walls, furniture, or thin corridors the body cannot
    occupy. Prefer eroded freespace inside the rect (near the centre); fall back
    to raw floor in the rect; finally clamp into the room polygon if given.
    """
    if len(zone_rect_cm) != 4:
        raise ValueError("zone_rect_cm must be [x1,y1,x2,y2]")
    x1, y1, x2, y2 = (float(v) for v in zone_rect_cm)
    cx = 0.5 * (x1 + x2)
    cy = 0.5 * (y1 + y2)
    poly = (
        [(float(p[0]), float(p[1])) for p in room_polygon_live]
        if room_polygon_live is not None
        else None
    )

    if not live_map.floor:
        if poly is not None:
            return clamp_goal_to_room_floor(
                live_map, poly, (cx, cy), require_floor=False
            )
        return cx, cy

    ps = live_map.pixel_size
    floor = set(live_map.floor.pixels)
    wall = set(live_map.wall.pixels) if live_map.wall else set()
    clear = erode_freespace(
        floor, radius_px=robot_radius_px(ps, robot_radius_cm), wall=wall
    )

    def _in_zone(fx: float, fy: float) -> bool:
        if not point_in_axis_rect(fx, fy, zone_rect_cm):
            return False
        if poly is not None and not point_in_polygon(fx, fy, poly):
            return False
        return True

    def _best_in(pool: set[tuple[int, int]]) -> Point | None:
        # Prefer cells near the geometric centre that still sit in the zone.
        cell = _nearest_floor_cell(pool, cx / ps, cy / ps, max_radius=80)
        if cell is not None:
            gx, gy = cell[0] * ps, cell[1] * ps
            if _in_zone(gx, gy):
                return gx, gy
        best: Point | None = None
        best_d = float("inf")
        for x, y in pool:
            fx, fy = x * ps, y * ps
            if not _in_zone(fx, fy):
                continue
            d = (fx - cx) ** 2 + (fy - cy) ** 2
            if d < best_d:
                best_d = d
                best = (fx, fy)
        return best

    for pool in (clear, floor):
        hit = _best_in(pool)
        if hit is not None:
            return hit

    # Zone has no free live cell yet (partial scan / unscanned room). Keep the
    # geometric centre (or room centroid) so Golden-fusion routing can drive
    # there and expand Live (F06-G09 / F08-G01) — do not abort the mission.
    if poly is not None:
        return clamp_goal_to_room_floor(
            live_map, poly, (cx, cy), require_floor=False
        )
    return cx, cy


def goal_approach_live(
    live_map: ValetudoMap,
    *,
    golden_map: ValetudoMap | None,
    transform: "MapTransform | None",
    room_polygon_golden: Sequence[Sequence[float]],
    zone_rect_live: Sequence[float] | None = None,
    forbidden_golden_cm: Sequence[Sequence[Sequence[float]]] | None = None,
    robot_live_cm: Point | None = None,
    robot_radius_cm: float = DEFAULT_ROBOT_RADIUS_CM,
) -> Point:
    """Pick an approach goal in live cm for room/zone Anfahrt (F06-G09 / F25).

    Prefer a footprint-cleared cell on the **fused** map inside the room
    (golden frame), closest to the robot — that is the natural doorway entry.
    Reject cells inside forbidden polygons. Fall back to live-floor / geometric
    zone centre when fusion is unavailable.
    """
    poly_g = [(float(p[0]), float(p[1])) for p in room_polygon_golden]
    if len(poly_g) < 3:
        raise ValueError("room polygon needs ≥3 points")

    if (
        golden_map is not None
        and golden_map.floor
        and transform is not None
        and live_map.floor
    ):
        fused = fuse_maps_for_routing(golden_map, live_map, transform)
        fused_plan = map_without_forbidden_polygons(
            fused, forbidden_golden_cm or ()
        )
        ps = fused_plan.pixel_size
        floor = set(fused_plan.floor.pixels) if fused_plan.floor else set()
        wall = set(fused_plan.wall.pixels) if fused_plan.wall else set()
        clear = erode_freespace(
            floor, radius_px=robot_radius_px(ps, robot_radius_cm), wall=wall
        )
        pool = clear if clear else floor
        robot_g: Point | None = None
        if robot_live_cm is not None:
            robot_g = transform.invert_cm(robot_live_cm[0], robot_live_cm[1])
        zone_live = (
            [float(v) for v in zone_rect_live]
            if zone_rect_live is not None and len(zone_rect_live) == 4
            else None
        )

        best: Point | None = None
        best_d = float("inf")
        for x, y in pool:
            gx, gy = x * ps, y * ps
            if not point_in_polygon(gx, gy, poly_g):
                continue
            lx, ly = transform.apply_cm(gx, gy)
            if zone_live is not None and not point_in_axis_rect(lx, ly, zone_live):
                # Prefer in-zone, but allow near-zone later if none found.
                continue
            if robot_g is None:
                d = 0.0
            else:
                d = (gx - robot_g[0]) ** 2 + (gy - robot_g[1]) ** 2
            if d < best_d:
                best_d = d
                best = (lx, ly)
        if best is None and zone_live is not None:
            # No fused cell in zone∩room — take nearest fused cell in room.
            for x, y in pool:
                gx, gy = x * ps, y * ps
                if not point_in_polygon(gx, gy, poly_g):
                    continue
                lx, ly = transform.apply_cm(gx, gy)
                if robot_g is None:
                    d = 0.0
                else:
                    d = (gx - robot_g[0]) ** 2 + (gy - robot_g[1]) ** 2
                if d < best_d:
                    best_d = d
                    best = (lx, ly)
        if best is not None:
            return best

    # Live-only / no fusion: existing helpers.
    poly_live = (
        [
            list(transform.apply_cm(float(p[0]), float(p[1])))
            for p in poly_g
        ]
        if transform is not None
        else [list(p) for p in poly_g]
    )
    if zone_rect_live is not None and len(zone_rect_live) == 4:
        return goal_inside_zone_live(
            live_map, zone_rect_live, poly_live, robot_radius_cm=robot_radius_cm
        )
    return goal_inside_room_live(
        live_map, poly_live, require_floor=False
    )
