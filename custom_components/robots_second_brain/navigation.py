"""Section-wise GoTo navigation with rolling carrot targets and live re-routing."""

from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Sequence

from .const import (
    DEFAULT_GOTO_POLL_SECONDS,
    DEFAULT_GOTO_SETTLE_SECONDS,
    DEFAULT_GOTO_SPACING_CM,
    DEFAULT_PROBE_APPROACH_STANDOFF_CM,
    DEFAULT_PROBE_BEYOND_CM,
    DEFAULT_PROBE_ONBOARD_SETTLE_S,
    DEFAULT_PROBE_PUSH_MAX,
    DEFAULT_PROBE_PUSH_TIMEOUT_S,
    DEFAULT_REROUTE_TRANSFORM_THETA_DEG,
    DEFAULT_REROUTE_TRANSFORM_XY_CM,
    DEFAULT_ROBOT_RADIUS_CM,
    DEFAULT_ROLLING_ADVANCE_WITHIN_CM,
    DEFAULT_ROLLING_MIN_LEAD_CM,
    DEFAULT_ROLLING_RETARGET_MIN_CM,
)
from .map_io import ValetudoMap, parse_map
from .transform import MapTransform, transform_delta_exceeds
from .valetudo_api import (
    SPEAKER_ARRIVAL_MUTE_CM,
    ValetudoApi,
    ValetudoApiError,
    robot_status_from_state,
)

_LOGGER = logging.getLogger(__name__)

Point = tuple[float, float]
# Pose change that refreshes the stall timer. A detour no longer has to
# shrink the distance to the room centre.
MOTION_STALL_RESET_CM = 8.0


def extend_stall_deadline(
    deadline: float,
    now: float,
    timeout_s: float,
    *,
    dist_goal: float | None,
    last_dist: float | None,
    pose: Point | None,
    last_pose: Point | None,
    frozen: bool,
    motion_cm: float = MOTION_STALL_RESET_CM,
) -> tuple[float, float | None, Point | None]:
    """Refresh the stall deadline while the robot moves or the wait is frozen.

    Frozen covers our own stop and a pause button: those seconds must not
    count. Motion covers a detour whose distance to the goal stays flat or
    grows. Getting closer still refreshes the deadline too.
    """
    if frozen:
        baseline = last_pose if last_pose is not None else pose
        return now + timeout_s, last_dist, baseline
    new_deadline = deadline
    new_dist = last_dist
    new_pose = last_pose
    if pose is not None and last_pose is not None:
        moved = math.hypot(pose[0] - last_pose[0], pose[1] - last_pose[1])
        if moved >= motion_cm:
            new_deadline = max(new_deadline, now + timeout_s)
            new_pose = pose
    elif pose is not None:
        new_pose = pose
    if dist_goal is not None and (last_dist is None or dist_goal < last_dist - 1.0):
        new_dist = dist_goal
        new_deadline = max(new_deadline, now + timeout_s)
    return new_deadline, new_dist, new_pose


class NoPathError(ValetudoApiError):
    """The addon found no drivable path."""


GetMap = Callable[[], Awaitable[dict[str, Any]]]
OnProgress = Callable[[dict[str, Any]], Awaitable[None] | None]

# Minimum pause between consecutive GoTo API calls (F07-S14).
DEFAULT_GOTO_MIN_INTERVAL_S = 0.75
# Collapse consecutive near-duplicates after planning (below F16 min segment).
DEFAULT_WAYPOINT_DEDUPE_CM = 20.0
# Do not replan more often than this while still blocked (F14-S14).
DEFAULT_REROUTE_MIN_INTERVAL_S = 3.0
# Reroutes are normal (live map churn); abort by wall-clock budget instead (F14-S06).
DEFAULT_MAX_NAV_DURATION_S = 15 * 60
# 0 / None = unlimited reroutes (preferred). Positive values remain for tests.
DEFAULT_MAX_REROUTES = 0

_ERROR_STATUSES = frozenset(
    {
        "error",
        "fatal_error",
        "stuck",
        "manual_control",
    }
)


@dataclass
class NavigationProgress:
    status: str
    room: str | None = None
    waypoint_index: int = 0
    waypoint_total: int = 0
    target_cm: Point | None = None
    robot_cm: Point | None = None
    path_cm: list[Point] = field(default_factory=list)
    goal_cm: Point | None = None
    reroute_count: int = 0
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "room": self.room,
            "waypoint_index": self.waypoint_index,
            "waypoint_total": self.waypoint_total,
            "target_cm": list(self.target_cm) if self.target_cm else None,
            "robot_cm": list(self.robot_cm) if self.robot_cm else None,
            "path_cm": [list(p) for p in self.path_cm],
            "goal_cm": list(self.goal_cm) if self.goal_cm else None,
            "reroute_count": self.reroute_count,
            "message": self.message,
        }


@dataclass(frozen=True)
class PlannedRoute:
    """Result of the single fusion-aware routing entry (F31/F46)."""

    drive_live_cm: list[Point]
    path_golden_cm: list[Point]
    strategy: str
    goal_live_cm: Point
    goal_golden_cm: Point | None = None
    probe: dict[str, Any] | None = None


def dedupe_waypoints(
    waypoints: list[Point],
    *,
    min_distance_cm: float = DEFAULT_WAYPOINT_DEDUPE_CM,
) -> list[Point]:
    """Drop consecutive near-duplicates; keep first and last when non-empty."""
    if not waypoints:
        return []
    if min_distance_cm < 0:
        raise ValueError("min_distance_cm must not be < 0")
    out: list[Point] = [waypoints[0]]
    for pt in waypoints[1:]:
        prev = out[-1]
        if math.hypot(pt[0] - prev[0], pt[1] - prev[1]) >= min_distance_cm:
            out.append(pt)
    if len(waypoints) > 1 and out[-1] != waypoints[-1]:
        last = waypoints[-1]
        if math.hypot(last[0] - out[-1][0], last[1] - out[-1][1]) >= min_distance_cm:
            out.append(last)
        else:
            out[-1] = last
    return out


