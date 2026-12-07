"""Detect a carried robot whose live↔golden transform still looks confident (F47).

When Valetudo keeps the old session map after a manual relocate, RSB can reuse a
high confidence transform while GoTo targets land outside the real floorplan.
These checks run before driving; recovery is the existing F11 scan — not a
second wipe/wait loop.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from rsb_core.brain.transform import MapTransform

# Docked / charging but reported pose is this far from the live charger.
DEFAULT_SESSION_DOCKED_AWAY_CM = 80.0
# Live charger projected through the stored transform disagrees with golden dock.
DEFAULT_SESSION_DOCK_DISAGREE_CM = 150.0

REASON_OK = "ok"
REASON_DOCKED_AWAY = "docked_pose_away_from_charger"
REASON_DOCK_DISAGREE = "dock_transform_disagree"
REASON_WEAK_REMATCH = "weak_after_forced_rematch"

_DOCKED_STATUSES = frozenset({"docked", "charging"})


@dataclass(frozen=True)
class SessionIntegrityResult:
    ok: bool
    reason: str
    distance_cm: float | None = None

    def to_dict(self) -> dict[str, float | str | bool | None]:
        return {
            "ok": self.ok,
            "reason": self.reason,
            "distance_cm": self.distance_cm,
        }


def is_docked_status(status_value: str | None, status_flag: str | None = None) -> bool:
    """True when Valetudo reports docked or charging (flag or value)."""
    value = str(status_value or "").strip().lower()
    flag = str(status_flag or "").strip().lower()
    if value in _DOCKED_STATUSES:
        return True
    if flag in _DOCKED_STATUSES:
        return True
    if "charg" in value or "charg" in flag:
        return True
    return False


def _nearest_distance_cm(
    point: tuple[float, float],
    candidates: Sequence[tuple[float, float]],
) -> float | None:
    if not candidates:
        return None
    return min(
        math.hypot(point[0] - c[0], point[1] - c[1]) for c in candidates
    )


def check_session_integrity(
    *,
    robot_cm: tuple[float, float] | None,
    live_chargers_cm: Sequence[tuple[float, float]] | None,
    golden_chargers_cm: Sequence[tuple[float, float]] | None,
    transform: MapTransform | None,
    status_value: str | None = None,
    status_flag: str | None = None,
    docked_away_cm: float = DEFAULT_SESSION_DOCKED_AWAY_CM,
    dock_disagree_cm: float = DEFAULT_SESSION_DOCK_DISAGREE_CM,
) -> SessionIntegrityResult:
    """Return ok/fail for dock pose and dock-transform agreement (F47).

    Missing chargers skip the related rule (no false positive). Missing
    transform skips the disagree rule. Weak rematch confidence is decided by
    the caller after ``async_match``.
    """
    if float(docked_away_cm) < 0:
        raise ValueError("docked_away_cm must be >= 0")
    if float(dock_disagree_cm) < 0:
        raise ValueError("dock_disagree_cm must be >= 0")

    live_chargers = [
        (float(p[0]), float(p[1]))
        for p in (live_chargers_cm or [])
        if p is not None and len(p) >= 2
    ]
    golden_chargers = [
        (float(p[0]), float(p[1]))
        for p in (golden_chargers_cm or [])
        if p is not None and len(p) >= 2
    ]

    if (
        is_docked_status(status_value, status_flag)
        and robot_cm is not None
        and live_chargers
    ):
        dist = _nearest_distance_cm(
            (float(robot_cm[0]), float(robot_cm[1])), live_chargers
        )
        if dist is not None and dist >= float(docked_away_cm):
            return SessionIntegrityResult(
                ok=False, reason=REASON_DOCKED_AWAY, distance_cm=float(dist)
            )

    if transform is not None and live_chargers and golden_chargers:
        # Best live↔golden agreement after transform (multi-charger maps must not
        # fail just because a secondary live charger sits far from golden).
        best: float | None = None
        for live_c in live_chargers:
            mapped = transform.apply_cm(live_c[0], live_c[1])
            d = _nearest_distance_cm(mapped, golden_chargers)
            if d is None:
                continue
            if best is None or d < best:
                best = d
        if best is not None and best >= float(dock_disagree_cm):
            return SessionIntegrityResult(
                ok=False, reason=REASON_DOCK_DISAGREE, distance_cm=float(best)
            )

    return SessionIntegrityResult(ok=True, reason=REASON_OK)
