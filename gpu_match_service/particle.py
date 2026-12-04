# -*- coding: utf-8 -*-
"""GPU particle-filter scan match (Python 3.5 / Kepler CC 3.0).

Particles are candidate rigid transforms (dx_cm, dy_cm, theta_rad) mapping
golden → live. Orientation is heavily biased to Valetudo wall-align angles
0° / 90° / 180° / 270° at init (and when exploring resample noise).
"""
from __future__ import print_function, division

import logging
import math
import time

import numpy as np

from engine import (
    DEFAULT_SEARCH_WINDOW_CM,
    MAX_GOLDEN_POINTS,
    MAX_GRID_SIDE,
    _SCORER,
    _SEARCH_SAMPLE_STEP,
    _anchor_pairs,
    _as_points,
    _build_likelihood_field,
    _build_occ,
    _invert_candidate_arrays,
    _match_confidence,
    _normalize_deg,
    _sample_points,
    _score_cpu,
    refine_icp,
    resolve_lf_falloff_power,
    resolve_lf_sigma_px,
    resolve_score_mode,
)

LOG = logging.getLogger("mapmatch.particle")

# Prod-tuned default (HA also sends n_particles explicitly).
# 800 gives each cardinal enough translation-lattice coverage for partial scans.
DEFAULT_N_PARTICLES = 800
DEFAULT_N_MIN = 50
DEFAULT_MAX_ROUNDS = 25
DEFAULT_ELITE_FRACTION = 0.25
DEFAULT_MERGE_XY_CM = 5.0
DEFAULT_MERGE_PHI_DEG = 0.3
# F44 warm-start / early-stop (Addon MatchOrchestrator).
DEFAULT_ELITE_RESPONSE_K = 50
DEFAULT_EARLY_STOP_CONFIDENCE = 0.75
DEFAULT_EARLY_STOP_MIN_ROUNDS = 2
# Fraction of particles whose φ is drawn near a wall-align cardinal.
DEFAULT_CARDINAL_BIAS = 0.9
DEFAULT_CARDINAL_NOISE_DEG = 3.0
# 270° ≡ −90° after normalize; listed explicitly for clarity.
WALL_ALIGN_INIT_DEG = (0.0, 90.0, 180.0, 270.0)
# Off-cardinal rings around each wall-align angle. Partial scans without a live
# dock often peak ~15° off a cardinal (e.g. Flur ~165° = 180−15).
INIT_THETA_OFFSETS_DEG = (0.0, -10.0, 10.0, -15.0, 15.0, -20.0, 20.0, -25.0, 25.0)
# Early init seeds stay within ~15° of cardinals so init_cardinal_fraction
# stays high; wider ±20/±25 rings are for resample reinject / lattice pass 2.
INIT_THETA_CORE_OFFSETS_DEG = (0.0, -10.0, 10.0, -15.0, 15.0)
# Coarse golden-floor lattice (cm) so partial scans hit the right basin.
DEFAULT_TRANSLATION_GRID_STEP_CM = 35.0
DEFAULT_MULTI_BASIN_ELITE = True
# Wider polish when live has no charger (cardinal lock / wrong-room basins).
DEFAULT_POLISH_DEG_NO_DOCK = 25.0
DEFAULT_POLISH_DEG_STEP_NO_DOCK = 5.0
DEFAULT_POLISH_XY_NO_DOCK = 50.0
DEFAULT_POLISH_STEP_NO_DOCK = 10.0
# Blended wall+floor champion gate; lower without a live dock so a strong
# ~165° basin can beat a mediocre wall-argmax false peak.
DEFAULT_MULTI_BASIN_BLEND_GATE = 0.65
DEFAULT_MULTI_BASIN_BLEND_GATE_NO_DOCK = 0.50
# Wall-LF margin: another basin may overturn the wall winner only if clearly better.
DEFAULT_WALL_CHAMPION_MARGIN = 0.05
DEFAULT_GATE_COLLAPSE_EPS = 0.05
DEFAULT_POLISH_WALL_REGRESS = 0.03
# Without a live dock the σ=1 LF peak is ~15 cm wide — lattice seeds die before
# polish. Search with a wider field; report confidence still at lf_sigma.
DEFAULT_SEARCH_SIGMA_SCALE_NO_DOCK = 2.0
# More particles without a dock so a spatial lattice can cover the golden map
# densely enough for off-cardinal hits (Flur ~165° = 180−15 needs the right cell;
# a ~−90° partial needs ~400 2D cells on the same bbox).
# ~5000 → ~413 cells × 12 angles → both ideal cells hit on the synthetic golden.
DEFAULT_N_PARTICLES_NO_DOCK = 5000


def _init_theta_set_deg(*, core_only: bool = True):
    """Cardinals first, then off-cardinal offsets (stable, de-duplicated).

    Exact 0/90/180/270 must occupy the first slots so charger-aligned seeds
    stay predictable (F27-G06 / F28-G07) before ±10/±15 rings fill in.
    """
    out = []
    seen = set()
    for card in WALL_ALIGN_INIT_DEG:
        deg = _normalize_deg(card)
        key = round(deg, 3)
        if key in seen:
            continue
        seen.add(key)
        out.append(deg)
    offsets = INIT_THETA_CORE_OFFSETS_DEG if core_only else INIT_THETA_OFFSETS_DEG
    for card in WALL_ALIGN_INIT_DEG:
        for off in offsets:
            if abs(float(off)) < 1e-12:
                continue
            deg = _normalize_deg(card + off)
            key = round(deg, 3)
            if key in seen:
                continue
            seen.add(key)
            out.append(deg)
    return out


def _angle_diff_deg(a, b):
    return abs(_normalize_deg(a - b))


def _nearest_cardinal_deg(deg):
    """Map any angle to nearest wall-align cardinal in {0,90,180,270}."""
    d = _normalize_deg(deg)
    best = WALL_ALIGN_INIT_DEG[0]
    best_err = _angle_diff_deg(d, best)
    for c in WALL_ALIGN_INIT_DEG[1:]:
        err = _angle_diff_deg(d, c)
        if err < best_err:
            best, best_err = c, err
    return best


