"""Scan until live↔golden is matchable enough (hybrid exploration).

Phase 1 — cleaning (default 2 minutes): start a normal Valetudo clean so the
robot finds open floor without brittle GoTo targets (V1 often replies
„cannot reach the target point“).

Phase 2 — freepace GoTo: drive toward **new** freespace (cells next to unknown,
not just next to walls) so the reachable floor grows as fast as possible for
matching. Planned hops publish ``path_cm`` / ``target_cm`` for the map card.

On every exit we stop an in-flight clean so the mission planner can navigate.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .map_io import ValetudoMap, parse_map
from .navigation import NavigationController, NoPathError
from .transform import MapTransform
from .valetudo_api import ValetudoApi, ValetudoApiError, robot_status_from_state

_LOGGER = logging.getLogger(__name__)

# Hard product cap: never scan longer than 10 minutes unless tests pass allow_over_cap.
DEFAULT_SCAN_MAX_SECONDS = 600.0
# First phase: let the robot explore by cleaning (no GoTo).
DEFAULT_CLEAN_PHASE_SECONDS = 120.0
DEFAULT_SCAN_POLL_SECONDS = 3.0
DEFAULT_SCAN_MIN_SEPARATION_CM = 150.0
DEFAULT_SCAN_TARGET_BATCH = 8
# Prefer goals at least this far from the robot so we leave local rooms faster.
DEFAULT_SCAN_MIN_LEAD_CM = 180.0
_NEIGHBORS_4 = ((1, 0), (-1, 0), (0, 1), (0, -1))
_NEIGHBORS_8 = _NEIGHBORS_4 + ((1, 1), (1, -1), (-1, 1), (-1, -1))

Point = tuple[float, float]
OnProgress = Callable[[dict[str, Any]], Awaitable[None] | None]
SleepFn = Callable[[float], Awaitable[None]]
TimeFn = Callable[[], float]
MatchFn = Callable[[ValetudoMap, ValetudoMap], Awaitable[MapTransform] | MapTransform]


class ScanUntilMatchAbort(Exception):
    """Scan could not continue (missing data, API error, cancel, etc.)."""


class ScanUntilMatchTimeout(ScanUntilMatchAbort):
    """Scan hit the time budget without reaching the confidence threshold."""


@dataclass
class ScanProgress:
    status: str = "idle"
    attempt: int = 0
    max_seconds: float = DEFAULT_SCAN_MAX_SECONDS
    elapsed_seconds: float = 0.0
    confidence: float | None = None
    min_confidence: float = 0.60
    target_cm: Point | None = None
    path_cm: list[Point] = field(default_factory=list)
    visited_cm: list[Point] = field(default_factory=list)
    message: str = ""
    transform: MapTransform | None = None
    mode: str = "idle"  # cleaning | goto | idle
    clean_phase_seconds: float = DEFAULT_CLEAN_PHASE_SECONDS

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "attempt": self.attempt,
            "max_seconds": self.max_seconds,
            "elapsed_seconds": self.elapsed_seconds,
            "confidence": self.confidence,
            "min_confidence": self.min_confidence,
            "target_cm": list(self.target_cm) if self.target_cm else None,
            "path_cm": [list(p) for p in self.path_cm],
            "visited_cm": [list(p) for p in self.visited_cm],
            "message": self.message,
            "transform": None if self.transform is None else self.transform.to_dict(),
            "mode": self.mode,
            "clean_phase_seconds": self.clean_phase_seconds,
        }


def clamp_scan_max_seconds(max_seconds: float, *, allow_over_cap: bool = False) -> float:
    """Validate and clamp the scan budget. Default product cap is 600 s."""
    value = float(max_seconds)
    if value <= 0:
        raise ValueError("max_seconds must be > 0")
    if not allow_over_cap and value > DEFAULT_SCAN_MAX_SECONDS:
        return DEFAULT_SCAN_MAX_SECONDS
    return value


def validate_min_confidence(min_confidence: float) -> float:
    value = float(min_confidence)
    if not 0.0 <= value <= 1.0:
        raise ValueError("min_confidence must be between 0 and 1")
    return value


def is_sufficiently_matchable(
    golden: ValetudoMap,
    live: ValetudoMap,
    min_confidence: float,
    match_fn: MatchFn | None = None,
) -> tuple[bool, MapTransform]:
    if match_fn is None:
        raise ValetudoApiError(
            "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
        )
    transform = match_fn(golden, live)
    if asyncio.iscoroutine(transform):
        raise ValetudoApiError("sync match needs a finished transform")
    return transform.confidence >= min_confidence, transform


async def async_is_sufficiently_matchable(
    golden: ValetudoMap,
    live: ValetudoMap,
    min_confidence: float,
    match_fn: MatchFn | None = None,
) -> tuple[bool, MapTransform]:
    if match_fn is None:
        raise ValetudoApiError(
            "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
        )
    result = match_fn(golden, live)
    transform = await result if asyncio.iscoroutine(result) else result
    return transform.confidence >= min_confidence, transform


def _is_wall_adjacent(
    floor: set[tuple[int, int]],
    wall: set[tuple[int, int]],
    cell: tuple[int, int],
) -> bool:
    x, y = cell
    for dx, dy in _NEIGHBORS_4:
        if (x + dx, y + dy) in wall:
            return True
    return False


def _unknown_neighbor_count(
    floor: set[tuple[int, int]],
    wall: set[tuple[int, int]],
    cell: tuple[int, int],
) -> int:
    """Count 8-neighbors that are neither floor nor wall (true unexplored)."""
    x, y = cell
    count = 0
    for dx, dy in _NEIGHBORS_8:
        n = (x + dx, y + dy)
        if n not in floor and n not in wall:
            count += 1
    return count


def _is_exploration_frontier(
    floor: set[tuple[int, int]],
    wall: set[tuple[int, int]],
    cell: tuple[int, int],
) -> bool:
    """True when the cell borders unknown map — not merely a wall edge."""
    return _unknown_neighbor_count(floor, wall, cell) > 0


def _floor_centroid_cm(
    floor: set[tuple[int, int]], pixel_size: float
) -> Point:
    sx = sy = 0.0
    n = 0
    for x, y in floor:
        sx += x * pixel_size
        sy += y * pixel_size
        n += 1
    if n <= 0:
        return (0.0, 0.0)
    return (sx / n, sy / n)


def pick_freespace_targets(
    live: ValetudoMap,
    robot_cm: Point,
    *,
    visited_cm: list[Point] | None = None,
    min_separation_cm: float = DEFAULT_SCAN_MIN_SEPARATION_CM,
    min_lead_cm: float = DEFAULT_SCAN_MIN_LEAD_CM,
    limit: int = DEFAULT_SCAN_TARGET_BATCH,
) -> list[Point]:
    """Choose GoTo goals that grow reachable floor toward unexplored space.

    Prefers cells next to **unknown** (not wall-only edges), farther from the
    known-floor centroid and from already visited hops — so the robot leaves
    small rooms (e.g. bathroom left/right scrubbing) instead of polishing walls.
    """
    if not live.floor:
        return []
    visited = list(visited_cm or [])
    ps = float(live.pixel_size)
    floor = set(live.floor.pixels)
    wall = set(live.wall.pixels) if live.wall else set()
    if not floor:
        return []

    centroid = _floor_centroid_cm(floor, ps)
    has_true_frontier = any(
        _is_exploration_frontier(floor, wall, cell) for cell in floor
    )

    candidates: list[tuple[float, Point]] = []
    step = max(1, int(round(min_separation_cm / ps / 2)) or 1)
    min_lead = max(40.0, float(min_lead_cm))
    for x, y in floor:
        unknown_n = _unknown_neighbor_count(floor, wall, (x, y))
        is_frontier = unknown_n > 0
        if has_true_frontier and not is_frontier:
            # Skip interior / wall-hugging cells when real unexplored edge exists.
            continue
        if (x % step) or (y % step):
            if not is_frontier:
                continue
        cx, cy = x * ps, y * ps
        dist_robot = math.hypot(cx - robot_cm[0], cy - robot_cm[1])
        if dist_robot < min_lead * 0.45:
            continue
        too_close = any(
            math.hypot(cx - vx, cy - vy) < min_separation_cm for vx, vy in visited
        )
        if too_close:
            continue
        dist_centroid = math.hypot(cx - centroid[0], cy - centroid[1])
        dist_visited = (
            min(math.hypot(cx - vx, cy - vy) for vx, vy in visited)
            if visited
            else dist_robot
        )
        # Push outward from the explored blob and away from recent hops.
        score = (
            400.0 * unknown_n
            + 1.6 * min(dist_centroid, 2000.0)
            + 1.0 * min(dist_robot, 1500.0)
            + 0.8 * min(dist_visited, 1500.0)
        )
        if _is_wall_adjacent(floor, wall, (x, y)) and unknown_n == 0:
            score -= 800.0
        elif _is_wall_adjacent(floor, wall, (x, y)):
            score -= 40.0  # slight preference for open doorway cells
        if dist_robot < min_lead:
            score -= (min_lead - dist_robot) * 0.5
        candidates.append((score, (cx, cy)))

    candidates.sort(key=lambda item: item[0], reverse=True)
    picked: list[Point] = []
    for _, point in candidates:
        if any(
            math.hypot(point[0] - px, point[1] - py) < min_separation_cm
            for px, py in picked
        ):
            continue
        picked.append(point)
        if len(picked) >= limit:
            break
    return picked


async def _safe_stop_clean(api: ValetudoApi) -> None:
    try:
        await api.basic_control("stop")
    except Exception as err:  # noqa: BLE001 — best effort before handoff
        _LOGGER.debug("stop after scan failed: %s", err)


async def run_scan_until_match(
    api: ValetudoApi,
    navigation: NavigationController,
    golden_raw: dict[str, Any],
    *,
    min_confidence: float,
    max_seconds: float = DEFAULT_SCAN_MAX_SECONDS,
    allow_over_cap: bool = False,
    clean_phase_seconds: float = DEFAULT_CLEAN_PHASE_SECONDS,
    poll_seconds: float = DEFAULT_SCAN_POLL_SECONDS,
    on_progress: OnProgress | None = None,
    sleep_fn: SleepFn | None = None,
    time_fn: TimeFn | None = None,
    match_fn: MatchFn | None = None,
) -> MapTransform:
    """Hybrid scan: clean exploration first, then freepace GoTo until matchable."""
    min_confidence = validate_min_confidence(min_confidence)
    max_seconds = clamp_scan_max_seconds(max_seconds, allow_over_cap=allow_over_cap)
    clean_phase_seconds = max(0.0, float(clean_phase_seconds))
    if clean_phase_seconds > max_seconds:
        clean_phase_seconds = max_seconds
    poll_seconds = max(0.2, float(poll_seconds))
    sleep = sleep_fn or asyncio.sleep
    now = time_fn or time.monotonic
    golden = parse_map(golden_raw)

    progress = ScanProgress(
        status="scanning",
        max_seconds=max_seconds,
        min_confidence=min_confidence,
        message="Starting hybrid scan (clean then GoTo)",
        mode="cleaning" if clean_phase_seconds > 0 else "goto",
        clean_phase_seconds=clean_phase_seconds,
    )

    async def _notify() -> None:
        progress.elapsed_seconds = max(0.0, now() - started)
        if on_progress:
            result = on_progress(progress.to_dict())
            if asyncio.iscoroutine(result):
                await result

    started = now()
    await _notify()

    last_transform: MapTransform | None = None
    cleaning_started = False
    visited: list[Point] = []
    goto_fail_streak = 0

    try:
        while True:
            elapsed = now() - started
            progress.elapsed_seconds = elapsed
            if elapsed >= max_seconds:
                progress.status = "timeout"
                progress.message = (
                    f"Scan timeout after {elapsed:.0f}s "
                    f"(confidence={None if last_transform is None else round(last_transform.confidence, 3)})"
                )
                await _notify()
                raise ScanUntilMatchTimeout(progress.message)

            in_clean_phase = elapsed < clean_phase_seconds
            progress.mode = "cleaning" if in_clean_phase else "goto"

            try:
                live_raw = await api.get_map()
                live = parse_map(live_raw)
            except ValetudoApiError as err:
                progress.status = "failed"
                progress.message = f"Map fetch failed: {err}"
                await _notify()
                raise ScanUntilMatchAbort(progress.message) from err
            except Exception as err:  # noqa: BLE001 — map parse / unexpected
                progress.status = "failed"
                progress.message = f"Map unusable: {err}"
                await _notify()
                raise ScanUntilMatchAbort(progress.message) from err

            try:
                ok, transform = await async_is_sufficiently_matchable(
                    golden, live, min_confidence, match_fn=match_fn
                )
            except Exception as err:  # noqa: BLE001 — match/GPU failure
                progress.status = "failed"
                progress.message = f"Match failed: {err}"
                await _notify()
                raise ScanUntilMatchAbort(progress.message) from err

            last_transform = transform
            progress.confidence = transform.confidence
            progress.transform = transform
            if ok:
                progress.status = "matched"
                progress.message = (
                    f"Matchable after {progress.mode} phase "
                    f"({progress.attempt} attempt(s)), "
                    f"confidence={transform.confidence:.3f}"
                )
                await _notify()
                return transform

            state = await api.get_state()
            status_value, _status_flag = robot_status_from_state(state)
            if status_value == "error":
                progress.status = "failed"
                progress.message = "Robot reported error during scan"
                await _notify()
                raise ScanUntilMatchAbort(progress.message)

            # --- Phase 1: cleaning exploration ---
            if in_clean_phase:
                if not cleaning_started:
                    if status_value == "cleaning":
                        cleaning_started = True
                        progress.attempt = max(1, progress.attempt)
                        progress.message = (
                            f"Already cleaning; rematching "
                            f"conf={transform.confidence:.3f}<{min_confidence:.3f}"
                        )
                    else:
                        try:
                            await api.basic_control("start")
                        except ValetudoApiError as err:
                            progress.status = "failed"
                            progress.message = f"Cleaning start failed: {err}"
                            await _notify()
                            raise ScanUntilMatchAbort(progress.message) from err
                        cleaning_started = True
                        progress.attempt = max(1, progress.attempt)
                        progress.message = (
                            f"Full clean exploration "
                            f"({clean_phase_seconds:.0f}s max) "
                            f"conf={transform.confidence:.3f}<{min_confidence:.3f}"
                        )
                    await _notify()
                else:
                    progress.attempt += 1
                    progress.message = (
                        f"Cleaning rematch #{progress.attempt} "
                        f"conf={transform.confidence:.3f}<{min_confidence:.3f}"
                    )
                    await _notify()

                remaining_clean = clean_phase_seconds - (now() - started)
                remaining_total = max_seconds - (now() - started)
                wait = min(poll_seconds, remaining_clean, remaining_total)
                if wait <= 0:
                    continue
                try:
                    await sleep(wait)
                except asyncio.CancelledError:
                    progress.status = "cancelled"
                    progress.message = "Scan cancelled"
                    await _notify()
                    raise
                continue

            # --- Transition into GoTo phase ---
            if cleaning_started:
                await _safe_stop_clean(api)
                cleaning_started = False
                progress.message = (
                    f"Clean phase done ({clean_phase_seconds:.0f}s); "
                    f"switching to freepace GoTo "
                    f"conf={transform.confidence:.3f}<{min_confidence:.3f}"
                )
                await _notify()

            # --- Phase 2: freepace GoTo ---
            if not live.floor:
                progress.message = "No floor yet for GoTo; waiting to rematch"
                await _notify()
                remaining = max_seconds - (now() - started)
                if remaining <= 0:
                    continue
                await sleep(min(2.0, remaining))
                continue

            if live.robot_cm is None:
                progress.message = "No robot pose for GoTo; waiting to rematch"
                await _notify()
                remaining = max_seconds - (now() - started)
                if remaining <= 0:
                    continue
                await sleep(min(2.0, remaining))
                continue

            targets = pick_freespace_targets(
                live,
                live.robot_cm,
                visited_cm=visited,
            )
            if not targets:
                progress.message = "No new freepace targets; waiting to rematch"
                await _notify()
                remaining = max_seconds - (now() - started)
                if remaining <= 0:
                    continue
                await sleep(min(2.0, remaining))
                continue

            target = targets[0]
            progress.attempt += 1
            progress.target_cm = target
            # Same fusion-aware planner as dock/room/click-GoTo (F31).
            navigation.set_map_fusion_context(golden, transform)
            try:
                remote = getattr(navigation, "plan_route_async", None)
                if remote is None:
                    raise ValetudoApiError(
                        "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
                    )
                route = await remote(
                    live,
                    live.robot_cm,
                    target,
                    spacing_cm=120.0,
                )
                waypoints = list(route.drive_live_cm) or [target]
            except (ValueError, NoPathError):
                waypoints = [target]
            progress.path_cm = list(waypoints)
            progress.message = (
                f"GoTo freepace scan #{progress.attempt} "
                f"→ ({target[0]:.0f},{target[1]:.0f}) "
                f"conf={transform.confidence:.3f}<{min_confidence:.3f}"
            )
            await _notify()

            async def _nav_progress(data: dict[str, Any]) -> None:
                path = data.get("path_cm")
                if isinstance(path, list) and path:
                    progress.path_cm = [
                        (float(p[0]), float(p[1]))
                        for p in path
                        if isinstance(p, (list, tuple)) and len(p) >= 2
                    ]
                goal = data.get("goal_cm") or data.get("target_cm")
                if isinstance(goal, (list, tuple)) and len(goal) >= 2:
                    progress.target_cm = (float(goal[0]), float(goal[1]))
                await _notify()

            try:
                await navigation.run_waypoints(
                    waypoints, room=None, goal_cm=target, on_progress=_nav_progress
                )
                goto_fail_streak = 0
            except asyncio.CancelledError:
                progress.status = "cancelled"
                progress.message = "Scan cancelled"
                await _notify()
                raise
            except ValetudoApiError as err:
                # V1 often cannot reach a target — skip and try another point.
                goto_fail_streak += 1
                visited.append(target)
                progress.visited_cm = list(visited)
                progress.message = (
                    f"GoTo failed ({err}); skipping target "
                    f"(streak={goto_fail_streak})"
                )
                await _notify()
                if goto_fail_streak >= 8:
                    progress.status = "failed"
                    progress.message = (
                        f"Too many GoTo failures ({goto_fail_streak}): {err}"
                    )
                    await _notify()
                    raise ScanUntilMatchAbort(progress.message) from err
                await sleep(0)
                continue

            visited.append(target)
            progress.visited_cm = list(visited)
            await sleep(0)
            _LOGGER.debug(
                "scan hop %s done, visited=%s conf_before=%s",
                progress.attempt,
                len(visited),
                transform.confidence,
            )
    finally:
        if cleaning_started:
            await _safe_stop_clean(api)
