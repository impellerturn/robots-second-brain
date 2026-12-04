"""GoTo route paint state helpers (no Home Assistant imports).

Keeps Live / Golden / Overlay frames filled while navigation is active (F13).
"""

from __future__ import annotations

from typing import Any, Protocol


class _Transform(Protocol):
    def apply_cm(self, x: float, y: float) -> tuple[float, float]: ...

    def invert_cm(self, x: float, y: float) -> tuple[float, float]: ...


class NavPathPaintState(Protocol):
    last_nav_path_cm: list[list[float]]
    last_nav_path_golden_cm: list[list[float]]
    last_nav_goal_cm: list[float] | None
    last_nav_goal_golden_cm: list[float] | None
    transform: _Transform | None


def sync_nav_path_from_progress(state: NavPathPaintState, data: dict[str, Any]) -> None:
    """Update paint arrays from navigation progress.

    Empty ``path_cm`` must not wipe the painted route while still navigating.
    Clear only on cancel; keep the last route on arrived/failed (F13-S08).
    """
    path = data.get("path_cm")
    if not isinstance(path, list):
        return
    status = str(data.get("status") or "")
    if not path:
        if status == "cancelled":
            state.last_nav_path_cm = []
            state.last_nav_path_golden_cm = []
            state.last_nav_goal_cm = None
            state.last_nav_goal_golden_cm = None
        return
    state.last_nav_path_cm = [list(p) for p in path if isinstance(p, (list, tuple))]
    transform = state.transform
    if transform is not None:
        state.last_nav_path_golden_cm = [
            list(transform.invert_cm(float(p[0]), float(p[1])))
            for p in state.last_nav_path_cm
            if len(p) >= 2
        ]
    goal = data.get("goal_cm")
    if isinstance(goal, (list, tuple)) and len(goal) >= 2:
        state.last_nav_goal_cm = [float(goal[0]), float(goal[1])]
        if transform is not None:
            state.last_nav_goal_golden_cm = list(
                transform.invert_cm(float(goal[0]), float(goal[1]))
            )


def ensure_nav_path_frames(state: NavPathPaintState) -> None:
    """Fill the missing frame so Live/Golden/Overlay can all paint the route."""
    transform = state.transform
    if transform is None:
        return
    if state.last_nav_path_cm and not state.last_nav_path_golden_cm:
        state.last_nav_path_golden_cm = [
            list(transform.invert_cm(float(p[0]), float(p[1])))
            for p in state.last_nav_path_cm
            if len(p) >= 2
        ]
    if state.last_nav_path_golden_cm and not state.last_nav_path_cm:
        state.last_nav_path_cm = [
            list(transform.apply_cm(float(p[0]), float(p[1])))
            for p in state.last_nav_path_golden_cm
            if len(p) >= 2
        ]
    if state.last_nav_goal_cm and not state.last_nav_goal_golden_cm:
        g = state.last_nav_goal_cm
        state.last_nav_goal_golden_cm = list(
            transform.invert_cm(float(g[0]), float(g[1]))
        )
    if state.last_nav_goal_golden_cm and not state.last_nav_goal_cm:
        g = state.last_nav_goal_golden_cm
        state.last_nav_goal_cm = list(transform.apply_cm(float(g[0]), float(g[1])))


def clear_nav_paths(state: NavPathPaintState) -> None:
    state.last_nav_path_cm = []
    state.last_nav_path_golden_cm = []
    state.last_nav_goal_cm = None
    state.last_nav_goal_golden_cm = None