def _nearest_basin_deg(deg, centers):
    """Map any angle to the nearest basin centre (cardinals + off-cardinal rings)."""
    if not centers:
        return _nearest_cardinal_deg(deg)
    d = _normalize_deg(deg)
    best = centers[0]
    best_err = _angle_diff_deg(d, best)
    for c in centers[1:]:
        err = _angle_diff_deg(d, c)
        if err < best_err:
            best, best_err = c, err
    return best


def _sample_theta_deg(rng, cardinal_bias, cardinal_noise_deg):
    """Draw one φ in degrees; massively peaked at 0/90/180/270 when bias high."""
    bias = float(cardinal_bias)
    if bias < 0.0 or bias > 1.0:
        raise ValueError("cardinal_bias must be in [0, 1]")
    if rng.rand() < bias:
        base = WALL_ALIGN_INIT_DEG[int(rng.randint(0, len(WALL_ALIGN_INIT_DEG)))]
        noise = float(rng.normal(0.0, float(cardinal_noise_deg)))
        return _normalize_deg(base + noise)
    return float(rng.uniform(-180.0, 180.0))


def _anchor_delta(g_anchor, l_anchor, theta_rad):
    """dx,dy so golden charger rotates onto live charger at theta."""
    cos_t = math.cos(theta_rad)
    sin_t = math.sin(theta_rad)
    rgx = cos_t * g_anchor[0] - sin_t * g_anchor[1]
    rgy = sin_t * g_anchor[0] + cos_t * g_anchor[1]
    return l_anchor[0] - rgx, l_anchor[1] - rgy


def _spatial_sample_lattice(lattice, n_cells):
    """Pick up to n_cells lattice points with even 2D coverage of the bbox.

    Row-major prefixes only cover one corner. Phased 1D stride still leaves
    multi-metre holes (Flur ideal cell was 2 m from the nearest sample at
    N≈2400). Snapping a regular 2D grid of bin centres onto the lattice keeps
    gaps near the step size whenever n_cells is large enough.
    """
    if not lattice or n_cells <= 0:
        return []
    if len(lattice) <= n_cells:
        return list(lattice)
    xs = [p[0] for p in lattice]
    ys = [p[1] for p in lattice]
    min_x = min(xs)
    max_x = max(xs)
    min_y = min(ys)
    max_y = max(ys)
    width = max(max_x - min_x, 1e-6)
    height = max(max_y - min_y, 1e-6)
    nx = max(1, int(round(math.sqrt(n_cells * width / height))))
    ny = max(1, int(round(n_cells / float(nx))))
    if nx < 1:
        nx = 1
    if ny < 1:
        ny = 1
    out = []
    seen = set()
    for iy in range(ny):
        for ix in range(nx):
            if len(out) >= n_cells:
                return out
            cx = min_x + (ix + 0.5) * width / float(nx)
            cy = min_y + (iy + 0.5) * height / float(ny)
            # Nearest unused lattice point to this bin centre (skip duplicates).
            best = None
            best_d = None
            for p in lattice:
                if p in seen:
                    continue
                d = (p[0] - cx) * (p[0] - cx) + (p[1] - cy) * (p[1] - cy)
                if best_d is None or d < best_d:
                    best_d = d
                    best = p
            if best is None:
                continue
            seen.add(best)
            out.append(best)
    return out


def _golden_lattice_cm(golden_pts, pixel_size, step_cm):
    """Subsample golden wall bbox on a cm grid (proxy for floor coverage)."""
    if not golden_pts:
        return []
    gs = np.asarray(golden_pts, dtype=np.float64)
    ps = float(pixel_size)
    step = max(float(step_cm), ps)
    min_x = float(gs[:, 0].min()) * ps
    max_x = float(gs[:, 0].max()) * ps
    min_y = float(gs[:, 1].min()) * ps
    max_y = float(gs[:, 1].max()) * ps
    xs = []
    x = min_x
    while x <= max_x + 1e-6:
        xs.append(x)
        x += step
    ys = []
    y = min_y
    while y <= max_y + 1e-6:
        ys.append(y)
        y += step
    return [(xx, yy) for yy in ys for xx in xs]


