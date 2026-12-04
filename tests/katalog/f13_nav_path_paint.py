"""F13 path paint helpers — empty progress must not wipe an active GoTo route."""

from __future__ import annotations

from dataclasses import dataclass, field

from robots_second_brain.nav_path_paint import (
    clear_nav_paths,
    ensure_nav_path_frames,
    sync_nav_path_from_progress,
)
from robots_second_brain.transform import MapTransform


@dataclass
class _Paint:
    last_nav_path_cm: list[list[float]] = field(
        default_factory=lambda: [[100.0, 100.0], [200.0, 100.0]]
    )
    last_nav_path_golden_cm: list[list[float]] = field(
        default_factory=lambda: [[10.0, 10.0], [20.0, 10.0]]
    )
    last_nav_goal_cm: list[float] | None = field(
        default_factory=lambda: [200.0, 100.0]
    )
    last_nav_goal_golden_cm: list[float] | None = field(
        default_factory=lambda: [20.0, 10.0]
    )
    transform: MapTransform | None = field(
        default_factory=lambda: MapTransform(
            dx_cm=0.0, dy_cm=0.0, theta_rad=0.0, confidence=0.9
        )
    )


def test_f13_g08_empty_path_while_navigating_keeps_route() -> None:
    """F13-G08 — empty path_cm during navigating must not wipe paint arrays."""
    state = _Paint()
    before = list(state.last_nav_path_cm)
    before_g = list(state.last_nav_path_golden_cm)
    sync_nav_path_from_progress(
        state,
        {"status": "navigating", "path_cm": [], "goal_cm": [200.0, 100.0]},
    )
    assert state.last_nav_path_cm == before
    assert state.last_nav_path_golden_cm == before_g


def test_f13_g09_ensure_fills_missing_golden_frame() -> None:
    """F13-G09 — missing golden frame is filled from live + transform."""
    state = _Paint()
    state.last_nav_path_golden_cm = []
    ensure_nav_path_frames(state)
    assert len(state.last_nav_path_golden_cm) == len(state.last_nav_path_cm)
    assert state.last_nav_path_golden_cm[0] == [100.0, 100.0]


def test_f13_g10_reroute_updates_both_frames() -> None:
    """F13-G10 — progress with a new route updates live + golden paint."""
    state = _Paint()
    sync_nav_path_from_progress(
        state,
        {
            "status": "navigating",
            "path_cm": [[50.0, 50.0], [80.0, 50.0]],
            "goal_cm": [80.0, 50.0],
        },
    )
    assert state.last_nav_path_cm == [[50.0, 50.0], [80.0, 50.0]]
    assert len(state.last_nav_path_golden_cm) == 2


def test_f13_s08_failed_keeps_path_for_diagnosis() -> None:
    """F13-S08 — failed + empty path_cm keeps last route."""
    state = _Paint()
    before = list(state.last_nav_path_cm)
    sync_nav_path_from_progress(state, {"status": "failed", "path_cm": []})
    assert state.last_nav_path_cm == before


def test_f13_cancel_clears_paths() -> None:
    """Cancel status clears painted route."""
    state = _Paint()
    sync_nav_path_from_progress(state, {"status": "cancelled", "path_cm": []})
    assert state.last_nav_path_cm == []
    assert state.last_nav_path_golden_cm == []
    assert state.last_nav_goal_cm is None
    clear_nav_paths(state)
    assert state.last_nav_path_cm == []
