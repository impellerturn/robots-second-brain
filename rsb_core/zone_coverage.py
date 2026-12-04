"""Mission coverage on the fusion map (F45).

The mask lives in the golden frame. A finished zone is stamped with the
transform that was current when the rectangles were sent. A failed zone is
not stamped. The target area is the reachable part of this mission's rooms
plus the corridors between those rooms, never the rest of the floor.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Iterable, Sequence

DEFAULT_CELL_CM = 10.0
DEFAULT_MIN_EDGE_CM = 80.0
DEFAULT_MIN_CORE_AREA_CM2 = 5000.0
DEFAULT_MAX_REPLAN_ROUNDS = 8
# Same order of magnitude as the zone planner's forbidden fringe.
DEFAULT_COMPLETED_FRINGE_CM = 10.0


@dataclass
class RoomShape:
    """One mission room in golden centimetres."""

    room_id: str
    polygon_cm: Sequence[Sequence[float]]


@dataclass
class FloorWorld:
    """Walkable fusion cells the closure check can see right now.

    ``walkable`` is already footprint-cleared. Indices are
    ``floor(cm / cell_cm)``. ``start`` is the robot cell in that index space.
    """

    walkable: set[tuple[int, int]]
    start: tuple[int, int]
    rooms: list[RoomShape]
    forbidden_polygons: list[Sequence[Sequence[float]]] = field(default_factory=list)
    cell_cm: float = DEFAULT_CELL_CM


@dataclass(frozen=True)
class FloorTarget:
    """Reachable floor and the part this mission is supposed to clean."""

    reachable: frozenset[tuple[int, int]]
    target: frozenset[tuple[int, int]]
    room_cells: dict[str, frozenset[tuple[int, int]]]


@dataclass(frozen=True)
class ClosureDecision:
    """What the controller should do after the latest successful stamp."""

    needs_more: bool
    reason: str
    room_ids: tuple[str, ...]
    open_count: int


def cell_center(ix: int, iy: int, cell_cm: float) -> tuple[float, float]:
    return (ix + 0.5) * cell_cm, (iy + 0.5) * cell_cm


def _as_poly(raw: Sequence[Sequence[float]]) -> list[tuple[float, float]]:
    return [(float(p[0]), float(p[1])) for p in raw]


def _point_to_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    if dx == 0.0 and dy == 0.0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def distance_to_polygon(x: float, y: float, polygon: Sequence[Sequence[float]]) -> float:
    pts = _as_poly(polygon)
    if len(pts) < 2:
        return math.inf
    if len(pts) == 2:
        return _point_to_segment(x, y, pts[0][0], pts[0][1], pts[1][0], pts[1][1])
    best = math.inf
    for i, a in enumerate(pts):
        b = pts[(i + 1) % len(pts)]
        best = min(best, _point_to_segment(x, y, a[0], a[1], b[0], b[1]))
    return best


def point_in_polygon(x: float, y: float, polygon: Sequence[Sequence[float]]) -> bool:
    pts = _as_poly(polygon)
    if len(pts) < 3:
        return False
    if distance_to_polygon(x, y, pts) <= 1e-6:
        return True
    inside = False
    j = len(pts) - 1
    for i, (xi, yi) in enumerate(pts):
        xj, yj = pts[j]
        if ((yi > y) != (yj > y)) and (
            x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-18) + xi
        ):
            inside = not inside
        j = i
    return inside


def _snap_cell(
    cells: set[tuple[int, int]],
    start: tuple[int, int],
    *,
    max_radius: int = 30,
) -> tuple[int, int] | None:
    if start in cells:
        return start
    sx, sy = start
    for radius in range(1, max_radius + 1):
        for dx in range(-radius, radius + 1):
            for dy in range(-radius, radius + 1):
                if max(abs(dx), abs(dy)) != radius:
                    continue
                cand = (sx + dx, sy + dy)
                if cand in cells:
                    return cand
    return None


def _neighbors(cell: tuple[int, int]) -> Iterable[tuple[int, int]]:
    x, y = cell
    yield x + 1, y
    yield x - 1, y
    yield x, y + 1
    yield x, y - 1


def connected_from(
    cells: set[tuple[int, int]],
    start: tuple[int, int],
) -> set[tuple[int, int]]:
    """4-connected cells reachable from ``start`` (snapped onto ``cells``)."""
    origin = _snap_cell(cells, start)
    if origin is None:
        return set()
    seen = {origin}
    queue: deque[tuple[int, int]] = deque([origin])
    while queue:
        cur = queue.popleft()
        for nxt in _neighbors(cur):
            if nxt in cells and nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return seen


def _shortest_path(
    cells: set[tuple[int, int]],
    start: tuple[int, int],
    goal: tuple[int, int],
) -> list[tuple[int, int]] | None:
    if start == goal:
        return [start]
    if start not in cells or goal not in cells:
        return None
    parent: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
    queue: deque[tuple[int, int]] = deque([start])
    while queue:
        cur = queue.popleft()
        for nxt in _neighbors(cur):
            if nxt not in cells or nxt in parent:
                continue
            parent[nxt] = cur
            if nxt == goal:
                path = [goal]
                while path[-1] != start:
                    prev = parent[path[-1]]
                    if prev is None:
                        break
                    path.append(prev)
                path.reverse()
                return path
            queue.append(nxt)
    return None


def _erode(cells: set[tuple[int, int]], radius_cells: int) -> set[tuple[int, int]]:
    if radius_cells <= 0:
        return set(cells)
    r2 = radius_cells * radius_cells
    kept: set[tuple[int, int]] = set()
    offsets = [
        (dx, dy)
        for dx in range(-radius_cells, radius_cells + 1)
        for dy in range(-radius_cells, radius_cells + 1)
        if dx * dx + dy * dy <= r2
    ]
    for cell in cells:
        x, y = cell
        if all((x + dx, y + dy) in cells for dx, dy in offsets):
            kept.add(cell)
    return kept


def _cells_in_polygon(
    cells: Iterable[tuple[int, int]],
    polygon: Sequence[Sequence[float]],
    cell_cm: float,
) -> set[tuple[int, int]]:
    if len(polygon) < 3:
        return set()
    return {
        cell
        for cell in cells
        if point_in_polygon(*cell_center(cell[0], cell[1], cell_cm), polygon)
    }


def _room_seed(
    cells: set[tuple[int, int]],
    polygon: Sequence[Sequence[float]],
    cell_cm: float,
) -> tuple[int, int] | None:
    if not cells:
        return None
    pts = _as_poly(polygon)
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    return min(
        cells,
        key=lambda c: math.hypot(
            cell_center(c[0], c[1], cell_cm)[0] - cx,
            cell_center(c[0], c[1], cell_cm)[1] - cy,
        ),
    )


def build_floor_target(
    world: FloorWorld,
    *,
    robot_radius_cm: float = 0.0,
) -> FloorTarget:
    """Reachable floor now, then the mission's rooms and the gaps between them.

    A one-room mission does not pick up the rest of the storey: there is no
    second room, so no corridor is added. Forbidden polygons are punched out
    before connectivity. Cells the robot cannot reach from ``world.start``
    drop out of the target.
    """
    cell = float(world.cell_cm)
    if cell <= 0:
        raise ValueError("cell_cm must be > 0")
    radius_cells = 0
    if robot_radius_cm > 0:
        radius_cells = max(1, int(math.ceil(robot_radius_cm / cell)))
    walkable = _erode(set(world.walkable), radius_cells)
    for poly in world.forbidden_polygons:
        walkable -= _cells_in_polygon(walkable, poly, cell)
    reachable = connected_from(walkable, world.start)
    room_cells: dict[str, frozenset[tuple[int, int]]] = {}
    seeds: dict[str, tuple[int, int]] = {}
    for room in world.rooms:
        inside = _cells_in_polygon(reachable, room.polygon_cm, cell)
        room_cells[room.room_id] = frozenset(inside)
        seed = _room_seed(inside, room.polygon_cm, cell)
        if seed is not None:
            seeds[room.room_id] = seed
    target: set[tuple[int, int]] = set()
    for cells in room_cells.values():
        target.update(cells)
    ids = list(seeds)
    for i, left in enumerate(ids):
        for right in ids[i + 1 :]:
            path = _shortest_path(reachable, seeds[left], seeds[right])
            if path:
                target.update(path)
    return FloorTarget(
        reachable=frozenset(reachable),
        target=frozenset(target),
        room_cells=room_cells,
    )


def has_solid_core(
    cells: Iterable[tuple[int, int]],
    cell_cm: float,
    *,
    min_edge_cm: float = DEFAULT_MIN_EDGE_CM,
) -> bool:
    """True when the cells contain a solid square of the planner's min edge.

    80 cm × 80 cm is 0.64 m², which is above the 0.5 m² core minimum, so one
    solid square is the core the planner can still turn into a rectangle.
    """
    cellset = set(cells)
    if not cellset or cell_cm <= 0 or min_edge_cm <= 0:
        return False
    need = max(1, int(math.ceil(min_edge_cm / cell_cm - 1e-9)))
    if need <= 1:
        return True
    for ix, iy in cellset:
        if all(
            (ix + dx, iy + dy) in cellset
            for dy in range(need)
            for dx in range(need)
        ):
            return True
    return False


def _components(cells: Iterable[tuple[int, int]]) -> list[set[tuple[int, int]]]:
    remaining = set(cells)
    out: list[set[tuple[int, int]]] = []
    while remaining:
        start = remaining.pop()
        comp = {start}
        queue: deque[tuple[int, int]] = deque([start])
        while queue:
            cur = queue.popleft()
            for nxt in _neighbors(cur):
                if nxt in remaining:
                    remaining.remove(nxt)
                    comp.add(nxt)
                    queue.append(nxt)
        out.append(comp)
    return out


def significant_open(
    target: Iterable[tuple[int, int]],
    covered: Iterable[tuple[int, int]],
    cell_cm: float,
    *,
    min_edge_cm: float = DEFAULT_MIN_EDGE_CM,
) -> set[tuple[int, int]]:
    """Open target cells that still hold a planner-sized core."""
    open_cells = set(target) - set(covered)
    kept: set[tuple[int, int]] = set()
    for comp in _components(open_cells):
        if has_solid_core(comp, cell_cm, min_edge_cm=min_edge_cm):
            kept.update(comp)
    return kept


def assign_open_cells(
    cells: Iterable[tuple[int, int]],
    rooms: Sequence[RoomShape],
    reachable: Iterable[tuple[int, int]],
    cell_cm: float,
) -> dict[str, list[tuple[int, int]]]:
    """Give each open cell to a mission room.

    Inside a room polygon the cell belongs to that room. A corridor cell
    belongs to the mission room whose edge is nearest and that still has a
    reachable seed (the robot can get from that room to the cell). Forbidden
    cells are not in ``cells``. Rooms with no reachable seed get nothing.
    """
    reachable_set = set(reachable)
    owners: dict[str, list[tuple[int, int]]] = {room.room_id: [] for room in rooms}
    seeded = []
    for room in rooms:
        inside = _cells_in_polygon(reachable_set, room.polygon_cm, cell_cm)
        seed = _room_seed(inside, room.polygon_cm, cell_cm)
        if seed is not None:
            seeded.append(room)
    for cell in cells:
        x, y = cell_center(cell[0], cell[1], cell_cm)
        owner: str | None = None
        for room in rooms:
            if point_in_polygon(x, y, room.polygon_cm):
                owner = room.room_id
                break
        if owner is None and seeded:
            best_d = math.inf
            for room in seeded:
                dist = distance_to_polygon(x, y, room.polygon_cm)
                if dist < best_d:
                    best_d = dist
                    owner = room.room_id
        if owner is not None and owner in owners:
            owners[owner].append(cell)
    return {rid: items for rid, items in owners.items() if items}


class CoverageMask:
    """Golden-frame cells a mission run has actually finished cleaning."""

    def __init__(self, cell_cm: float = DEFAULT_CELL_CM) -> None:
        if cell_cm <= 0:
            raise ValueError("cell_cm must be > 0")
        self.cell_cm = float(cell_cm)
        self.cells: set[tuple[int, int]] = set()

    def copy(self) -> CoverageMask:
        other = CoverageMask(self.cell_cm)
        other.cells = set(self.cells)
        return other

    def contains_cm(self, x: float, y: float) -> bool:
        ix = math.floor(float(x) / self.cell_cm)
        iy = math.floor(float(y) / self.cell_cm)
        return (ix, iy) in self.cells

    def stamp_live_rects(
        self,
        rects: Sequence[Sequence[float]],
        transform: object,
        walkable: Iterable[tuple[int, int]] | None,
    ) -> int:
        """Mark walkable cells whose centre lies in a live rectangle.

        ``transform.apply_cm`` maps golden centimetres into the live frame the
        rectangles were sent in. Cells outside ``walkable`` stay clear. A
        second stamp of the same area adds nothing.
        """
        if not rects or walkable is None:
            return 0
        apply = getattr(transform, "apply_cm", None)
        if apply is None:
            raise TypeError("transform must provide apply_cm")
        boxes: list[tuple[float, float, float, float]] = []
        for rect in rects:
            if len(rect) != 4:
                continue
            x1, y1, x2, y2 = (float(v) for v in rect)
            if x1 > x2:
                x1, x2 = x2, x1
            if y1 > y2:
                y1, y2 = y2, y1
            boxes.append((x1, y1, x2, y2))
        if not boxes:
            return 0
        added = 0
        for ix, iy in walkable:
            if (ix, iy) in self.cells:
                continue
            gx, gy = cell_center(ix, iy, self.cell_cm)
            lx, ly = apply(gx, gy)
            if any(x1 <= lx <= x2 and y1 <= ly <= y2 for x1, y1, x2, y2 in boxes):
                self.cells.add((ix, iy))
                added += 1
        return added


def more_work_pending(*, rooms_left: bool, gap_remains: bool) -> bool:
    """Dock stays suppressed while another room or a real gap is still open."""
    return bool(rooms_left or gap_remains)


class CoverageRun:
    """Per-mission-run mask plus the closure loop's stop rules.

    The in-flight rectangle is only a preview. ``commit_success`` writes it;
    ``abort_zone`` drops the preview and leaves the mask as it was.
    """

    def __init__(
        self,
        cell_cm: float = DEFAULT_CELL_CM,
        *,
        max_rounds: int = DEFAULT_MAX_REPLAN_ROUNDS,
        min_edge_cm: float = DEFAULT_MIN_EDGE_CM,
    ) -> None:
        if max_rounds < 1:
            raise ValueError("max_rounds must be >= 1")
        self.mask = CoverageMask(cell_cm)
        self.max_rounds = int(max_rounds)
        self.min_edge_cm = float(min_edge_cm)
        self.rounds = 0
        self.last_open: int | None = None
        self.inflight: list[list[float]] | None = None

    @property
    def cell_cm(self) -> float:
        return self.mask.cell_cm

    def arm_zone(self, rects: Sequence[Sequence[float]]) -> None:
        self.inflight = [[float(v) for v in rect] for rect in rects]

    def abort_zone(self) -> int:
        """A failed, cancelled, or never-started zone is not coverage."""
        self.inflight = None
        return 0

    def commit_success(
        self,
        rects: Sequence[Sequence[float]],
        transform: object,
        walkable: Iterable[tuple[int, int]] | None,
    ) -> int:
        added = self.mask.stamp_live_rects(rects, transform, walkable)
        self.inflight = None
        return added

    def gap_if_stamped(
        self,
        target: Iterable[tuple[int, int]],
        rects: Sequence[Sequence[float]],
        transform: object,
        walkable: Iterable[tuple[int, int]] | None,
    ) -> bool:
        """Would a significant gap remain if the in-flight zone succeeded?"""
        preview = self.mask.copy()
        preview.stamp_live_rects(rects, transform, walkable)
        open_cells = significant_open(
            target, preview.cells, self.cell_cm, min_edge_cm=self.min_edge_cm
        )
        return bool(open_cells)

    def follow_up(
        self,
        target: FloorTarget | Iterable[tuple[int, int]],
        rooms: Sequence[RoomShape],
        *,
        reachable: Iterable[tuple[int, int]] | None = None,
    ) -> ClosureDecision:
        """Decide whether another room-wise round is needed.

        Stops when nothing significant is left, when a round does not shrink
        the open core, when no room still owns a core, or when the round cap
        is hit. The last three leave the remainder named on the decision.
        """
        if isinstance(target, FloorTarget):
            target_cells: Iterable[tuple[int, int]] = target.target
            reach_cells: Iterable[tuple[int, int]] = target.reachable
        else:
            target_cells = target
            reach_cells = reachable if reachable is not None else target_cells
        open_cells = significant_open(
            target_cells,
            self.mask.cells,
            self.cell_cm,
            min_edge_cm=self.min_edge_cm,
        )
        if not open_cells:
            return ClosureDecision(False, "covered", (), 0)
        assigned = assign_open_cells(open_cells, rooms, reach_cells, self.cell_cm)
        room_ids = tuple(
            rid
            for rid, cells in assigned.items()
            if has_solid_core(cells, self.cell_cm, min_edge_cm=self.min_edge_cm)
        )
        if self.rounds >= self.max_rounds:
            return ClosureDecision(False, "limit", room_ids, len(open_cells))
        if self.last_open is not None and len(open_cells) >= self.last_open:
            return ClosureDecision(False, "no_progress", room_ids, len(open_cells))
        if not room_ids:
            return ClosureDecision(False, "no_rect", (), len(open_cells))
        self.rounds += 1
        self.last_open = len(open_cells)
        return ClosureDecision(True, "gap", room_ids, len(open_cells))


def coverage_skip_reason(rect_count: int, uncovered_cells: int) -> str | None:
    """Why a room produced no rectangle, once coverage is in play."""
    if rect_count:
        return None
    if uncovered_cells <= 0:
        return "covered"
    return "below_min"


def remainder_label(decision: ClosureDecision) -> str:
    rooms = ", ".join(decision.room_ids) if decision.room_ids else "ohne Raum"
    return f"{decision.reason}: {decision.open_count} Zellen, Räume {rooms}"