class NavigationController:
    """Drive along a planned path with a rolling GoTo carrot (F17).

    Instead of stopping at every densified waypoint, the controller keeps one
    far target on the live map (prefer ≥2 m ahead) and pushes it forward while
    driving so Valetudo's own planner/obstacle avoidance can work continuously.
    """

    def __init__(
        self,
        api: ValetudoApi,
        *,
        arrival_cm: float = 45.0,
        poll_seconds: float = DEFAULT_GOTO_POLL_SECONDS,
        waypoint_timeout: float = 180.0,
        goto_settle_seconds: float = DEFAULT_GOTO_SETTLE_SECONDS,
        goto_min_interval_s: float = DEFAULT_GOTO_MIN_INTERVAL_S,
        waypoint_dedupe_cm: float = DEFAULT_WAYPOINT_DEDUPE_CM,
        enable_reroute: bool = True,
        reroute_min_interval_s: float = DEFAULT_REROUTE_MIN_INTERVAL_S,
        max_reroutes: int = DEFAULT_MAX_REROUTES,
        max_duration_s: float = DEFAULT_MAX_NAV_DURATION_S,
        spacing_cm: float = DEFAULT_GOTO_SPACING_CM,
        robot_radius_cm: float = DEFAULT_ROBOT_RADIUS_CM,
        rolling_min_lead_cm: float = DEFAULT_ROLLING_MIN_LEAD_CM,
        rolling_advance_within_cm: float = DEFAULT_ROLLING_ADVANCE_WITHIN_CM,
        rolling_retarget_min_cm: float = DEFAULT_ROLLING_RETARGET_MIN_CM,
        reroute_fail_limit: int = 3,
        reroute_transform_xy_cm: float = DEFAULT_REROUTE_TRANSFORM_XY_CM,
        reroute_transform_theta_deg: float = DEFAULT_REROUTE_TRANSFORM_THETA_DEG,
        probe_approach_standoff_cm: float = DEFAULT_PROBE_APPROACH_STANDOFF_CM,
        probe_beyond_cm: float = DEFAULT_PROBE_BEYOND_CM,
        probe_push_max: int = DEFAULT_PROBE_PUSH_MAX,
        probe_push_timeout_s: float = DEFAULT_PROBE_PUSH_TIMEOUT_S,
        probe_onboard_settle_s: float = DEFAULT_PROBE_ONBOARD_SETTLE_S,
    ) -> None:
        if arrival_cm < 0:
            raise ValueError("arrival_cm must be >= 0")
        if robot_radius_cm < 0:
            raise ValueError("robot_radius_cm must be >= 0")
        if rolling_min_lead_cm < 0:
            raise ValueError("rolling_min_lead_cm must be >= 0")
        if rolling_advance_within_cm < 0:
            raise ValueError("rolling_advance_within_cm must be >= 0")
        if rolling_retarget_min_cm < 0:
            raise ValueError("rolling_retarget_min_cm must be >= 0")
        if max_duration_s < 0:
            raise ValueError("max_duration_s must be >= 0")
        if reroute_fail_limit < 1:
            raise ValueError("reroute_fail_limit must be >= 1")
        if reroute_transform_xy_cm < 0:
            raise ValueError("reroute_transform_xy_cm must be >= 0")
        if reroute_transform_theta_deg < 0:
            raise ValueError("reroute_transform_theta_deg must be >= 0")
        if probe_push_max < 1:
            raise ValueError("probe_push_max must be >= 1")
        if probe_push_timeout_s < 0:
            raise ValueError("probe_push_timeout_s must be >= 0")
        if probe_onboard_settle_s < 0:
            raise ValueError("probe_onboard_settle_s must be >= 0")
        self._api = api
        self.arrival_cm = arrival_cm
        self.poll_seconds = poll_seconds
        self.waypoint_timeout = waypoint_timeout
        self.goto_settle_seconds = goto_settle_seconds
        self.goto_min_interval_s = goto_min_interval_s
        self.waypoint_dedupe_cm = waypoint_dedupe_cm
        self.enable_reroute = enable_reroute
        self.reroute_min_interval_s = reroute_min_interval_s
        self.max_reroutes = max_reroutes
        self.max_duration_s = max_duration_s
        self.spacing_cm = spacing_cm
        self.robot_radius_cm = robot_radius_cm
        self.rolling_min_lead_cm = rolling_min_lead_cm
        self.rolling_advance_within_cm = rolling_advance_within_cm
        self.rolling_retarget_min_cm = rolling_retarget_min_cm
        self.reroute_fail_limit = reroute_fail_limit
        self.reroute_transform_xy_cm = reroute_transform_xy_cm
        self.reroute_transform_theta_deg = reroute_transform_theta_deg
        self.probe_approach_standoff_cm = probe_approach_standoff_cm
        self.probe_beyond_cm = probe_beyond_cm
        self.probe_push_max = probe_push_max
        self.probe_push_timeout_s = probe_push_timeout_s
        self.probe_onboard_settle_s = probe_onboard_settle_s
        # Live-cm polygons punched out of freespace (F25 stairs / no-go).
        self.forbidden_polygons_cm: list[list[list[float]]] = []
        self.forbidden_polygons_golden_cm: list[list[list[float]]] = []
        # Golden + transform for F31 live↔golden routing fusion / reroutes.
        self.planning_golden: ValetudoMap | None = None
        self.planning_transform: MapTransform | None = None
        # Transform baked into the active route; rematch updates planning_* (F39).
        self._route_transform: MapTransform | None = None
        self._task: asyncio.Task | None = None
        # User cancel: refuse every further GoTo until a new user command releases it.
        self._motion_hold: bool = False
        self._last_goto_at: float | None = None
        # Sync entry is the addon function (tests). Live HA sets the HTTP client.
        self._brain: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None
        self._compute_async: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]] | None = None
        self._reroute_fail_streak = 0
        # F46: sticky door cells for the current nav run only (not persisted).
        self._sticky_blocks_golden: list[tuple[int, int]] = []
        self._path_golden_cm: list[Point] = []
        self._route_strategy: str = ""
        self.progress = NavigationProgress(status="idle")
        # Optional gate from coordinator: True while user paused the action (F34).
        self.pause_gate: Callable[[], bool] | None = None
        # True while our own stop/home mark is open, so that pause does not eat
        # the stall timer.
        self.stall_frozen: Callable[[], bool] | None = None
        # (status, flag) -> ours | robot_dock | user_pause | user_home | ...
        self.status_observer: Callable[[str, str], str] | None = None
        self.on_activity_start: Callable[[], None] | None = None

    def hold_motion(self) -> None:
        """Block new GoTo commands until ``release_motion`` (user cancel)."""
        self._motion_hold = True

    def release_motion(self) -> None:
        """Allow GoTo again after an explicit new user command."""
        self._motion_hold = False

    @property
    def motion_held(self) -> bool:
        return self._motion_hold

    def clear_sticky_blocks(self) -> None:
        """Drop run-local sticky cells (new user GoTo/Dock/mission leg)."""
        self._sticky_blocks_golden = []

    def _add_sticky_cells(self, cells: Sequence[tuple[int, int] | list[int]]) -> None:
        seen = set(self._sticky_blocks_golden)
        for cell in cells:
            c = (int(cell[0]), int(cell[1]))
            if c not in seen:
                seen.add(c)
                self._sticky_blocks_golden.append(c)

    def set_map_fusion_context(
        self,
        golden: ValetudoMap | None,
        transform: MapTransform | None,
        *,
        forbidden_live_cm: list[list[list[float]]] | None = None,
        forbidden_golden_cm: list[list[list[float]]] | None = None,
    ) -> None:
        """Attach golden/transform so plan + reroute use F31 map fusion."""
        self.planning_golden = golden
        self.planning_transform = transform
        if forbidden_live_cm is not None:
            self.forbidden_polygons_cm = list(forbidden_live_cm)
        if forbidden_golden_cm is not None:
            self.forbidden_polygons_golden_cm = list(forbidden_golden_cm)

    def update_planning_transform(self, transform: MapTransform | None) -> None:
        """Push a fresh live↔golden match while navigation may still be running."""
        self.planning_transform = transform

    def _route_body(
        self,
        live: ValetudoMap,
        start_cm: Point,
        goal_cm: Point,
        *,
        goal_golden_cm: Point | None,
        spacing_cm: float | None,
    ) -> dict[str, Any]:
        spacing = self.spacing_cm if spacing_cm is None else spacing_cm
        body: dict[str, Any] = {
            "live": live.raw,
            "start_cm": [float(start_cm[0]), float(start_cm[1])],
            "goal_cm": [float(goal_cm[0]), float(goal_cm[1])],
            "spacing_cm": float(spacing),
            "robot_radius_cm": float(self.robot_radius_cm),
            "forbidden_live_cm": self.forbidden_polygons_cm,
            "forbidden_golden_cm": self.forbidden_polygons_golden_cm,
            "routing_mode": "golden_probe",
            "sticky_cells_golden": [
                [c[0], c[1]] for c in self._sticky_blocks_golden
            ],
        }
        if goal_golden_cm is not None:
            body["goal_golden_cm"] = [float(goal_golden_cm[0]), float(goal_golden_cm[1])]
        if self.planning_golden is not None and self.planning_transform is not None:
            body["golden"] = self.planning_golden.raw
            body["transform"] = self.planning_transform.to_dict()
        return body

    def _planned(self, data: dict[str, Any], goal: Point) -> PlannedRoute:
        if not data.get("ok", False):
            message = str(data.get("error") or "route failed")
            if data.get("code") == "no_path":
                raise NoPathError(message)
            raise ValueError(message)
        g_goal = data.get("goal_golden_cm")
        probe = data.get("probe")
        return PlannedRoute(
            drive_live_cm=[
                (float(p[0]), float(p[1])) for p in (data.get("drive_live_cm") or [])
            ],
            path_golden_cm=[
                (float(p[0]), float(p[1])) for p in (data.get("path_golden_cm") or [])
            ],
            strategy=str(data.get("strategy") or ""),
            goal_live_cm=(float(goal[0]), float(goal[1])),
            goal_golden_cm=(
                (float(g_goal[0]), float(g_goal[1])) if g_goal else None
            ),
            probe=dict(probe) if isinstance(probe, dict) else None,
        )

    async def _ask(self, op: str, body: dict[str, Any]) -> dict[str, Any]:
        if self._compute_async is not None:
            return await self._compute_async(op, body)
        if self._brain is not None:
            return self._brain(op, body)
        raise ValetudoApiError(
            "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
        )

    def plan_route(
        self,
        live: ValetudoMap,
        start_cm: Point,
        goal_cm: Point,
        *,
        goal_golden_cm: Point | None = None,
        spacing_cm: float | None = None,
    ) -> PlannedRoute:
        """Ask the addon for the drive polyline (F31/F46).

        Dock, room Anfahrt, click-GoTo, scan freepace and live replan all go
        through this entry. The search itself runs in the addon, not here.
        New user planning starts with empty sticky (caller should clear, or
        ``run_waypoints`` clears at the start of each nav run).
        """
        if self._brain is None:
            raise ValetudoApiError(
                "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
            )
        goal = (float(goal_cm[0]), float(goal_cm[1]))
        data = self._brain(
            "route",
            self._route_body(
                live,
                start_cm,
                goal,
                goal_golden_cm=goal_golden_cm,
                spacing_cm=spacing_cm,
            ),
        )
        planned = self._planned(data, goal)
        self._path_golden_cm = list(planned.path_golden_cm)
        self._route_strategy = planned.strategy
        return planned

    async def _plan_fused_or_live(
        self,
        live: ValetudoMap,
        start_cm: Point,
        goal_cm: Point,
        *,
        spacing_cm: float | None = None,
        goal_golden_cm: Point | None = None,
    ) -> list[Point]:
        """Drive polyline for replans. The search runs in the addon."""
        planned = await self._plan_route_async(
            live,
            start_cm,
            goal_cm,
            spacing_cm=spacing_cm,
            goal_golden_cm=goal_golden_cm,
        )
        return planned.drive_live_cm

    async def _plan_route_async(
        self,
        live: ValetudoMap,
        start_cm: Point,
        goal_cm: Point,
        *,
        spacing_cm: float | None = None,
        goal_golden_cm: Point | None = None,
    ) -> PlannedRoute:
        goal = (float(goal_cm[0]), float(goal_cm[1]))
        data = await self._ask(
            "route",
            self._route_body(
                live,
                start_cm,
                goal,
                goal_golden_cm=goal_golden_cm,
                spacing_cm=spacing_cm,
            ),
        )
        planned = self._planned(data, goal)
        self._path_golden_cm = list(planned.path_golden_cm)
        self._route_strategy = planned.strategy
        return planned

    async def _query_live_block(
        self,
        live: ValetudoMap,
        robot: Point,
        path_golden: Sequence[Point],
    ) -> dict[str, Any] | None:
        if (
            not path_golden
            or self.planning_transform is None
            or self._route_strategy != "golden_probe"
        ):
            return None
        data = await self._ask(
            "nav",
            {
                "kind": "live_block",
                "live": live.raw,
                "path_golden_cm": [list(p) for p in path_golden],
                "robot_cm": [float(robot[0]), float(robot[1])],
                "robot_radius_cm": self.robot_radius_cm,
                "transform": self.planning_transform.to_dict(),
                "sticky_cells_golden": [
                    [c[0], c[1]] for c in self._sticky_blocks_golden
                ],
                "approach_standoff_cm": self.probe_approach_standoff_cm,
                "beyond_distance_cm": self.probe_beyond_cm,
                "forbidden_live_cm": self.forbidden_polygons_cm,
            },
        )
        probe = data.get("probe")
        return dict(probe) if isinstance(probe, dict) else None

    @property
    def busy(self) -> bool:
        return self._task is not None and not self._task.done()

    async def cancel(self, *, hold: bool = False) -> None:
        # Stop first so Valetudo drops the last GoTo target immediately (F39),
        # then cancel the rolling loop so it cannot issue another GoTo.
        # ``hold`` is the user-cancel latch: retarget must not set it, or the
        # replacement route could not send its first GoTo.
        if hold:
            self._motion_hold = True
        try:
            await self._api.basic_control("stop")
        except ValetudoApiError:
            _LOGGER.debug("immediate stop on cancel failed", exc_info=True)
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self.progress = NavigationProgress(
            status="cancelled", message="Navigation cancelled"
        )
        self._route_transform = None
        self.clear_sticky_blocks()
        try:
            await self._api.basic_control("stop")
        except ValetudoApiError:
            _LOGGER.debug("stop after cancel failed", exc_info=True)

    async def _mute_arrival_announcement(
        self,
        robot: Point | None,
        target: Point | None,
        status_value: str,
    ) -> None:
        """Keep the speaker down while the robot closes on the GoTo point."""
        if robot is None or target is None:
            return
        if status_value not in {"going", "moving"}:
            return
        if self.pause_gate and self.pause_gate():
            return
        dist = math.hypot(robot[0] - target[0], robot[1] - target[1])
        if dist > SPEAKER_ARRIVAL_MUTE_CM:
            return
        mute = getattr(self._api, "mute_through_announcement", None)
        if callable(mute):
            await mute()

    async def _rate_limited_goto(self, x: float, y: float) -> None:
        if self._motion_hold:
            raise asyncio.CancelledError
        now = asyncio.get_running_loop().time()
        if self._last_goto_at is not None and self.goto_min_interval_s > 0:
            wait = self.goto_min_interval_s - (now - self._last_goto_at)
            if wait > 0:
                await asyncio.sleep(wait)
        if self._motion_hold:
            raise asyncio.CancelledError
        await self._api.goto(x, y)
        self._last_goto_at = asyncio.get_running_loop().time()

    def _trim_near_robot(
        self, waypoints: list[Point], robot: Point
    ) -> list[Point]:
        """Drop waypoints the robot has already essentially reached."""
        if not waypoints:
            return []
        out = list(waypoints)
        # Drop only points already essentially reached; far GoTo lead is
        # Far GoTo lead is enforced by the addon carrot (F17 hard min-lead).
        skip = max(self.arrival_cm * 0.5, 1.0)
        while len(out) > 1 and math.hypot(out[0][0] - robot[0], out[0][1] - robot[1]) <= skip:
            out.pop(0)
        return out

    async def _pick_carrot(
        self,
        route: list[Point],
        robot: Point,
        live: Any,
        *,
        goal_cm: Point | None = None,
    ) -> Point | None:
        data = await self._ask(
            "nav",
            {
                "kind": "carrot",
                "live": live.raw,
                "path_cm": [list(p) for p in route],
                "robot_cm": [float(robot[0]), float(robot[1])],
                "robot_radius_cm": self.robot_radius_cm,
                "min_lead_cm": self.rolling_min_lead_cm,
                "goal_cm": [float(goal_cm[0]), float(goal_cm[1])] if goal_cm else None,
                "arrival_cm": self.arrival_cm,
                "forbidden_live_cm": self.forbidden_polygons_cm,
            },
        )
        point = data.get("point")
        if not point:
            return None
        return (float(point[0]), float(point[1]))

    def _is_final_goal(self, point: Point, goal: Point) -> bool:
        return math.hypot(point[0] - goal[0], point[1] - goal[1]) <= max(
            self.arrival_cm, 1.0
        )

    async def run_waypoints(
        self,
        waypoints: list[Point],
        *,
        room: str | None = None,
        goal_cm: Point | None = None,
        goal_golden_cm: Point | None = None,
        path_golden_cm: Sequence[Point] | None = None,
        on_progress: OnProgress | None = None,
        enable_reroute: bool | None = None,
        accept_near_points: list[Point] | None = None,
        accept_near_cm: float | None = None,
        early_arrive_fn: Callable[[], Any] | None = None,
        clear_sticky: bool = True,
    ) -> None:
        """Follow a planned path with a rolling live-map carrot (F17/F46).

        The final ``goal_cm`` counts as arrival within ``arrival_cm``. Room
        Anfahrt may also pass the room centre as ``accept_near_points`` with
        ``accept_near_cm`` (typically 1.5 m) so approach ends once the robot
        is close enough to start ZoneCleaning.
        Intermediate carrots are pushed forward while driving. Live obstacles
        still trigger a full replan to the goal (F14). When the live↔golden
        match drifts beyond XY/angle thresholds, the fused route is rebuilt
        (F39); with ``goal_golden_cm`` the live goal is reprojected too.

        With strategy ``golden_probe``, a live door on the golden path triggers
        ProbeApproach then ProbePush (onboard GoTo behind the door) before a
        sticky replan. Sticky cells are run-local; a new user nav run clears them.

        ``early_arrive_fn`` (optional, sync or async) is polled each cycle; a
        truthy result marks arrival immediately (dock handoff, F38).
        """
        cleaned = dedupe_waypoints(waypoints, min_distance_cm=self.waypoint_dedupe_cm)
        if not cleaned:
            self.progress = NavigationProgress(
                status="failed",
                room=room,
                message="Empty waypoint list — refusing to mark arrived",
            )
            raise ValetudoApiError("Empty waypoint list")
        if self.busy:
            raise ValetudoApiError("Navigation already running")

        # New user GoTo/Dock/mission leg: sticky must not survive across runs.
        if clear_sticky:
            self.clear_sticky_blocks()

        do_reroute = self.enable_reroute if enable_reroute is None else enable_reroute
        goal: Point = goal_cm or cleaned[-1]
        goal_golden: Point | None = (
            (float(goal_golden_cm[0]), float(goal_golden_cm[1]))
            if goal_golden_cm is not None and len(goal_golden_cm) >= 2
            else None
        )
        if path_golden_cm is not None:
            self._path_golden_cm = [
                (float(p[0]), float(p[1])) for p in path_golden_cm
            ]
            if self._path_golden_cm and not self._route_strategy:
                self._route_strategy = "golden_probe"
        near_pts: list[Point] = [
            (float(p[0]), float(p[1]))
            for p in (accept_near_points or [])
            if p is not None and len(p) >= 2
        ]
        near_r = float(accept_near_cm) if accept_near_cm is not None else 0.0
        near_r_sq = near_r * near_r if near_r > 0 and near_pts else 0.0

        async def _body() -> None:
            nonlocal goal
            if self.on_activity_start:
                self.on_activity_start()

            async def _notify() -> None:
                if on_progress:
                    result = on_progress(self.progress.to_dict())
                    if asyncio.iscoroutine(result):
                        await result

            route = list(cleaned)
            path_golden = list(self._path_golden_cm)
            reroutes = 0
            last_reroute_at = 0.0
            current_target: Point | None = None
            # F46 probe state (Approach → Push → StickyReplan).
            probe_phase: str | None = None  # None | approach | push
            probe_approach: Point | None = None
            probe_beyond: Point | None = None
            probe_cells: list[tuple[int, int]] = []
            probe_push_count = 0
            probe_push_started_at: float | None = None
            last_push_at: float | None = None
            probe_saw_motion = False
            last_push_beyond: Point | None = None
            self._route_transform = self.planning_transform
            started_at = asyncio.get_running_loop().time()
            # Hard wall-clock budget for the whole run (F14-S06); independent of
            # the stall timeout that extends when the robot keeps closing in.
            absolute_deadline = (
                started_at + self.max_duration_s
                if self.max_duration_s > 0
                else None
            )

            try:
                raw0 = await self._api.get_map()
                live0 = parse_map(raw0)
                robot0 = live0.robot_cm
                if robot0 is not None:
                    route = self._trim_near_robot(route, robot0)
                    if not route:
                        route = [goal]
                    if goal not in route and route[-1] != goal:
                        route.append(goal)
            except Exception:  # noqa: BLE001 — map optional at start
                _LOGGER.debug("Initial route trim skipped", exc_info=True)

            self.progress = NavigationProgress(
                status="navigating",
                room=room,
                waypoint_total=len(route),
                path_cm=list(route),
                goal_cm=goal,
                reroute_count=0,
                message="Starting rolling-carrot navigation",
            )
            await _notify()

            deadline = asyncio.get_running_loop().time() + self.waypoint_timeout
            last_progress_dist = None
            last_motion_pose: Point | None = None

            while True:
                raw = await self._api.get_map()
                live_raw_map = parse_map(raw)
                live = live_raw_map
                robot = live_raw_map.robot_cm
                self.progress.robot_cm = robot
                state = await self._api.get_state()
                status_value, _status_flag = robot_status_from_state(state)
                await self._mute_arrival_announcement(
                    robot, current_target or goal, status_value
                )

                if status_value in _ERROR_STATUSES:
                    raise ValetudoApiError(
                        f"Robot reported {status_value} while navigating to "
                        f"goal ({goal[0]:.0f},{goal[1]:.0f})"
                    )

                if self.status_observer is not None:
                    verdict = self.status_observer(status_value, _status_flag)
                    if verdict == "user_home":
                        self.progress.status = "cancelled"
                        self.progress.message = "Home button during navigation"
                        self.hold_motion()
                        await _notify()
                        raise asyncio.CancelledError

                now = asyncio.get_running_loop().time()
                user_paused = bool(self.pause_gate and self.pause_gate())
                frozen = user_paused or bool(self.stall_frozen and self.stall_frozen())
                dist_now = None
                if robot is not None:
                    dist_now = math.hypot(robot[0] - goal[0], robot[1] - goal[1])
                deadline, last_progress_dist, last_motion_pose = extend_stall_deadline(
                    deadline,
                    now,
                    self.waypoint_timeout,
                    dist_goal=dist_now,
                    last_dist=last_progress_dist,
                    pose=robot,
                    last_pose=last_motion_pose,
                    frozen=frozen,
                )
                if absolute_deadline is not None and now > absolute_deadline:
                    elapsed = now - started_at
                    raise ValetudoApiError(
                        f"Navigation time budget exceeded "
                        f"({elapsed:.0f}s / {self.max_duration_s:.0f}s) — giving up"
                    )
                # Our stop or a pause button: do not send another GoTo and do
                # not let the stall timer expire.
                if frozen:
                    if user_paused:
                        self.progress.message = "Paused — waiting to resume"
                    await _notify()
                    await asyncio.sleep(self.poll_seconds)
                    continue
                if now > deadline:
                    raise ValetudoApiError(
                        f"Timeout waiting for goal at ({goal[0]:.0f},{goal[1]:.0f})"
                    )

                if robot is None:
                    await _notify()
                    await asyncio.sleep(self.poll_seconds)
                    continue

                if early_arrive_fn is not None:
                    hit = early_arrive_fn()
                    if asyncio.iscoroutine(hit):
                        hit = await hit
                    if hit:
                        self.progress.target_cm = goal
                        self.progress.message = "Early arrive (caller handoff)"
                        self.progress.status = "arrived"
                        self.progress.path_cm = []
                        await _notify()
                        return

                # --- F39 match-drift replan (XY / angle thresholds) ------------
                # Mid-run replans must NOT clear sticky (F46-S02).
                if (
                    do_reroute
                    and transform_delta_exceeds(
                        self._route_transform,
                        self.planning_transform,
                        xy_cm=self.reroute_transform_xy_cm,
                        theta_deg=self.reroute_transform_theta_deg,
                    )
                    and now - last_reroute_at >= self.reroute_min_interval_s
                ):
                    if self.max_reroutes > 0 and reroutes >= self.max_reroutes:
                        raise ValetudoApiError(
                            f"Too many re-routes ({reroutes}) — giving up"
                        )
                    if (
                        goal_golden is not None
                        and self.planning_transform is not None
                    ):
                        goal = self.planning_transform.apply_cm(
                            goal_golden[0], goal_golden[1]
                        )
                        self.progress.goal_cm = goal
                    try:
                        planned = await self._plan_route_async(
                            live_raw_map,
                            robot,
                            goal,
                            spacing_cm=self.spacing_cm,
                            goal_golden_cm=goal_golden,
                        )
                        new_path = planned.drive_live_cm
                        path_golden = list(planned.path_golden_cm)
                    except NoPathError as err:
                        self._reroute_fail_streak = (
                            getattr(self, "_reroute_fail_streak", 0) + 1
                        )
                        if self._reroute_fail_streak >= self.reroute_fail_limit:
                            raise ValetudoApiError(
                                f"Transform re-route failed: no path ({err})"
                            ) from err
                        _LOGGER.warning(
                            "Transform re-route miss %s/%s — keeping route (%s)",
                            self._reroute_fail_streak,
                            self.reroute_fail_limit,
                            err,
                        )
                        last_reroute_at = now
                    except ValueError as err:
                        _LOGGER.debug(
                            "Skipping transform re-route this poll: %s", err
                        )
                    else:
                        self._reroute_fail_streak = 0
                        new_path = dedupe_waypoints(
                            new_path, min_distance_cm=self.waypoint_dedupe_cm
                        )
                        new_path = self._trim_near_robot(new_path, robot)
                        if not new_path:
                            new_path = [goal]
                        if new_path[-1] != goal:
                            new_path.append(goal)
                        reroutes += 1
                        last_reroute_at = now
                        route = list(new_path)
                        current_target = None
                        probe_phase = None
                        self._route_transform = self.planning_transform
                        self.progress.reroute_count = reroutes
                        self.progress.path_cm = list(route)
                        self.progress.waypoint_total = max(
                            self.progress.waypoint_total, len(route)
                        )
                        self.progress.message = (
                            f"Re-routed after match drift (#{reroutes})"
                        )
                        await _notify()

                # --- F46 golden-probe: Approach → Push → StickyReplan ----------
                if (
                    self._route_strategy == "golden_probe"
                    and path_golden
                    and self.planning_transform is not None
                    and probe_phase is None
                ):
                    live_probe = await self._query_live_block(
                        live_raw_map, robot, path_golden
                    )
                    if live_probe is not None:
                        approach_raw = live_probe.get("approach_cm")
                        beyond_raw = live_probe.get("beyond_cm")
                        cells_raw = live_probe.get("block_cells_golden") or []
                        if approach_raw and beyond_raw:
                            probe_approach = (
                                float(approach_raw[0]),
                                float(approach_raw[1]),
                            )
                            probe_beyond = (
                                float(beyond_raw[0]),
                                float(beyond_raw[1]),
                            )
                            probe_cells = [
                                (int(c[0]), int(c[1]))
                                for c in cells_raw
                                if c is not None and len(c) >= 2
                            ]
                            probe_phase = "approach"
                            probe_push_count = 0
                            probe_push_started_at = None
                            last_push_at = None
                            probe_saw_motion = False
                            last_push_beyond = None
                            current_target = None
                            self.progress.status = "probe_approach"
                            self.progress.message = (
                                "Probe approach — staging before live door"
                            )
                            self.progress.target_cm = probe_approach
                            await _notify()

                if probe_phase == "approach" and probe_approach is not None:
                    dist_ap = math.hypot(
                        robot[0] - probe_approach[0],
                        robot[1] - probe_approach[1],
                    )
                    if dist_ap <= max(self.arrival_cm, 30.0) or (
                        status_value in {"idle", "docked", "paused"}
                        and dist_ap <= max(self.arrival_cm * 1.5, 40.0)
                    ):
                        probe_phase = "push"
                        probe_push_count = 0
                        probe_push_started_at = now
                        last_push_at = None
                        probe_saw_motion = False
                        last_push_beyond = None
                        current_target = None
                        self.progress.status = "probe_push"
                        self.progress.message = (
                            "Probe push — GoTo behind door for onboard test"
                        )
                        self.progress.target_cm = probe_beyond
                        await _notify()
                    else:
                        # Cap carrot at approach; do not drive into the wall.
                        carrot = probe_approach
                        dist_carrot = dist_ap
                        need_retarget = current_target is None or math.hypot(
                            (current_target[0] - probe_approach[0]),
                            (current_target[1] - probe_approach[1]),
                        ) >= self.rolling_retarget_min_cm
                        if need_retarget:
                            current_target = probe_approach
                            self.progress.status = "probe_approach"
                            self.progress.target_cm = current_target
                            self.progress.message = (
                                f"Probe approach ({current_target[0]:.0f},"
                                f"{current_target[1]:.0f})"
                            )
                            await _notify()
                            await self._rate_limited_goto(
                                current_target[0], current_target[1]
                            )
                        else:
                            self.progress.status = "probe_approach"
                            self.progress.target_cm = current_target
                            await _notify()
                        await asyncio.sleep(self.poll_seconds)
                        continue

                if probe_phase == "push" and probe_beyond is not None:
                    # Cleared? Robot past beyond or live block gone.
                    still = await self._query_live_block(
                        live_raw_map, robot, path_golden
                    )
                    past_door = math.hypot(
                        robot[0] - probe_beyond[0],
                        robot[1] - probe_beyond[1],
                    ) <= max(self.arrival_cm, 35.0)
                    cleared = still is None or past_door
                    if cleared:
                        probe_phase = None
                        probe_approach = None
                        probe_beyond = None
                        current_target = None
                        self.progress.status = "navigating"
                        self.progress.message = (
                            "Door probe cleared — resume golden path"
                        )
                        await _notify()
                        # Fall through to normal Drive carrot.
                    else:
                        if status_value in {
                            "going",
                            "moving",
                            "manual_control",
                            "cleaning",
                            "busy",
                        }:
                            probe_saw_motion = True
                        # Valetudo often ends idle/paused after "can't reach".
                        # Do NOT treat the first paused poll after issuing a
                        # GoTo as failure — the V1 may sit paused briefly
                        # before moving, and a retry after a prior fail often
                        # starts already paused. Require settle time, and if
                        # we never saw motion use the full settle window.
                        settle_s = float(self.probe_onboard_settle_s)
                        if probe_saw_motion:
                            settle_s = min(settle_s, 8.0)
                        since_push = (
                            (now - last_push_at)
                            if last_push_at is not None
                            else (
                                (now - probe_push_started_at)
                                if probe_push_started_at is not None
                                else 0.0
                            )
                        )
                        onboard_gave_up = (
                            probe_push_count >= 1
                            and not (self.pause_gate and self.pause_gate())
                            and status_value in {"idle", "docked", "paused"}
                            and not past_door
                            and since_push >= settle_s
                        )
                        if onboard_gave_up:
                            probe_push_count = max(
                                probe_push_count, self.probe_push_max
                            )
                            self.progress.message = (
                                "Onboard GoTo gave up — probe budget exhausted"
                            )
                            await _notify()
                        push_budget_hit = (
                            probe_push_count >= self.probe_push_max
                            or (
                                probe_push_started_at is not None
                                and self.probe_push_timeout_s > 0
                                and now - probe_push_started_at
                                >= self.probe_push_timeout_s
                            )
                        )
                        if push_budget_hit:
                            self._add_sticky_cells(probe_cells)
                            probe_phase = None
                            probe_approach = None
                            probe_beyond = None
                            current_target = None
                            self.progress.status = "sticky_replan"
                            self.progress.message = (
                                "Probe budget exhausted — sticky replan"
                            )
                            await _notify()
                            try:
                                planned = await self._plan_route_async(
                                    live_raw_map,
                                    robot,
                                    goal,
                                    spacing_cm=self.spacing_cm,
                                    goal_golden_cm=goal_golden,
                                )
                            except NoPathError as err:
                                raise ValetudoApiError(
                                    f"Durchgang blockiert nach Probe — "
                                    f"kein Alternativpfad ({err})"
                                ) from err
                            new_path = dedupe_waypoints(
                                planned.drive_live_cm,
                                min_distance_cm=self.waypoint_dedupe_cm,
                            )
                            new_path = self._trim_near_robot(new_path, robot)
                            if not new_path:
                                new_path = [goal]
                            if new_path[-1] != goal:
                                new_path.append(goal)
                            path_golden = list(planned.path_golden_cm)
                            reroutes += 1
                            last_reroute_at = now
                            route = list(new_path)
                            self._route_transform = self.planning_transform
                            self.progress.reroute_count = reroutes
                            self.progress.path_cm = list(route)
                            self.progress.status = "navigating"
                            self.progress.message = (
                                f"Sticky replan around blocked door "
                                f"(#{reroutes})"
                            )
                            await _notify()
                            continue
                        # Issue at most one GoTo per beyond target (no spam).
                        if (
                            last_push_beyond is None
                            or math.hypot(
                                last_push_beyond[0] - probe_beyond[0],
                                last_push_beyond[1] - probe_beyond[1],
                            )
                            >= 1.0
                        ):
                            if probe_push_count < self.probe_push_max:
                                probe_push_count += 1
                                last_push_beyond = probe_beyond
                                last_push_at = now
                                probe_saw_motion = False
                                if probe_push_started_at is None:
                                    probe_push_started_at = now
                                current_target = probe_beyond
                                self.progress.status = "probe_push"
                                self.progress.target_cm = probe_beyond
                                self.progress.message = (
                                    f"Probe push GoTo "
                                    f"({probe_beyond[0]:.0f},"
                                    f"{probe_beyond[1]:.0f}) "
                                    f"#{probe_push_count}/{self.probe_push_max}"
                                )
                                await _notify()
                                await self._rate_limited_goto(
                                    probe_beyond[0], probe_beyond[1]
                                )
                        else:
                            self.progress.status = "probe_push"
                            self.progress.target_cm = probe_beyond
                            self.progress.message = (
                                "Probe push — waiting for onboard door test"
                            )
                            await _notify()
                        await asyncio.sleep(self.poll_seconds)
                        continue

                # --- F14 live re-routing on blocked remaining route ------------
                # Skip classic fused replan while a golden-probe door is handled
                # by the probe FSM above (avoids Plan↔Fail loops on closed doors).
                route_blocked = False
                if (
                    do_reroute
                    and live.floor
                    and probe_phase is None
                    and self._route_strategy != "golden_probe"
                    and now - last_reroute_at >= self.reroute_min_interval_s
                ):
                    blocked = await self._ask(
                        "nav",
                        {
                            "kind": "blocked",
                            "live": live.raw,
                            "path_cm": [list(p) for p in route],
                            "robot_cm": [float(robot[0]), float(robot[1])],
                            "robot_radius_cm": self.robot_radius_cm,
                            "forbidden_live_cm": self.forbidden_polygons_cm,
                        },
                    )
                    route_blocked = bool(blocked.get("blocked"))
                if route_blocked:
                    # Optional test-only cap; production default is unlimited
                    # (live map updates make replanning the steady state).
                    if self.max_reroutes > 0 and reroutes >= self.max_reroutes:
                        raise ValetudoApiError(
                            f"Too many re-routes ({reroutes}) — giving up"
                        )
                    try:
                        new_path = await self._plan_fused_or_live(
                            live_raw_map,
                            robot,
                            goal,
                            spacing_cm=self.spacing_cm,
                            goal_golden_cm=goal_golden,
                        )
                    except NoPathError as err:
                        # Transient: live clear may not connect this poll while
                        # the previous fused route is still executable. Keep
                        # going; hard-fail only after repeated misses.
                        self._reroute_fail_streak = (
                            getattr(self, "_reroute_fail_streak", 0) + 1
                        )
                        if self._reroute_fail_streak >= self.reroute_fail_limit:
                            raise ValetudoApiError(
                                f"Re-route failed: no freespace path to goal ({err})"
                            ) from err
                        _LOGGER.warning(
                            "Re-route miss %s/%s — keeping current route (%s)",
                            self._reroute_fail_streak,
                            self.reroute_fail_limit,
                            err,
                        )
                        last_reroute_at = now
                    except ValueError as err:
                        _LOGGER.debug(
                            "Skipping re-route this poll (map incomplete): %s",
                            err,
                        )
                    else:
                        self._reroute_fail_streak = 0
                        new_path = dedupe_waypoints(
                            new_path, min_distance_cm=self.waypoint_dedupe_cm
                        )
                        new_path = self._trim_near_robot(new_path, robot)
                        if not new_path:
                            new_path = [goal]
                        if new_path[-1] != goal:
                            new_path.append(goal)
                        reroutes += 1
                        last_reroute_at = now
                        route = list(new_path)
                        current_target = None
                        self._route_transform = self.planning_transform
                        self.progress.reroute_count = reroutes
                        self.progress.path_cm = list(route)
                        self.progress.waypoint_total = max(
                            self.progress.waypoint_total, len(route)
                        )
                        self.progress.message = (
                            f"Re-routed around obstacle (#{reroutes})"
                        )
                        await _notify()
                        # Fall through to pick a new carrot on the fresh route.

                # Final goal reached? (pose first; idle slack only after a GoTo)
                dist_goal = math.hypot(robot[0] - goal[0], robot[1] - goal[1])
                if dist_goal <= self.arrival_cm:
                    self.progress.target_cm = goal
                    self.progress.message = (
                        f"Arrived at goal ({dist_goal:.0f} cm)"
                    )
                    self.progress.status = "arrived"
                    self.progress.path_cm = []
                    await _notify()
                    return

                # Room-centre early arrival (clean/mission approach, F08-G06).
                if near_r_sq > 0:
                    for cx, cy in near_pts:
                        d2 = (robot[0] - cx) ** 2 + (robot[1] - cy) ** 2
                        if d2 <= near_r_sq:
                            dist_c = math.sqrt(d2)
                            self.progress.target_cm = (cx, cy)
                            self.progress.message = (
                                f"Within {dist_c:.0f} cm of room centre "
                                f"(≤{near_r:.0f} cm) — ready for clean"
                            )
                            self.progress.status = "arrived"
                            self.progress.path_cm = []
                            await _notify()
                            return
                    if status_value in {"idle", "docked", "paused"}:
                        for cx, cy in near_pts:
                            d2 = (robot[0] - cx) ** 2 + (robot[1] - cy) ** 2
                            # Slightly looser when Valetudo already stopped.
                            if d2 <= near_r_sq * 1.21:  # ~1.1× radius
                                dist_c = math.sqrt(d2)
                                self.progress.target_cm = (cx, cy)
                                self.progress.message = (
                                    f"Status {status_value}, near room centre "
                                    f"({dist_c:.0f} cm)"
                                )
                                self.progress.status = "arrived"
                                self.progress.path_cm = []
                                await _notify()
                                return

                if (
                    current_target is not None
                    and status_value in {"idle", "docked", "paused"}
                    and dist_goal <= max(self.arrival_cm * 1.5, self.arrival_cm)
                ):
                    self.progress.target_cm = goal
                    self.progress.message = (
                        f"Status {status_value}, accepting goal arrival"
                    )
                    self.progress.status = "arrived"
                    self.progress.path_cm = []
                    await _notify()
                    return

                # Lookahead: when approaching the current carrot, pick the next
                # target as if the robot were already there so a new GoTo can be
                # issued before Valetudo idles on the intermediate waypoint.
                probe = robot
                if current_target is not None:
                    dist_to_current = math.hypot(
                        robot[0] - current_target[0],
                        robot[1] - current_target[1],
                    )
                    if dist_to_current <= self.rolling_advance_within_cm:
                        probe = current_target

                carrot = await self._pick_carrot(route, probe, live, goal_cm=goal)
                if carrot is None:
                    # Short live frontier under min-lead — never invent a near
                    # intermediate GoTo. But if live coverage grew along the
                    # existing route, advance the held frontier target (F17).
                    furthest_data = await self._ask(
                        "nav",
                        {
                            "kind": "furthest",
                            "live": live.raw,
                            "path_cm": [list(p) for p in route],
                            "robot_radius_cm": self.robot_radius_cm,
                            "forbidden_live_cm": self.forbidden_polygons_cm,
                        },
                    )
                    furthest_raw = furthest_data.get("point")
                    furthest = (
                        (float(furthest_raw[0]), float(furthest_raw[1]))
                        if furthest_raw
                        else None
                    )
                    progressed = False
                    if furthest is not None and current_target is not None:
                        far_cm = await self._ask(
                            "nav",
                            {
                                "kind": "progress",
                                "path_cm": [list(p) for p in route],
                                "robot_cm": [float(furthest[0]), float(furthest[1])],
                            },
                        )
                        held_cm = await self._ask(
                            "nav",
                            {
                                "kind": "progress",
                                "path_cm": [list(p) for p in route],
                                "robot_cm": [
                                    float(current_target[0]),
                                    float(current_target[1]),
                                ],
                            },
                        )
                        progressed = float(far_cm.get("progress_cm") or 0) >= float(
                            held_cm.get("progress_cm") or 0
                        ) + self.rolling_retarget_min_cm
                    if progressed:
                        carrot = furthest
                        self.progress.message = (
                            "Live frontier advanced — retarget along route"
                        )
                        await _notify()
                        # Fall through to retarget / rate-limited GoTo.
                    else:
                        # Sitting on / near the frontier, or route still only a
                        # live prefix: replan so map growth can extend the path.
                        at_frontier = current_target is None or (
                            math.hypot(
                                robot[0] - current_target[0],
                                robot[1] - current_target[1],
                            )
                            <= max(self.arrival_cm, 25.0)
                        )
                        route_short_of_goal = (
                            math.hypot(
                                route[-1][0] - goal[0], route[-1][1] - goal[1]
                            )
                            > max(self.arrival_cm, 25.0)
                        )
                        if (
                            do_reroute
                            and (at_frontier or route_short_of_goal)
                            and now - last_reroute_at >= self.reroute_min_interval_s
                            and (
                                self.max_reroutes <= 0
                                or reroutes < self.max_reroutes
                            )
                        ):
                            try:
                                new_path = await self._plan_fused_or_live(
                                    live_raw_map,
                                    robot,
                                    goal,
                                    spacing_cm=self.spacing_cm,
                                    goal_golden_cm=goal_golden,
                                )
                                new_path = dedupe_waypoints(
                                    new_path,
                                    min_distance_cm=self.waypoint_dedupe_cm,
                                )
                                new_path = self._trim_near_robot(new_path, robot)
                                if not new_path:
                                    new_path = [goal]
                                if new_path[-1] != goal:
                                    new_path.append(goal)
                                if new_path != route:
                                    reroutes += 1
                                    last_reroute_at = now
                                    route = list(new_path)
                                    current_target = None
                                    self._route_transform = self.planning_transform
                                    self.progress.reroute_count = reroutes
                                    self.progress.path_cm = list(route)
                                    self.progress.waypoint_total = max(
                                        self.progress.waypoint_total, len(route)
                                    )
                                    self.progress.message = (
                                        f"Re-routed after live growth "
                                        f"(#{reroutes})"
                                    )
                                    await _notify()
                                    continue
                            except (NoPathError, ValueError) as err:
                                _LOGGER.debug(
                                    "Live-growth replan deferred: %s", err
                                )

                        # Idle + short live frontier = deadlock: Valetudo is not
                        # exploring, so the map will not grow into min-lead. Drive
                        # the planned final goal directly (F17 exception).
                        # Cleaning/busy: still attempt GoTo so callers see a busy
                        # rejection (F06-S09) instead of stalling on min-lead.
                        if (
                            status_value
                            in {"idle", "docked", "paused", "cleaning", "busy"}
                            and dist_goal > self.arrival_cm
                        ):
                            carrot = goal
                            self.progress.message = (
                                "Idle under min-lead — GoTo final goal"
                                if status_value in {"idle", "docked", "paused"}
                                else "Busy under min-lead — attempt GoTo"
                            )
                            await _notify()
                            # Fall through to retarget / rate-limited GoTo.
                        else:
                            self.progress.path_cm = list(route)
                            if current_target is None:
                                self.progress.message = (
                                    f"Waiting for live lead ≥"
                                    f"{self.rolling_min_lead_cm:.0f}cm"
                                )
                            else:
                                self.progress.target_cm = current_target
                                self.progress.message = (
                                    f"Holding GoTo ({current_target[0]:.0f},"
                                    f"{current_target[1]:.0f}) — frontier under "
                                    f"min-lead"
                                )
                            await _notify()
                            await asyncio.sleep(self.poll_seconds)
                            continue

                dist_carrot = math.hypot(
                    robot[0] - carrot[0], robot[1] - carrot[1]
                )
                carrot_is_goal = self._is_final_goal(carrot, goal)
                if (
                    dist_carrot < self.rolling_min_lead_cm
                    and not carrot_is_goal
                ):
                    # Defence in depth: never send sub-min-lead intermediates.
                    self.progress.path_cm = list(route)
                    if current_target is None:
                        self.progress.message = (
                            f"Skipping near carrot lead={dist_carrot:.0f}cm"
                        )
                    else:
                        self.progress.target_cm = current_target
                    await _notify()
                    await asyncio.sleep(self.poll_seconds)
                    continue

                need_retarget = current_target is None
                if current_target is not None:
                    moved = math.hypot(
                        carrot[0] - current_target[0],
                        carrot[1] - current_target[1],
                    )
                    near_carrot = (
                        math.hypot(
                            robot[0] - current_target[0],
                            robot[1] - current_target[1],
                        )
                        <= self.rolling_advance_within_cm
                    )
                    idle_mid = (
                        status_value in {"idle", "docked", "paused"}
                        and dist_goal > self.arrival_cm
                    )
                    if moved >= self.rolling_retarget_min_cm:
                        # Live map grew, route changed, or lookahead found the
                        # next carrot — push forward while still driving.
                        need_retarget = True
                    elif idle_mid:
                        # Valetudo stopped early (false "reached") — re-issue
                        # GoTo toward the current carrot / goal without pause.
                        need_retarget = True
                    elif near_carrot and moved >= self.rolling_retarget_min_cm:
                        need_retarget = True

                if need_retarget:
                    current_target = carrot
                    self.progress.target_cm = current_target
                    self.progress.path_cm = list(route)
                    self.progress.waypoint_index = max(1, self.progress.waypoint_index)
                    self.progress.message = (
                        f"Rolling GoTo ({current_target[0]:.0f},"
                        f"{current_target[1]:.0f}) lead={dist_carrot:.0f}cm"
                    )
                    await _notify()
                    await self._rate_limited_goto(
                        current_target[0], current_target[1]
                    )
                    if self.goto_settle_seconds > 0:
                        await asyncio.sleep(self.goto_settle_seconds)
                else:
                    self.progress.target_cm = current_target
                    self.progress.path_cm = list(route)
                    await _notify()

                await asyncio.sleep(self.poll_seconds)

        body = asyncio.create_task(_body())
        self._task = body
        try:
            await body
        except asyncio.CancelledError:
            # The waiter (click-GoTo task or mission) was cancelled. The body
            # is a separate task and would otherwise keep issuing GoTos.
            raise
        except Exception:
            if self.progress.status not in {"cancelled", "arrived"}:
                self.progress.status = "failed"
            try:
                await self._api.basic_control("stop")
            except ValetudoApiError:
                _LOGGER.debug("stop after nav failure failed", exc_info=True)
            raise
        finally:
            if not body.done():
                body.cancel()
                try:
                    await body
                except asyncio.CancelledError:
                    pass
                except Exception:
                    _LOGGER.debug("nav body ended during cancel", exc_info=True)
            if self._task is body:
                self._task = None
            # Sticky is run-local only — never persist across runs (F46-S07).
            self.clear_sticky_blocks()

    def plan_path(
        self,
        live_raw: dict[str, Any],
        start_cm: Point,
        goal_cm: Point,
        *,
        spacing_cm: float | None = None,
        goal_golden_cm: Point | None = None,
    ) -> list[Point]:
        """Convenience wrapper: parse raw map, return drive polyline only."""
        return self.plan_route(
            parse_map(live_raw),
            start_cm,
            goal_cm,
            goal_golden_cm=goal_golden_cm,
            spacing_cm=spacing_cm,
        ).drive_live_cm