def _init_particles(
    rng,
    n,
    g_anchor,
    l_anchor,
    search_window_cm,
    cardinal_bias,
    cardinal_noise_deg,
    anchor_pairs=None,
    golden_pts=None,
    pixel_size=5.0,
    live_robot_cm=None,
    translation_grid_step_cm=DEFAULT_TRANSLATION_GRID_STEP_CM,
):
    """Random cloud + dock cardinals + per-cardinal translation lattice.

    The lattice places the live robot (or live centroid) onto a coarse golden
    grid at 0/90/180/270 so partial scans still seed the correct basin even
    when dock pairing is unavailable or far from truth.
    """
    pairs = list(anchor_pairs) if anchor_pairs else [(g_anchor, l_anchor)]
    if not pairs:
        pairs = [(g_anchor, l_anchor)]
    g0, l0 = pairs[0]
    base_dx, base_dy = _anchor_delta(g0, l0, 0.0)
    dx = base_dx + rng.uniform(-search_window_cm, search_window_cm, size=n).astype(
        np.float32
    )
    dy = base_dy + rng.uniform(-search_window_cm, search_window_cm, size=n).astype(
        np.float32
    )
    th = np.empty(n, dtype=np.float32)
    for i in range(n):
        th[i] = math.radians(
            _sample_theta_deg(rng, cardinal_bias, cardinal_noise_deg)
        )
    slot = 0
    theta_set = _init_theta_set_deg()
    # 1) Anchor-aligned poses on cardinals + off-cardinal rings (every dock pair
    # or centroid×centroid when one side has no dock).
    for g_a, l_a in pairs:
        for deg in theta_set:
            if slot >= n:
                break
            theta = math.radians(_normalize_deg(deg))
            adx, ady = _anchor_delta(g_a, l_a, theta)
            dx[slot] = adx
            dy[slot] = ady
            th[slot] = theta
            slot += 1
        if slot >= n:
            break
    # 2) Translation lattice: live robot (preferred) or live centroid → golden.
    # Seed a *spatially spread* subset of cells with cardinals + ±15/±20° rings.
    # Full theta×lattice round-robin only covered ~21 cells in one corner and
    # missed the true Flur cell (~165° needs the off-cardinal ring at that cell).
    live_ref = live_robot_cm if live_robot_cm is not None else l0
    lattice = _golden_lattice_cm(
        golden_pts or [], pixel_size, translation_grid_step_cm
    )
    if lattice and live_ref is not None and slot < n:
        # Angles per cell: cardinals + ±15° (covers hall ~165=180−15, room_a ~−90).
        # Keep the set small so spatial sampling can cover the golden map densely.
        # Pass 1: cardinals only across cells (keeps init_cardinal_fraction high).
        # Pass 2: ±15° rings for partial-scan basins (hall ~165°, room_a ~−90°).
        cells_card = _spatial_sample_lattice(lattice, max(1, (n - slot) // 4))
        for g_cell in cells_card:
            for deg in WALL_ALIGN_INIT_DEG:
                if slot >= n:
                    break
                theta = math.radians(_normalize_deg(deg))
                adx, ady = _anchor_delta(g_cell, live_ref, theta)
                dx[slot] = adx
                dy[slot] = ady
                th[slot] = theta
                slot += 1
            if slot >= n:
                break
        ring_angles = []
        for card in WALL_ALIGN_INIT_DEG:
            for off in (-15.0, 15.0):
                ring_angles.append(_normalize_deg(card + off))
        if slot < n and ring_angles:
            n_cells_ring = max(1, (n - slot) // max(1, len(ring_angles)))
            cells_ring = _spatial_sample_lattice(lattice, n_cells_ring)
            for g_cell in cells_ring:
                for deg in ring_angles:
                    if slot >= n:
                        break
                    theta = math.radians(_normalize_deg(deg))
                    adx, ady = _anchor_delta(g_cell, live_ref, theta)
                    dx[slot] = adx
                    dy[slot] = ady
                    th[slot] = theta
                    slot += 1
                if slot >= n:
                    break
    return dx, dy, th


def _elite_multi_basin(dx, dy, th, scores, elite_n):
    """Keep top particles from each cardinal basin, then fill from global top.

    Prevents early collapse onto a wrong ~0°/15° basin when a weaker-seeded
    −90°/270° hypothesis would win after refinement.
    """
    elite_n = max(1, int(elite_n))
    order = np.argsort(-scores)
    per = max(1, int(math.ceil(elite_n / float(len(WALL_ALIGN_INIT_DEG)))))
    picked = []
    picked_set = set()
    for card in WALL_ALIGN_INIT_DEG:
        taken = 0
        for idx in order:
            i = int(idx)
            if i in picked_set:
                continue
            if _nearest_cardinal_deg(math.degrees(float(th[i]))) != card:
                continue
            picked.append(i)
            picked_set.add(i)
            taken += 1
            if taken >= per:
                break
    for idx in order:
        if len(picked) >= elite_n:
            break
        i = int(idx)
        if i in picked_set:
            continue
        picked.append(i)
        picked_set.add(i)
    picked = picked[:elite_n]
    idx = np.asarray(picked, dtype=np.int32)
    return dx[idx].copy(), dy[idx].copy(), th[idx].copy(), scores[idx].copy()


def _score_particles(
    gx, gy, field, origin_x, origin_y, pixel_size, dx, dy, th, force_cpu, use_lf
):
    n = int(dx.shape[0])
    cand_cos = np.cos(th).astype(np.float32)
    cand_sin = np.sin(th).astype(np.float32)
    sc_cos, sc_sin = cand_cos, cand_sin
    sc_dx, sc_dy = dx.astype(np.float32), dy.astype(np.float32)
    if use_lf:
        sc_cos, sc_sin, sc_dx, sc_dy = _invert_candidate_arrays(
            cand_cos, cand_sin, sc_dx, sc_dy
        )
    if not force_cpu and _SCORER.ensure():
        try:
            scores = _SCORER.score(
                gx,
                gy,
                field,
                origin_x,
                origin_y,
                pixel_size,
                sc_cos,
                sc_sin,
                sc_dx,
                sc_dy,
            )
            return scores, "cuda", _SCORER.device_name
        except Exception as exc:
            LOG.warning("CUDA particle score failed (%s) — CPU", exc)
    scores = _score_cpu(
        gx,
        gy,
        field,
        origin_x,
        origin_y,
        pixel_size,
        sc_cos,
        sc_sin,
        sc_dx,
        sc_dy,
    )
    return scores, "cpu", None


def _merge_close(dx, dy, th, scores, merge_xy_cm, merge_phi_deg):
    """Keep better of pairs within merge thresholds. Arrays sorted by score desc."""
    order = np.argsort(-scores)
    kept = []
    for idx in order:
        i = int(idx)
        ok = True
        for j in kept:
            if math.hypot(float(dx[i] - dx[j]), float(dy[i] - dy[j])) >= merge_xy_cm:
                continue
            if (
                _angle_diff_deg(
                    math.degrees(float(th[i])), math.degrees(float(th[j]))
                )
                >= merge_phi_deg
            ):
                continue
            ok = False
            break
        if ok:
            kept.append(i)
    kept = np.asarray(kept, dtype=np.int32)
    return dx[kept], dy[kept], th[kept], scores[kept]


def _elite_stats(dx, dy, th):
    if dx.size == 0:
        return 0.0, 0.0, 0.0
    sdx = float(np.std(dx)) if dx.size > 1 else 0.0
    sdy = float(np.std(dy)) if dy.size > 1 else 0.0
    # Circular-ish std via unwrapped degrees around mean of first particle.
    degs = np.array([math.degrees(float(t)) for t in th], dtype=np.float64)
    ref = degs[0]
    wrapped = np.array([_normalize_deg(d - ref) for d in degs], dtype=np.float64)
    sdeg = float(np.std(wrapped)) if wrapped.size > 1 else 0.0
    return sdx, sdy, sdeg


def _n_target(n_cur, n_min, sdx, sdy, sdeg, merge_xy, merge_phi, elite_mean):
    """Shrink toward n_min when the elite cloud is tight and scores are decent.

    diversity ≈ product of spread in merge-units. When particles cluster near
    one hypothesis, diversity drops and N collapses to n_min. Every round also
    ratchets N down by 20% so 10k→50 finishes even if the cloud is still wide.
    """
    diversity = (
        (1.0 + sdx / max(merge_xy, 1e-6))
        * (1.0 + sdy / max(merge_xy, 1e-6))
        * (1.0 + sdeg / max(merge_phi, 1e-6))
    )
    target = int(math.ceil(n_min * max(1.0, diversity)))
    target = max(n_min, min(int(n_cur), target))
    # Steady ratchet toward n_min (always).
    target = max(n_min, min(target, int(math.ceil(n_cur * 0.8))))
    if elite_mean >= 0.5 and target > n_min:
        target = max(n_min, min(target, int(math.ceil(n_cur * 0.65))))
    if elite_mean >= 0.75 and sdx < 3.0 * merge_xy and sdeg < 3.0 * merge_phi:
        target = max(n_min, min(target, int(math.ceil(n_cur * 0.5))))
    return target


def _resample_near(
    rng,
    dx_e,
    dy_e,
    th_e,
    scores_e,
    n_out,
    search_window_cm,
    merge_xy,
    merge_phi,
    cardinal_bias,
    cardinal_noise_deg,
    g_anchor,
    l_anchor,
    anchor_pairs=None,
    golden_pts=None,
    pixel_size=5.0,
    live_robot_cm=None,
    translation_grid_step_cm=DEFAULT_TRANSLATION_GRID_STEP_CM,
):
    """Build n_out particles: keep elites, re-seed cardinals, fill with noise.

    Returns ``(dx, dy, th, scores)``. Copied elite poses keep their previous
    score (map data is fixed within a match); new / overwritten slots are NaN
    and must be scored next round.
    """
    pairs = list(anchor_pairs) if anchor_pairs else [(g_anchor, l_anchor)]
    n_e = int(dx_e.shape[0])
    if n_e == 0:
        dx, dy, th = _init_particles(
            rng,
            n_out,
            g_anchor,
            l_anchor,
            search_window_cm,
            cardinal_bias,
            cardinal_noise_deg,
            anchor_pairs=pairs,
            golden_pts=golden_pts,
            pixel_size=pixel_size,
            live_robot_cm=live_robot_cm,
            translation_grid_step_cm=translation_grid_step_cm,
        )
        scores = np.full(n_out, np.nan, dtype=np.float32)
        return dx, dy, th, scores

    keep_n = min(n_e, n_out)
    dx = np.empty(n_out, dtype=np.float32)
    dy = np.empty(n_out, dtype=np.float32)
    th = np.empty(n_out, dtype=np.float32)
    scores = np.full(n_out, np.nan, dtype=np.float32)
    dx[:keep_n] = dx_e[:keep_n]
    dy[:keep_n] = dy_e[:keep_n]
    th[:keep_n] = th_e[:keep_n]
    scores[:keep_n] = scores_e[:keep_n].astype(np.float32, copy=False)

    # Re-inject from the end, but never overwrite kept elites (slot >= keep_n).
    # Previously theta_set + lattice reinject could walk into the elite prefix
    # once n_out shrank (~50), wiping the correct basin found in round 1.
    seed_slots = []
    slot = n_out - 1
    floor_slot = keep_n  # inclusive lower bound for reinject writes
    theta_set = _init_theta_set_deg()
    for g_a, l_a in pairs:
        for deg in theta_set:
            if slot < floor_slot:
                break
            use = slot
            theta = math.radians(_normalize_deg(deg))
            adx, ady = _anchor_delta(g_a, l_a, theta)
            dx[use] = adx
            dy[use] = ady
            th[use] = theta
            scores[use] = np.nan  # pose may have changed → must rescore
            seed_slots.append(use)
            slot -= 1
        if slot < floor_slot:
            break
    # Sparse lattice reinject so weaker basins can re-enter while N shrinks.
    live_ref = live_robot_cm if live_robot_cm is not None else l_anchor
    lattice = _golden_lattice_cm(
        golden_pts or [], pixel_size, max(translation_grid_step_cm, 80.0)
    )
    if lattice and live_ref is not None:
        reinject_deg = []
        for card in WALL_ALIGN_INIT_DEG:
            reinject_deg.append(card)
            for off in (-20.0, 20.0, -15.0, 15.0):
                reinject_deg.append(_normalize_deg(card + off))
        for deg in reinject_deg:
            if slot < floor_slot:
                break
            g_cell = lattice[int(rng.randint(0, len(lattice)))]
            theta = math.radians(_normalize_deg(deg))
            adx, ady = _anchor_delta(g_cell, live_ref, theta)
            dx[slot] = adx
            dy[slot] = ady
            th[slot] = theta
            scores[slot] = np.nan
            seed_slots.append(slot)
            slot -= 1
    seed_n = len(seed_slots)

    sdx, sdy, sdeg = _elite_stats(dx_e, dy_e, th_e)
    sig_xy = max(merge_xy, 0.5 * max(sdx, sdy), 2.0)
    sig_deg = max(merge_phi, 0.5 * sdeg, 0.5)

    w = np.maximum(scores_e.astype(np.float64), 1e-6)
    w = w / w.sum()

    for i in range(keep_n, n_out - seed_n):
        parent = int(rng.choice(n_e, p=w))
        dx[i] = float(dx_e[parent] + rng.normal(0.0, sig_xy))
        dy[i] = float(dy_e[parent] + rng.normal(0.0, sig_xy))
        if rng.rand() < 0.25 * cardinal_bias:
            base = WALL_ALIGN_INIT_DEG[int(rng.randint(0, len(WALL_ALIGN_INIT_DEG)))]
            th[i] = math.radians(
                _normalize_deg(base + float(rng.normal(0.0, cardinal_noise_deg)))
            )
        else:
            th[i] = math.radians(
                _normalize_deg(
                    math.degrees(float(th_e[parent])) + float(rng.normal(0.0, sig_deg))
                )
            )
        # scores[i] already NaN
    return dx, dy, th, scores


def match_walls_particle(payload):
    """Particle-filter match; returns same transform fields + round history."""
    t0 = time.time()
    if not isinstance(payload, dict):
        raise ValueError("body must be object")

    pixel_size = float(payload.get("pixel_size") or payload.get("pixelSize") or 0)
    if pixel_size <= 0:
        raise ValueError("pixel_size must be > 0")
    ps_g = payload.get("golden_pixel_size")
    ps_l = payload.get("live_pixel_size")
    if ps_g is not None and ps_l is not None and float(ps_g) != float(ps_l):
        raise ValueError(
            "pixelSize mismatch: golden={} live={}".format(ps_g, ps_l)
        )

    golden_pts = _as_points(payload.get("golden_walls") or [])
    live_pts = _as_points(payload.get("live_walls") or [])
    if not golden_pts:
        raise ValueError("golden_walls empty")
    if not live_pts:
        raise ValueError("live_walls empty")

    search_window_cm = float(payload.get("search_window_cm", DEFAULT_SEARCH_WINDOW_CM))
    if search_window_cm < 0:
        raise ValueError("search_window_cm must be >= 0")

    g_ch = payload.get("golden_charger_cm")
    l_ch = payload.get("live_charger_cm")
    no_live_dock = l_ch is None and not payload.get("live_chargers_cm")
    # Default N is higher without a live dock (spatial lattice needs density).
    # Explicit payload n_particles always wins.
    default_n = (
        DEFAULT_N_PARTICLES_NO_DOCK if no_live_dock else DEFAULT_N_PARTICLES
    )
    raw_init_poses = payload.get("init_poses")
    warm_start = bool(payload.get("warm_start")) or (
        isinstance(raw_init_poses, (list, tuple)) and len(raw_init_poses) > 0
    )
    init_scores_valid = bool(payload.get("init_scores_valid", False))
    early_stop_confidence = float(
        payload.get("early_stop_confidence", DEFAULT_EARLY_STOP_CONFIDENCE)
    )
    early_stop_min_rounds = int(
        payload.get("early_stop_min_rounds", DEFAULT_EARLY_STOP_MIN_ROUNDS)
    )
    elite_response_k = int(payload.get("elite_keep", DEFAULT_ELITE_RESPONSE_K))
    if elite_response_k <= 0:
        elite_response_k = DEFAULT_ELITE_RESPONSE_K

    n_particles = int(payload.get("n_particles", default_n))
    # Reject empty clouds before the no-dock floor can rewrite 0 → 5000 (F29-S24).
    if n_particles <= 0:
        raise ValueError("n_particles must be > 0")
    # Cold start without a live dock needs dense lattice coverage. Warm starts
    # keep the caller's N (typically ~200) — do not inflate to the no-dock floor.
    if (
        no_live_dock
        and not warm_start
        and n_particles < DEFAULT_N_PARTICLES_NO_DOCK
    ):
        n_particles = DEFAULT_N_PARTICLES_NO_DOCK
    n_min = int(payload.get("n_min", DEFAULT_N_MIN))
    max_rounds = int(payload.get("max_rounds", DEFAULT_MAX_ROUNDS))
    elite_fraction = float(payload.get("elite_fraction", DEFAULT_ELITE_FRACTION))
    merge_xy = float(payload.get("merge_xy_cm", DEFAULT_MERGE_XY_CM))
    merge_phi = float(payload.get("merge_phi_deg", DEFAULT_MERGE_PHI_DEG))
    cardinal_bias = float(payload.get("cardinal_bias", DEFAULT_CARDINAL_BIAS))
    cardinal_noise = float(
        payload.get("cardinal_noise_deg", DEFAULT_CARDINAL_NOISE_DEG)
    )
    refine = bool(payload.get("refine", True))
    force_cpu = bool(payload.get("force_cpu", False))
    seed = payload.get("seed", None)
    score_mode = resolve_score_mode(payload)
    lf_sigma = resolve_lf_sigma_px(payload)
    lf_falloff = resolve_lf_falloff_power(payload)
    use_lf = score_mode == "likelihood"
    if n_min <= 0:
        raise ValueError("n_min must be > 0")
    if n_min > n_particles:
        raise ValueError("n_min must be <= n_particles")
    if max_rounds <= 0:
        raise ValueError("max_rounds must be > 0")
    if not (0.0 < elite_fraction <= 1.0):
        raise ValueError("elite_fraction must be in (0, 1]")
    if merge_xy < 0 or merge_phi < 0:
        raise ValueError("merge thresholds must be >= 0")
    if cardinal_bias < 0.0 or cardinal_bias > 1.0:
        raise ValueError("cardinal_bias must be in [0, 1]")
    if early_stop_confidence < 0.0 or early_stop_confidence > 1.0:
        raise ValueError("early_stop_confidence must be in [0, 1]")

    live_floor_pts = _as_points(payload.get("live_floor") or [])
    golden_floor_pts = _as_points(payload.get("golden_floor") or [])
    live_robot_cm = None
    raw_robot = payload.get("live_robot_cm")
    if isinstance(raw_robot, (list, tuple)) and len(raw_robot) >= 2:
        live_robot_cm = (float(raw_robot[0]), float(raw_robot[1]))
    translation_grid_step_cm = float(
        payload.get("translation_grid_step_cm", DEFAULT_TRANSLATION_GRID_STEP_CM)
    )
    if translation_grid_step_cm <= 0:
        raise ValueError("translation_grid_step_cm must be > 0")
    multi_basin = bool(payload.get("multi_basin_elite", DEFAULT_MULTI_BASIN_ELITE))
    anchor_pairs = _anchor_pairs(
        golden_pts,
        live_pts,
        pixel_size,
        g_ch,
        l_ch,
        payload.get("golden_chargers_cm"),
        payload.get("live_chargers_cm"),
    )
    g_anchor, l_anchor = anchor_pairs[0]
    # Particle search field may be wider than the reported-confidence sigma.
    search_sigma = float(lf_sigma)
    if use_lf and no_live_dock:
        scale = float(
            payload.get(
                "search_sigma_scale_no_dock", DEFAULT_SEARCH_SIGMA_SCALE_NO_DOCK
            )
        )
        if scale > 1.0:
            search_sigma = float(lf_sigma) * scale
    if use_lf:
        sampled = _sample_points(live_pts, _SEARCH_SAMPLE_STEP)
        if len(sampled) > MAX_GOLDEN_POINTS:
            stride = int(math.ceil(len(sampled) / float(MAX_GOLDEN_POINTS)))
            sampled = sampled[::stride]
        field, origin_x, origin_y = _build_likelihood_field(
            golden_pts, sigma_px=search_sigma, falloff_power=lf_falloff
        )
    else:
        sampled = _sample_points(golden_pts, _SEARCH_SAMPLE_STEP)
        if len(sampled) > MAX_GOLDEN_POINTS:
            stride = int(math.ceil(len(sampled) / float(MAX_GOLDEN_POINTS)))
            sampled = sampled[::stride]
        margin_px = int(math.ceil(search_window_cm / pixel_size)) + 8
        occ_u8, origin_x, origin_y = _build_occ(live_pts, margin_px)
        field = occ_u8.astype(np.float32)
    gx = np.asarray([p[0] * pixel_size for p in sampled], dtype=np.float32)
    gy = np.asarray([p[1] * pixel_size for p in sampled], dtype=np.float32)
    if field.shape[0] > MAX_GRID_SIDE or field.shape[1] > MAX_GRID_SIDE:
        raise ValueError(
            "score grid too large ({}x{}, max side {})".format(
                field.shape[1], field.shape[0], MAX_GRID_SIDE
            )
        )

    rng = np.random.RandomState(None if seed is None else int(seed))
    dx, dy, th = _init_particles(
        rng,
        n_particles,
        g_anchor,
        l_anchor,
        search_window_cm,
        cardinal_bias,
        cardinal_noise,
        anchor_pairs=anchor_pairs,
        golden_pts=golden_pts,
        pixel_size=pixel_size,
        live_robot_cm=live_robot_cm,
        translation_grid_step_cm=translation_grid_step_cm,
    )
    # NaN = needs scoring. First round: all unknown unless warm scores reused.
    cached_scores = np.full(n_particles, np.nan, dtype=np.float32)
    if warm_start and isinstance(raw_init_poses, (list, tuple)):
        seeded = 0
        for item in raw_init_poses:
            if seeded >= n_particles:
                break
            if not isinstance(item, dict):
                continue
            try:
                dx[seeded] = float(item["dx_cm"])
                dy[seeded] = float(item["dy_cm"])
                th[seeded] = float(item["theta_rad"])
            except (KeyError, TypeError, ValueError):
                continue
            if init_scores_valid:
                try:
                    cached_scores[seeded] = float(
                        item.get("score", item.get("confidence"))
                    )
                except (TypeError, ValueError):
                    cached_scores[seeded] = np.nan
            seeded += 1
        if seeded == 0:
            warm_start = False

    # Init histogram for F27-G06 / diagnostics. Count φ within 15° of a wall
    # cardinal so intentional ±10/±15 init rings still count as "around" 0/90/…
    init_near_cardinal = 0
    for t in th:
        deg = math.degrees(float(t))
        if any(_angle_diff_deg(deg, c) <= 15.0 for c in WALL_ALIGN_INIT_DEG):
            init_near_cardinal += 1
    init_cardinal_fraction = init_near_cardinal / float(max(1, n_particles))

    history = []
    backend = "cpu"
    device = None
    n_cur = n_particles
    best_dx = best_dy = best_th = 0.0
    best_score = -1.0
    last_dx, last_dy, last_th = dx, dy, th
    last_scores = np.full(n_particles, np.nan, dtype=np.float32)
    early_stopped = False

    for round_i in range(max_rounds):
        scores = cached_scores
        if scores.shape[0] != n_cur:
            scores = np.full(n_cur, np.nan, dtype=np.float32)
        need = ~np.isfinite(scores)
        n_new = int(np.count_nonzero(need))
        n_cached = int(n_cur - n_new)
        if n_new > 0:
            sub_scores, backend, device = _score_particles(
                gx,
                gy,
                field,
                origin_x,
                origin_y,
                pixel_size,
                dx[need],
                dy[need],
                th[need],
                force_cpu,
                use_lf,
            )
            scores = scores.astype(np.float32, copy=True)
            scores[need] = sub_scores
        elif backend is None:
            backend = "cpu"

        best_i = int(np.argmax(scores))
        best_dx = float(dx[best_i])
        best_dy = float(dy[best_i])
        best_th = float(th[best_i])
        best_score = float(scores[best_i])
        # Keep last population for multi-basin champion pick after the loop.
        last_dx, last_dy, last_th, last_scores = dx, dy, th, scores

        history.append(
            {
                "round": round_i + 1,
                "n": int(n_cur),
                "best_score": best_score,
                "dx_cm": best_dx,
                "dy_cm": best_dy,
                "theta_rad": best_th,
                "theta_deg": math.degrees(best_th),
                "scored_new": n_new,
                "scored_cached": n_cached,
            }
        )

        # Elite = top fraction (optionally balanced across cardinal basins).
        elite_n = max(1, int(math.ceil(n_cur * elite_fraction)))
        if multi_basin:
            dx_e, dy_e, th_e, sc_e = _elite_multi_basin(
                dx, dy, th, scores, elite_n
            )
        else:
            order = np.argsort(-scores)
            elite_idx = order[:elite_n]
            dx_e = dx[elite_idx].copy()
            dy_e = dy[elite_idx].copy()
            th_e = th[elite_idx].copy()
            sc_e = scores[elite_idx].copy()

        # Merge close duplicates (worse of a close pair dropped).
        dx_e, dy_e, th_e, sc_e = _merge_close(
            dx_e, dy_e, th_e, sc_e, merge_xy, merge_phi
        )
        elite_mean = float(np.mean(sc_e)) if sc_e.size else 0.0
        sdx, sdy, sdeg = _elite_stats(dx_e, dy_e, th_e)
        n_next = _n_target(
            n_cur, n_min, sdx, sdy, sdeg, merge_xy, merge_phi, elite_mean
        )

        # Stop when at floor and elite is tight + strong.
        if (
            n_next <= n_min
            and n_cur <= n_min
            and elite_mean >= 0.7
            and sdx < 2.0 * merge_xy
            and sdeg < 2.0 * merge_phi
        ):
            n_cur = n_next
            break

        # F44 warm early-stop: after ≥2 rounds, high confidence + tight elite.
        if (
            warm_start
            and (round_i + 1) >= early_stop_min_rounds
            and best_score >= early_stop_confidence
            and sdx < 2.0 * merge_xy
            and sdeg < 2.0 * merge_phi
        ):
            early_stopped = True
            n_cur = n_next
            break

        dx, dy, th, cached_scores = _resample_near(
            rng,
            dx_e,
            dy_e,
            th_e,
            sc_e,
            n_next,
            search_window_cm,
            merge_xy,
            merge_phi,
            cardinal_bias,
            cardinal_noise,
            g_anchor,
            l_anchor,
            anchor_pairs=anchor_pairs,
            golden_pts=golden_pts,
            pixel_size=pixel_size,
            live_robot_cm=live_robot_cm,
            translation_grid_step_cm=translation_grid_step_cm,
        )
        n_cur = n_next

        if best_score >= 0.995 and n_cur <= n_min:
            break

    apply_gate = bool(payload.get("live_visibility_gate", True))
    # Search uses lf_falloff (steeper near-wall). Reported confidence stays on
    # power=1.0 so absolute thresholds (~0.70) remain comparable across rolls.
    conf_falloff = float(payload.get("lf_conf_falloff_power", 1.0))
    if conf_falloff <= 0:
        raise ValueError("lf_conf_falloff_power must be > 0")
    conf_kwargs = dict(
        sample_step=_SEARCH_SAMPLE_STEP,
        sigma_px=lf_sigma,
        falloff_power=conf_falloff,
        score_mode=score_mode,
        live_floor_pts=live_floor_pts,
        golden_floor_pts=golden_floor_pts,
        apply_visibility_gate=apply_gate,
    )

    # Multi-basin champion: best wall particle per angle basin. Basins are
    # cardinals plus the ±10/±15° rings so Flur ~165° is not swallowed by the
    # false 180° attractor in the same cardinal bucket.
    if multi_basin and live_floor_pts and golden_floor_pts:
        from engine import WALL_CONF_WEIGHT, FLOOR_CONF_WEIGHT, _floor_agreement

        basin_centers = _init_theta_set_deg(core_only=True)
        champions = []
        for basin in basin_centers:
            best_i = None
            best_s = -1.0
            for i in range(int(last_dx.shape[0])):
                if _nearest_basin_deg(
                    math.degrees(float(last_th[i])), basin_centers
                ) != basin:
                    continue
                s = float(last_scores[i])
                if s > best_s:
                    best_s = s
                    best_i = i
            if best_i is None:
                continue
            cdx = float(last_dx[best_i])
            cdy = float(last_dy[best_i])
            cth = float(last_th[best_i])
            conf_c, _, _ = _match_confidence(
                golden_pts,
                live_pts,
                pixel_size,
                cdx,
                cdy,
                cth,
                **conf_kwargs
            )
            floor = _floor_agreement(
                live_floor_pts,
                golden_floor_pts,
                golden_pts,
                pixel_size,
                cdx,
                cdy,
                cth,
                sample_step=6,
            )
            blend = (
                WALL_CONF_WEIGHT * best_s + FLOOR_CONF_WEIGHT * float(floor)
            )
            # (wall_s, conf, blend, pose…) — wall first for stable sort.
            champions.append(
                (best_s, float(conf_c), float(blend), cdx, cdy, cth)
            )
        if champions:
            wall_margin = float(
                payload.get("wall_champion_margin", DEFAULT_WALL_CHAMPION_MARGIN)
            )
            gate_eps = float(
                payload.get("gate_collapse_eps", DEFAULT_GATE_COLLAPSE_EPS)
            )
            by_wall = sorted(
                champions, key=lambda c: (c[0], c[1]), reverse=True
            )
            wall_s0, _conf0, _blend0, wdx, wdy, wth = by_wall[0]
            max_conf = max(c[1] for c in champions)
            pick_dx, pick_dy, pick_th, pick_wall = wdx, wdy, wth, wall_s0
            if max_conf < gate_eps:
                # Gate dead → keep wall Top1 (fixes conf=0 scramble on partials).
                pass
            elif no_live_dock:
                # Gate alive: confidence may prefer the true basin when raw
                # wall-LF likes a false Flur cardinal (legacy no-dock path).
                by_conf = sorted(
                    champions, key=lambda c: (c[1], c[0]), reverse=True
                )
                cs, _cc, _cb, cdx, cdy, cth = by_conf[0]
                pick_dx, pick_dy, pick_th, pick_wall = cdx, cdy, cth, cs
            else:
                blend_gate = float(
                    payload.get(
                        "multi_basin_blend_gate", DEFAULT_MULTI_BASIN_BLEND_GATE
                    )
                )
                by_blend = sorted(
                    champions, key=lambda c: (c[2], c[0]), reverse=True
                )
                bs, _bc, bb, bdx, bdy, bth = by_blend[0]
                # Overturn wall Top1 only with clearly better wall-LF.
                if bb >= blend_gate and bs + 1e-9 >= wall_s0 + wall_margin:
                    pick_dx, pick_dy, pick_th, pick_wall = bdx, bdy, bth, bs
            best_dx, best_dy, best_th, best_score = (
                pick_dx,
                pick_dy,
                pick_th,
                pick_wall,
            )

    if refine:
        coarse_conf, _, _ = _match_confidence(
            golden_pts,
            live_pts,
            pixel_size,
            best_dx,
            best_dy,
            best_th,
            **conf_kwargs
        )
        rdx, rdy, rth = refine_icp(
            golden_pts, live_pts, best_dx, best_dy, best_th, pixel_size
        )
        refined_conf, _, _ = _match_confidence(
            golden_pts,
            live_pts,
            pixel_size,
            rdx,
            rdy,
            rth,
            **conf_kwargs
        )
        if refined_conf + 1e-9 >= coarse_conf:
            best_dx, best_dy, best_th = rdx, rdy, rth

        # Local polish: batch wall-LF scores on a small grid around the champion.
        # Without a live dock, widen XY+φ so we can leave a near-miss cardinal.
        default_polish_xy = (
            DEFAULT_POLISH_XY_NO_DOCK if no_live_dock else 20.0
        )
        default_polish_step = (
            DEFAULT_POLISH_STEP_NO_DOCK if no_live_dock else 5.0
        )
        polish_xy = float(payload.get("polish_xy_cm", default_polish_xy))
        polish_step = float(payload.get("polish_step_cm", default_polish_step))
        default_polish_deg = (
            DEFAULT_POLISH_DEG_NO_DOCK if no_live_dock else 1.0
        )
        default_polish_deg_step = (
            DEFAULT_POLISH_DEG_STEP_NO_DOCK if no_live_dock else 0.5
        )
        polish_deg = float(payload.get("polish_deg", default_polish_deg))
        polish_deg_step = float(
            payload.get("polish_deg_step", default_polish_deg_step)
        )
        polish_regress = float(
            payload.get("polish_wall_regress", DEFAULT_POLISH_WALL_REGRESS)
        )
        if polish_xy > 0 and polish_step > 0 and use_lf:
            base_dx, base_dy, base_th = best_dx, best_dy, best_th
            # Wall-LF at the unpolished champion (reject polish that drifts away).
            pre_wall_arr, _, _ = _score_particles(
                gx,
                gy,
                field,
                origin_x,
                origin_y,
                pixel_size,
                np.asarray([base_dx], dtype=np.float32),
                np.asarray([base_dy], dtype=np.float32),
                np.asarray([base_th], dtype=np.float32),
                force_cpu,
                use_lf,
            )
            pre_wall = float(pre_wall_arr[0])
            cand_dx = []
            cand_dy = []
            cand_th = []
            n_xy = int(polish_xy // polish_step)
            deg_offsets = [0.0]
            if polish_deg > 0 and polish_deg_step > 0:
                n_deg = int(polish_deg // polish_deg_step)
                for i in range(1, n_deg + 1):
                    deg_offsets.extend(
                        [i * polish_deg_step, -i * polish_deg_step]
                    )
            for ideg in deg_offsets:
                th = base_th + math.radians(ideg)
                for ix in range(-n_xy, n_xy + 1):
                    for iy in range(-n_xy, n_xy + 1):
                        cand_dx.append(base_dx + ix * polish_step)
                        cand_dy.append(base_dy + iy * polish_step)
                        cand_th.append(th)
            cdx_a = np.asarray(cand_dx, dtype=np.float32)
            cdy_a = np.asarray(cand_dy, dtype=np.float32)
            cth_a = np.asarray(cand_th, dtype=np.float32)
            wall_scores, _, _ = _score_particles(
                gx,
                gy,
                field,
                origin_x,
                origin_y,
                pixel_size,
                cdx_a,
                cdy_a,
                cth_a,
                force_cpu,
                use_lf,
            )
            best_i = int(np.argmax(wall_scores))
            polish_wall = float(wall_scores[best_i])
            if polish_wall + 1e-9 >= pre_wall - polish_regress:
                best_dx = float(cdx_a[best_i])
                best_dy = float(cdy_a[best_i])
                best_th = float(cth_a[best_i])
                best_score = polish_wall
            else:
                # Polish drifted into a worse wall basin — keep champion pose.
                best_dx, best_dy, best_th = base_dx, base_dy, base_th
                best_score = pre_wall

    conf_kwargs["sample_step"] = 2
    conf, forward, backward = _match_confidence(
        golden_pts,
        live_pts,
        pixel_size,
        best_dx,
        best_dy,
        best_th,
        **conf_kwargs
    )
    # Top-K elites for Addon warm-start (F44); fall back to champion alone.
    elites = []
    try:
        order = np.argsort(-last_scores)
        k = min(int(elite_response_k), int(order.shape[0]))
        for idx in order[:k]:
            sc = float(last_scores[idx])
            if not np.isfinite(sc):
                continue
            elites.append(
                {
                    "dx_cm": float(last_dx[idx]),
                    "dy_cm": float(last_dy[idx]),
                    "theta_rad": float(last_th[idx]),
                    "score": sc,
                }
            )
    except Exception:  # noqa: BLE001 — never fail the match on elite export
        elites = []
    if not elites:
        elites = [
            {
                "dx_cm": float(best_dx),
                "dy_cm": float(best_dy),
                "theta_rad": float(best_th),
                "score": float(best_score),
            }
        ]
    elapsed_ms = (time.time() - t0) * 1000.0
    return {
        "dx_cm": best_dx,
        "dy_cm": best_dy,
        "theta_rad": best_th,
        "theta_deg": math.degrees(best_th),
        "confidence": max(0.0, min(1.0, float(conf))),
        "forward_overlap": float(forward),
        "backward_overlap": float(backward),
        "backend": backend,
        "device": device,
        "mode": "particle",
        "score_mode": score_mode,
        "lf_sigma_px": float(lf_sigma) if use_lf else None,
        "lf_falloff_power": float(lf_falloff) if use_lf else None,
        "rounds": len(history),
        "n_initial": int(n_particles),
        "n_final": int(n_cur),
        "init_cardinal_fraction": round(init_cardinal_fraction, 4),
        "history": history,
        "elapsed_ms": round(elapsed_ms, 2),
        "golden_points_scored": int(gx.shape[0]),
        "live_wall_count": len(live_pts),
        # Actual GPU/CPU score calls (cached elite poses are not re-scored).
        "candidates_evaluated": int(
            sum(int(h.get("scored_new", h["n"])) for h in history)
        ),
        "elites": elites,
        "warm_start": bool(warm_start),
        "early_stopped": bool(early_stopped),
    }
