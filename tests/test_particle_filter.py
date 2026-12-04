"""Dense unit tests for gpu_match_service/particle.py (F27/F28 helpers)."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

_ROOT = Path(__file__).resolve().parents[1]
_ENGINE_DIR = _ROOT / "gpu_match_service"
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))

from particle import (  # noqa: E402
    WALL_ALIGN_INIT_DEG,
    _anchor_delta,
    _angle_diff_deg,
    _elite_stats,
    _init_particles,
    _merge_close,
    _n_target,
    _resample_near,
    _sample_theta_deg,
    match_walls_particle,
)

from tests.katalog.f26_gpu_match import _box_map  # noqa: E402
from robots_second_brain.gpu_match_client import walls_payload
from robots_second_brain.map_io import parse_map


def _body(**kwargs):
    raw = _box_map()
    body = walls_payload(parse_map(raw), parse_map(raw), mode="particle")
    body.update(
        {
            "force_cpu": True,
            "n_particles": 60,
            "n_min": 15,
            "max_rounds": 8,
            "search_window_cm": 80.0,
            "seed": 11,
            "refine": False,
            "live_visibility_gate": False,
        }
    )
    body.update(kwargs)
    return body


@pytest.mark.parametrize(
    "a,b,expected",
    [
        (0.0, 0.0, 0.0),
        (90.0, -90.0, 180.0),
        (179.0, -179.0, 2.0),
        (0.0, 360.0, 0.0),
        (270.0, -90.0, 0.0),
    ],
)
def test_angle_diff_wrap(a, b, expected):
    assert _angle_diff_deg(a, b) == pytest.approx(expected, abs=1e-6)


@pytest.mark.parametrize("bias", [0.0, 0.5, 0.9, 1.0])
def test_sample_theta_bias_in_range(bias):
    rng = np.random.RandomState(0)
    for _ in range(20):
        deg = _sample_theta_deg(rng, bias, 3.0)
        assert -180.0 <= deg <= 180.0


def test_anchor_delta_identity():
    dx, dy = _anchor_delta((10.0, 20.0), (10.0, 20.0), 0.0)
    assert dx == pytest.approx(0.0)
    assert dy == pytest.approx(0.0)


def test_anchor_delta_90_deg():
    # golden (1,0) rotated 90° → (0,1); live charger at (0,1) → zero delta.
    dx, dy = _anchor_delta((1.0, 0.0), (0.0, 1.0), math.radians(90.0))
    assert dx == pytest.approx(0.0, abs=1e-6)
    assert dy == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize(
    "n_cur,n_min,elite_mean",
    [
        (10000, 50, 0.1),
        (10000, 50, 0.6),
        (10000, 50, 0.9),
        (200, 50, 0.8),
        (50, 50, 0.99),
    ],
)
def test_n_target_bounds(n_cur, n_min, elite_mean):
    t = _n_target(n_cur, n_min, 10.0, 10.0, 2.0, 5.0, 0.3, elite_mean)
    assert n_min <= t <= n_cur
    assert t <= max(n_min, int(math.ceil(n_cur * 0.8)))


def test_merge_keeps_better_of_cluster():
    dx = np.array([0.0, 2.0, 50.0], dtype=np.float32)
    dy = np.array([0.0, 2.0, 0.0], dtype=np.float32)
    th = np.zeros(3, dtype=np.float32)
    sc = np.array([0.4, 0.95, 0.7], dtype=np.float32)
    dx2, _, _, sc2 = _merge_close(dx, dy, th, sc, 5.0, 0.3)
    assert dx2.size == 2
    assert float(sc2[0]) == pytest.approx(0.95)


def test_init_cardinal_fraction_report():
    r = match_walls_particle(_body())
    assert r["init_cardinal_fraction"] >= 0.7
    assert r["mode"] == "particle"


def _disable_visibility_gate(body: dict) -> dict:
    """Tiny unit fixtures are below the live-extent gate; test transform recovery."""
    body = dict(body)
    body["live_visibility_gate"] = False
    return body


def test_history_round_numbers_sequential():
    r = match_walls_particle(_body(max_rounds=5))
    rounds = [h["round"] for h in r["history"]]
    assert rounds == list(range(1, len(rounds) + 1))


def test_dy_translation():
    g = _box_map()
    live = _box_map(dy_px=4)
    body = walls_payload(parse_map(g), parse_map(live), mode="particle")
    body.update(
        {
            "force_cpu": True,
            "n_particles": 100,
            "n_min": 25,
            "max_rounds": 12,
            "search_window_cm": 100.0,
            "seed": 3,
            "refine": True,
        }
    )
    r = match_walls_particle(body)
    assert abs(r["dy_cm"] - 20.0) < 18.0


@pytest.mark.parametrize("theta", [0.0, 90.0, 180.0, 270.0])
def test_identity_rotation_fixture_self_match(theta):
    """Rotated L against itself (same live=golden) stays near identity transform."""
    raw = _box_map(asymmetric=True, theta_deg=theta)
    body = walls_payload(parse_map(raw), parse_map(raw), mode="particle")
    body.update(
        {
            "force_cpu": True,
            "n_particles": 80,
            "n_min": 20,
            "max_rounds": 10,
            "seed": 5,
            "refine": False,
            "search_window_cm": 80.0,
            "live_visibility_gate": False,
        }
    )
    r = match_walls_particle(body)
    assert abs(r["dx_cm"]) < 20.0
    assert abs(r["dy_cm"]) < 20.0
    assert _angle_diff_deg(math.degrees(r["theta_rad"]), 0.0) < 12.0
    assert r["confidence"] >= 0.45


def test_resample_empty_elite_size():
    rng = np.random.RandomState(0)
    empty = np.array([], dtype=np.float32)
    dx, dy, th, scores = _resample_near(
        rng, empty, empty, empty, empty, 40, 50.0, 5.0, 0.3, 0.9, 3.0, (1, 2), (3, 4)
    )
    assert dx.shape == dy.shape == th.shape == scores.shape == (40,)
    assert not np.isfinite(scores).any()


def test_elite_stats_spread():
    dx = np.array([0.0, 10.0], dtype=np.float32)
    dy = np.array([0.0, 0.0], dtype=np.float32)
    th = np.array([0.0, 0.0], dtype=np.float32)
    sdx, sdy, sdeg = _elite_stats(dx, dy, th)
    assert sdx > 0
    assert sdy == pytest.approx(0.0)
    assert sdeg == pytest.approx(0.0)


def test_particle_response_keys():
    r = match_walls_particle(_body())
    for key in (
        "dx_cm",
        "dy_cm",
        "theta_rad",
        "theta_deg",
        "confidence",
        "forward_overlap",
        "backward_overlap",
        "backend",
        "mode",
        "rounds",
        "n_initial",
        "n_final",
        "init_cardinal_fraction",
        "history",
        "elapsed_ms",
        "candidates_evaluated",
    ):
        assert key in r
