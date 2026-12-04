"""F44 — when to rematch (X/Y/Z) and warm-start seed bookkeeping.

Pure helpers for the Addon brain. No Home Assistant / Valetudo HTTP here.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

# Defaults from the cutover plan.
DEFAULT_TRIGGER_PATH_CM = 150.0
DEFAULT_TRIGGER_WALL_CM = 200.0
DEFAULT_TRIGGER_FLOOR_CM2 = 10000.0
DEFAULT_ELITE_KEEP = 50
DEFAULT_WARM_N_PARTICLES = 200
DEFAULT_WARM_N_MIN = 40
DEFAULT_WARM_MAX_ROUNDS = 8
DEFAULT_EARLY_STOP_CONFIDENCE = 0.75
DEFAULT_MIN_CONFIDENCE_WARM = 0.60
# While confidence stays weak, retry at most this often (X/Y/Z still immediate).
DEFAULT_WEAK_RETRY_S = 60.0


@dataclass(frozen=True)
class MapFingerprint:
    """Compact live-map stats for rematch gating."""

    vendor_map_id: str | None
    path_length_cm: float
    wall_length_cm: float
    floor_area_cm2: float
    robot_cm: tuple[float, float] | None = None

    def delta_path_cm(self, previous: MapFingerprint | None) -> float:
        if previous is None:
            return float("inf")
        return max(0.0, float(self.path_length_cm) - float(previous.path_length_cm))

    def delta_wall_cm(self, previous: MapFingerprint | None) -> float:
        if previous is None:
            return float("inf")
        return max(0.0, float(self.wall_length_cm) - float(previous.wall_length_cm))

    def delta_floor_cm2(self, previous: MapFingerprint | None) -> float:
        if previous is None:
            return float("inf")
        return max(0.0, float(self.floor_area_cm2) - float(previous.floor_area_cm2))

    def map_reset(self, previous: MapFingerprint | None) -> bool:
        if previous is None:
            return False
        a = previous.vendor_map_id
        b = self.vendor_map_id
        return a is not None and b is not None and str(a) != str(b)


@dataclass(frozen=True)
class ThrottleThresholds:
    path_cm: float = DEFAULT_TRIGGER_PATH_CM
    wall_cm: float = DEFAULT_TRIGGER_WALL_CM
    floor_cm2: float = DEFAULT_TRIGGER_FLOOR_CM2


@dataclass(frozen=True)
class RematchDecision:
    should_rematch: bool
    reason: str
    warm_start: bool
    force_cold: bool
    delta_path_cm: float
    delta_wall_cm: float
    delta_floor_cm2: float


def path_length_cm(points: Sequence[Sequence[float]] | None) -> float:
    """Polyline length for Valetudo path entity points ``[x0,y0,x1,y1,…]`` or pairs."""
    if not points:
        return 0.0
    flat: list[float] = []
    if points and not isinstance(points[0], (list, tuple)):
        flat = [float(x) for x in points]  # type: ignore[arg-type]
    else:
        for p in points:
            if p is None or len(p) < 2:
                continue
            flat.extend([float(p[0]), float(p[1])])
    if len(flat) < 4:
        return 0.0
    total = 0.0
    for i in range(0, len(flat) - 2, 2):
        total += math.hypot(flat[i + 2] - flat[i], flat[i + 3] - flat[i + 1])
    return float(total)


def fingerprint_from_map_stats(
    *,
    vendor_map_id: str | None,
    wall_pixel_count: int,
    floor_pixel_count: int,
    pixel_size: float,
    path_points: Sequence[Sequence[float]] | None = None,
    robot_cm: tuple[float, float] | None = None,
    path_length_override: float | None = None,
) -> MapFingerprint:
    ps = max(1e-6, float(pixel_size))
    wall_len = float(wall_pixel_count) * ps
    floor_area = float(floor_pixel_count) * ps * ps
    plen = (
        float(path_length_override)
        if path_length_override is not None
        else path_length_cm(path_points)
    )
    return MapFingerprint(
        vendor_map_id=None if vendor_map_id is None else str(vendor_map_id),
        path_length_cm=plen,
        wall_length_cm=wall_len,
        floor_area_cm2=floor_area,
        robot_cm=robot_cm,
    )


def should_rematch(
    current: MapFingerprint,
    previous: MapFingerprint | None,
    *,
    thresholds: ThrottleThresholds | None = None,
    last_confidence: float | None = None,
    has_elites: bool = False,
    force: bool = False,
    live_matching_armed: bool = True,
    weak_retry_s: float = DEFAULT_WEAK_RETRY_S,
    seconds_since_last_rematch: float | None = None,
) -> RematchDecision:
    """Decide whether the Addon should start a (warm or cold) GPU match."""
    thr = thresholds or ThrottleThresholds()
    if force:
        return RematchDecision(
            True,
            "forced",
            warm_start=False,
            force_cold=True,
            delta_path_cm=current.delta_path_cm(previous),
            delta_wall_cm=current.delta_wall_cm(previous),
            delta_floor_cm2=current.delta_floor_cm2(previous),
        )
    if not live_matching_armed:
        return RematchDecision(
            False,
            "live_matching_off",
            warm_start=False,
            force_cold=False,
            delta_path_cm=0.0,
            delta_wall_cm=0.0,
            delta_floor_cm2=0.0,
        )
    if previous is None:
        return RematchDecision(
            True,
            "no_prior_fingerprint",
            warm_start=False,
            force_cold=True,
            delta_path_cm=float("inf"),
            delta_wall_cm=float("inf"),
            delta_floor_cm2=float("inf"),
        )
    if current.map_reset(previous):
        return RematchDecision(
            True,
            "map_reset",
            warm_start=False,
            force_cold=True,
            delta_path_cm=current.delta_path_cm(previous),
            delta_wall_cm=current.delta_wall_cm(previous),
            delta_floor_cm2=current.delta_floor_cm2(previous),
        )

    d_path = current.delta_path_cm(previous)
    d_wall = current.delta_wall_cm(previous)
    d_floor = current.delta_floor_cm2(previous)
    hit_x = d_path >= float(thr.path_cm)
    hit_y = d_wall >= float(thr.wall_cm)
    hit_z = d_floor >= float(thr.floor_cm2)
    conf = float(last_confidence) if last_confidence is not None else 0.0
    # Weak/failed prior: retry on a cooldown until confidence recovers.
    weak_prior = last_confidence is not None and conf < DEFAULT_MIN_CONFIDENCE_WARM
    weak_due = False
    if weak_prior and not (hit_x or hit_y or hit_z):
        if seconds_since_last_rematch is None:
            weak_due = True
        else:
            weak_due = float(seconds_since_last_rematch) >= float(weak_retry_s)
    if not (hit_x or hit_y or hit_z or weak_due):
        return RematchDecision(
            False,
            "below_thresholds" if not weak_prior else "weak_prior_cooldown",
            warm_start=False,
            force_cold=False,
            delta_path_cm=d_path,
            delta_wall_cm=d_wall,
            delta_floor_cm2=d_floor,
        )

    reasons = []
    if hit_x:
        reasons.append("path")
    if hit_y:
        reasons.append("walls")
    if hit_z:
        reasons.append("floor")
    if weak_due and not reasons:
        reasons.append("weak_prior")
    warm = bool(has_elites) and conf >= DEFAULT_MIN_CONFIDENCE_WARM and not weak_prior
    return RematchDecision(
        True,
        "+".join(reasons),
        warm_start=warm,
        force_cold=not warm,
        delta_path_cm=d_path,
        delta_wall_cm=d_wall,
        delta_floor_cm2=d_floor,
    )


def elites_from_match_result(
    result: Mapping[str, Any],
    *,
    keep: int = DEFAULT_ELITE_KEEP,
) -> list[dict[str, float]]:
    """Normalize GPU ``elites`` (or fall back to best pose) for the next warm start."""
    raw = result.get("elites")
    out: list[dict[str, float]] = []
    if isinstance(raw, Sequence):
        for item in raw:
            if not isinstance(item, Mapping):
                continue
            try:
                out.append(
                    {
                        "dx_cm": float(item["dx_cm"]),
                        "dy_cm": float(item["dy_cm"]),
                        "theta_rad": float(item["theta_rad"]),
                        "score": float(item.get("score", item.get("confidence", 0.0))),
                    }
                )
            except (KeyError, TypeError, ValueError):
                continue
            if len(out) >= keep:
                break
    if out:
        return out[:keep]
    try:
        return [
            {
                "dx_cm": float(result["dx_cm"]),
                "dy_cm": float(result["dy_cm"]),
                "theta_rad": float(result["theta_rad"]),
                "score": float(result.get("confidence", 0.0)),
            }
        ]
    except (KeyError, TypeError, ValueError):
        return []


@dataclass
class MatchOrchestrator:
    """Addon-side rematch gate + elite cache (F44)."""

    thresholds: ThrottleThresholds = field(default_factory=ThrottleThresholds)
    last_fingerprint: MapFingerprint | None = None
    last_confidence: float | None = None
    elites: list[dict[str, float]] = field(default_factory=list)
    live_matching_armed: bool = True
    weak_retry_s: float = DEFAULT_WEAK_RETRY_S
    _last_rematch_mono: float | None = None

    def decide(self, current: MapFingerprint, *, force: bool = False) -> RematchDecision:
        since = None
        if self._last_rematch_mono is not None:
            since = max(0.0, time.monotonic() - float(self._last_rematch_mono))
        return should_rematch(
            current,
            self.last_fingerprint,
            thresholds=self.thresholds,
            last_confidence=self.last_confidence,
            has_elites=bool(self.elites),
            force=force,
            live_matching_armed=self.live_matching_armed,
            weak_retry_s=self.weak_retry_s,
            seconds_since_last_rematch=since,
        )

    def warm_payload_extras(self, decision: RematchDecision) -> dict[str, Any]:
        """Extra GPU request fields for a warm (or cold) run."""
        if not decision.should_rematch:
            return {}
        if decision.warm_start and self.elites:
            return {
                "init_poses": list(self.elites),
                "init_scores_valid": decision.delta_wall_cm < self.thresholds.wall_cm
                and decision.delta_floor_cm2 < self.thresholds.floor_cm2,
                "n_particles": DEFAULT_WARM_N_PARTICLES,
                "n_min": DEFAULT_WARM_N_MIN,
                "max_rounds": DEFAULT_WARM_MAX_ROUNDS,
                "early_stop_confidence": DEFAULT_EARLY_STOP_CONFIDENCE,
                "warm_start": True,
            }
        return {"warm_start": False}

    def commit_success(
        self,
        fingerprint: MapFingerprint,
        result: Mapping[str, Any],
    ) -> None:
        try:
            conf = float(result.get("confidence"))
        except (TypeError, ValueError):
            conf = None
        self.last_fingerprint = fingerprint
        self.last_confidence = conf
        self._last_rematch_mono = time.monotonic()
        if conf is None or conf < 0.05:
            # Keep fingerprint for deltas, but drop elites so the next attempt
            # is a cold start (weak_prior gate keeps retrying on cooldown).
            self.elites = []
            return
        self.elites = elites_from_match_result(result)
