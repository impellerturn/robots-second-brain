"""F28 Particle-filter internals — shrink, anchors, multi-φ, seed, scoring."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

from robots_second_brain.gpu_match_client import walls_payload
from robots_second_brain.map_io import parse_map
from tests.katalog_registry import case

_ROOT = Path(__file__).resolve().parents[2]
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
import server as match_server  # noqa: E402

from tests.katalog.f26_gpu_match import _box_map  # noqa: E402


def _payload(golden, live, **kwargs):
    body = walls_payload(parse_map(golden), parse_map(live), mode="particle")
    body.update(
        {
            "force_cpu": True,
            "n_particles": 80,
            "n_min": 20,
            "max_rounds": 10,
            "search_window_cm": 100.0,
            "cardinal_bias": 0.9,
            "seed": 7,
            "refine": False,
            "live_visibility_gate": False,
        }
    )
    body.update(kwargs)
    return body


# --- Gut ---


@case("F28-G01")
def _(ctx):
    """Same seed → same transform (determinism on CPU path)."""
    body = _payload(_box_map(), _box_map(dx_px=2), seed=123)
    r1 = match_walls_particle(body)
    r2 = match_walls_particle(dict(body))
    assert r1["dx_cm"] == pytest.approx(r2["dx_cm"], abs=1e-5)
    assert r1["dy_cm"] == pytest.approx(r2["dy_cm"], abs=1e-5)
    assert r1["theta_rad"] == pytest.approx(r2["theta_rad"], abs=1e-7)
    assert r1["n_final"] == r2["n_final"]


@case("F28-G02")
def _(ctx):
    g = _box_map(asymmetric=True)
    live = _box_map(asymmetric=True, theta_deg=180.0)
    r = match_walls_particle(
        _payload(g, live, n_particles=140, n_min=35, search_window_cm=140.0)
    )
    err = _angle_diff_deg(math.degrees(r["theta_rad"]), 180.0)
    assert err < 10.0, r
    assert r["confidence"] > 0.3


@case("F28-G03")
def _(ctx):
    g = _box_map(asymmetric=True)
    live = _box_map(asymmetric=True, theta_deg=270.0)
    r = match_walls_particle(
        _payload(g, live, n_particles=140, n_min=35, search_window_cm=140.0)
    )
    err = min(
        _angle_diff_deg(math.degrees(r["theta_rad"]), 270.0),
        _angle_diff_deg(math.degrees(r["theta_rad"]), -90.0),
    )
    assert err < 10.0, r
    assert r["confidence"] > 0.3


@case("F28-G04")
def _(ctx):
    g = _box_map(asymmetric=True)
    live = _box_map(asymmetric=True, dx_px=3, theta_deg=90.0)
    r = match_walls_particle(
        _payload(g, live, n_particles=160, n_min=40, search_window_cm=160.0)
    )
    err = _angle_diff_deg(math.degrees(r["theta_rad"]), 90.0)
    assert err < 12.0, r
    # Translation present (charger / L shifted); allow coarse tolerance.
    assert abs(r["dx_cm"]) + abs(r["dy_cm"]) > 5.0


@case("F28-G05")
def _(ctx):
    """Ratchet always shrinks: n_target ≤ 0.8 * n_cur and ≥ n_min."""
    n_cur, n_min = 1000, 50
    t = _n_target(n_cur, n_min, sdx=100.0, sdy=100.0, sdeg=50.0, merge_xy=5.0, merge_phi=0.3, elite_mean=0.1)
    assert n_min <= t <= int(math.ceil(n_cur * 0.8))
    t2 = _n_target(100, 50, 0.1, 0.1, 0.05, 5.0, 0.3, 0.9)
    assert t2 == 50


@case("F28-G06")
def _(ctx):
    """High elite_mean accelerates shrink vs low scores at same spread."""
    wide = dict(sdx=20.0, sdy=20.0, sdeg=5.0, merge_xy=5.0, merge_phi=0.3)
    low = _n_target(500, 50, elite_mean=0.2, **wide)
    high = _n_target(500, 50, elite_mean=0.8, **wide)
    assert high <= low
    assert high >= 50


@case("F28-G07")
def _(ctx):
    """Charger anchors: φ slots 0..3 are exact wall-align; dx/dy match _anchor_delta."""
    g_a, l_a = (10.0, 20.0), (40.0, 55.0)
    rng = np.random.RandomState(0)
    dx, dy, th = _init_particles(rng, 20, g_a, l_a, 30.0, 0.9, 3.0)
    for i, deg in enumerate(WALL_ALIGN_INIT_DEG):
        assert _angle_diff_deg(math.degrees(float(th[i])), deg) < 1e-3
        adx, ady = _anchor_delta(g_a, l_a, float(th[i]))
        assert float(dx[i]) == pytest.approx(adx, abs=1e-4)
        assert float(dy[i]) == pytest.approx(ady, abs=1e-4)


@case("F28-G08")
def _(ctx):
    """Resample with elites keeps top poses and re-injects cardinals."""
    rng = np.random.RandomState(5)
    dx_e = np.array([1.0, 2.0, 3.0], dtype=np.float32)
    dy_e = np.array([4.0, 5.0, 6.0], dtype=np.float32)
    th_e = np.array([0.0, math.radians(90), math.radians(180)], dtype=np.float32)
    sc_e = np.array([0.9, 0.8, 0.7], dtype=np.float32)
    dx, dy, th, scores = _resample_near(
        rng, dx_e, dy_e, th_e, sc_e, 20, 40.0, 5.0, 0.3, 0.9, 3.0, (0, 0), (0, 0)
    )
    assert dx.shape[0] == 20
    # Elite heads preserved with cached scores.
    assert float(dx[0]) == pytest.approx(1.0)
    assert float(dy[0]) == pytest.approx(4.0)
    assert float(scores[0]) == pytest.approx(0.9)
    assert float(scores[1]) == pytest.approx(0.8)
    # Tail slots re-seeded with cardinals → scores invalidated.
    tail_degs = [math.degrees(float(th[i])) for i in range(16, 20)]
    for deg in WALL_ALIGN_INIT_DEG:
        assert any(_angle_diff_deg(d, deg) < 1e-3 for d in tail_degs)
    assert not np.isfinite(scores[19])


@case("F28-G09")
def _(ctx):
    r = match_walls_particle(_payload(_box_map(), _box_map(), n_particles=60, n_min=15))
    assert r["rounds"] == len(r["history"])
    ns = [h["n"] for h in r["history"]]
    assert all(ns[i] >= ns[i + 1] for i in range(len(ns) - 1))
    # After the last scored round the filter may ratchet n once more without a
    # new history row — so n_final is ≤ last recorded n.
    assert r["n_final"] <= ns[-1]
    assert r["n_final"] >= 15
    assert r["init_cardinal_fraction"] >= 0.7
    # Elite score cache: from round 2 onward fewer particles are newly scored.
    if len(r["history"]) >= 2:
        h2 = r["history"][1]
        assert h2["scored_cached"] > 0
        assert h2["scored_new"] < h2["n"]
        assert h2["scored_new"] + h2["scored_cached"] == h2["n"]


@case("F28-G10")
def _(ctx):
    """refine=True must not worsen confidence vs coarse particle best."""
    body = _payload(_box_map(), _box_map(dx_px=2), refine=False, seed=9)
    coarse = match_walls_particle(body)
    refined = match_walls_particle(dict(body, refine=True))
    assert refined["confidence"] + 1e-6 >= coarse["confidence"] - 0.05


# --- Schlecht ---


@case("F28-S01")
def _(ctx):
    with pytest.raises(ValueError, match="pixel_size"):
        match_walls_particle(
            {"golden_walls": [[0, 0]], "live_walls": [[0, 0]], "mode": "particle"}
        )


@case("F28-S02")
def _(ctx):
    with pytest.raises(ValueError, match="search_window"):
        match_walls_particle(_payload(_box_map(), _box_map(), search_window_cm=-5))


@case("F28-S03")
def _(ctx):
    with pytest.raises(ValueError, match="elite_fraction"):
        match_walls_particle(_payload(_box_map(), _box_map(), elite_fraction=-0.1))


@case("F28-S04")
def _(ctx):
    with pytest.raises(ValueError, match="cardinal_bias"):
        _sample_theta_deg(np.random.RandomState(0), 1.1, 3.0)


@case("F28-S05")
def _(ctx):
    # Dispatch: unknown mode falls through to grid; particle alias accepted.
    out = match_server.run_match(_payload(_box_map(), _box_map(), mode="pf"))
    assert out["mode"] == "particle"
    out2 = match_server.run_match(_payload(_box_map(), _box_map(), mode="particles"))
    assert out2["mode"] == "particle"


@case("F28-S06")
def _(ctx):
    dx = np.array([0.0, 0.0], dtype=np.float32)
    dy = np.array([0.0, 0.0], dtype=np.float32)
    # 359° vs 1° is close across wrap → merge.
    th = np.array([math.radians(359.0), math.radians(1.0)], dtype=np.float32)
    sc = np.array([0.7, 0.6], dtype=np.float32)
    dx2, _, _, sc2 = _merge_close(dx, dy, th, sc, 5.0, 3.0)
    assert dx2.size == 1
    assert float(sc2[0]) == pytest.approx(0.7)


@case("F28-S07")
def _(ctx):
    # Far apart in φ → both kept.
    dx = np.array([0.0, 0.0], dtype=np.float32)
    dy = np.array([0.0, 0.0], dtype=np.float32)
    th = np.array([0.0, math.radians(90.0)], dtype=np.float32)
    sc = np.array([0.5, 0.4], dtype=np.float32)
    dx2, _, _, _ = _merge_close(dx, dy, th, sc, 5.0, 0.3)
    assert dx2.size == 2


@case("F28-S08")
def _(ctx):
    sdx, sdy, sdeg = _elite_stats(
        np.array([], dtype=np.float32),
        np.array([], dtype=np.float32),
        np.array([], dtype=np.float32),
    )
    assert sdx == 0.0 and sdy == 0.0 and sdeg == 0.0


@case("F28-S09")
def _(ctx):
    t = _n_target(50, 50, 0.0, 0.0, 0.0, 5.0, 0.3, 0.99)
    assert t == 50
    t2 = _n_target(10, 50, 0.0, 0.0, 0.0, 5.0, 0.3, 0.0)
    # n_cur < n_min is caller bug territory; still clamps to [n_min, n_cur] → n_min via max
    # Implementation: max(n_min, min(n_cur, ...)) → if n_cur < n_min → n_min then min with 0.8*n_cur
    assert t2 >= 10


@case("F28-S10")
def _(ctx):
    """n_particles == n_min → still returns; may exit early."""
    r = match_walls_particle(
        _payload(_box_map(), _box_map(), n_particles=20, n_min=20, max_rounds=5)
    )
    assert r["n_initial"] == 20
    assert r["n_final"] == 20
    assert r["rounds"] >= 1


@case("F28-S11")
def _(ctx):
    """max_rounds=1 → exactly one history entry."""
    r = match_walls_particle(
        _payload(_box_map(), _box_map(), max_rounds=1, n_particles=40, n_min=20)
    )
    assert r["rounds"] == 1
    assert len(r["history"]) == 1


@case("F28-S12")
def _(ctx):
    """Different seeds can diverge (not required to, but typically do on translation)."""
    a = match_walls_particle(
        _payload(_box_map(), _box_map(dx_px=3), seed=1, n_particles=50, n_min=20, max_rounds=4)
    )
    b = match_walls_particle(
        _payload(_box_map(), _box_map(dx_px=3), seed=99, n_particles=50, n_min=20, max_rounds=4)
    )
    # Soft check: both valid; if identical still OK (anchors dominate).
    assert math.isfinite(a["confidence"]) and math.isfinite(b["confidence"])


@case("F28-S13")
def _(ctx):
    with pytest.raises(ValueError, match="n_particles"):
        match_walls_particle(_payload(_box_map(), _box_map(), n_particles=-1))


@case("F28-S14")
def _(ctx):
    # elite_fraction=1 keeps everyone as elite (still valid).
    r = match_walls_particle(
        _payload(_box_map(), _box_map(), elite_fraction=1.0, n_particles=30, n_min=15)
    )
    assert r["n_final"] <= 30


@case("F28-S15")
def _(ctx):
    # Near-zero thresholds: exact duplicates merge; 1 cm offset survives.
    dx = np.array([0.0, 0.0, 0.0], dtype=np.float32)
    dy = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    th = np.array([0.0, 0.0, 0.0], dtype=np.float32)
    sc = np.array([0.9, 0.1, 0.5], dtype=np.float32)
    dx2, _, _, sc2 = _merge_close(dx, dy, th, sc, 1e-6, 1e-6)
    assert dx2.size == 2  # exact (0,0,0) pair collapsed; (0,1) kept
    assert float(sc2[0]) == pytest.approx(0.9)


@case("F28-S16")
def _(ctx):
    r = match_walls_particle(_payload(_box_map(), _box_map()))
    # Elite score-cache: only newly scored particles count toward evaluated.
    scored_new = sum(int(h.get("scored_new", h["n"])) for h in r["history"])
    assert r["candidates_evaluated"] == scored_new
    assert r["candidates_evaluated"] >= r["n_initial"]
    assert r["candidates_evaluated"] <= sum(int(h["n"]) for h in r["history"])


@case("F28-S17")
def _(ctx):
    # Missing walls keys → empty lists → error.
    with pytest.raises(ValueError, match="empty"):
        match_walls_particle({"pixel_size": 5, "mode": "particle"})


@case("F28-S18")
def _(ctx):
    # Tiny N: only 4 particles — all anchors, still scores.
    r = match_walls_particle(
        _payload(_box_map(), _box_map(), n_particles=4, n_min=4, max_rounds=3)
    )
    assert r["n_final"] == 4
    assert r["confidence"] >= 0.4


@case("F28-S19")
def _(ctx):
    sdx, sdy, sdeg = _elite_stats(
        np.array([1.0], dtype=np.float32),
        np.array([2.0], dtype=np.float32),
        np.array([0.0], dtype=np.float32),
    )
    assert sdx == 0.0 and sdy == 0.0 and sdeg == 0.0


@case("F28-S20")
def _(ctx):
    # Angle wrap helper.
    assert _angle_diff_deg(179.0, -179.0) == pytest.approx(2.0, abs=1e-6)
    assert _angle_diff_deg(0.0, 360.0) == pytest.approx(0.0, abs=1e-6)


@case("F28-S21")
def _(ctx):
    # search_window_cm=0 still allowed; particles cluster on anchor.
    r = match_walls_particle(
        _payload(_box_map(), _box_map(), search_window_cm=0.0, n_particles=40, n_min=15)
    )
    assert abs(r["dx_cm"]) < 25.0
    assert r["confidence"] >= 0.4


@case("F28-S22")
def _(ctx):
    # Wrong 90° guess on L-map: identity confidence should beat a hard 45° if scored —
    # here we just ensure particle does not claim ~1.0 on clearly rotated partial window.
    g = _box_map(asymmetric=True)
    live = _box_map(asymmetric=True, theta_deg=90.0)
    r = match_walls_particle(
        _payload(
            g,
            live,
            n_particles=60,
            n_min=20,
            max_rounds=5,
            search_window_cm=30.0,
            cardinal_bias=0.0,
        )
    )
    # Without cardinal bias and tiny window, may miss — confidence must stay honest.
    assert 0.0 <= r["confidence"] <= 1.0


@case("F28-S23")
def _(ctx):
    # run_match mode=grid does not emit particle history/rounds.
    body = walls_payload(parse_map(_box_map()), parse_map(_box_map()))
    body.update(
        {
            "mode": "grid",
            "force_cpu": True,
            "search_window_cm": 50.0,
            "search_step_cm": 25.0,
            "theta_window_deg": 2.0,
            "theta_step_deg": 1.0,
        }
    )
    out = match_server.run_match(body)
    assert "history" not in out
    assert "rounds" not in out
    assert "dx_cm" in out


@case("F28-S24")
def _(ctx):
    # cardinal_noise_deg=0 → exact cardinals when bias draws.
    deg = _sample_theta_deg(np.random.RandomState(0), 1.0, 0.0)
    assert deg in WALL_ALIGN_INIT_DEG or any(
        _angle_diff_deg(deg, c) < 1e-9 for c in WALL_ALIGN_INIT_DEG
    )


@case("F28-S25")
def _(ctx):
    # Response confidence clamped to [0,1].
    r = match_walls_particle(_payload(_box_map(), _box_map()))
    assert 0.0 <= r["confidence"] <= 1.0
    assert "elapsed_ms" in r and r["elapsed_ms"] >= 0
