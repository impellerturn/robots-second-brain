# -*- coding: utf-8 -*-
"""Scan-match: parallel candidate scoring (CUDA Kepler CC 3.0) + CPU ICP refine.

Python 3.5 compatible. CUDA context is created lazily in the worker thread.

Score modes (env ``MAPMATCH_SCORE_MODE`` or payload ``score_mode``):
  - ``hard``: binary wall hits.
  - ``likelihood`` / ``lf``: Olson field; live samples on smeared golden
    (tunable via ``MAPMATCH_LF_SIGMA_PX``, default 1.0).

Reported confidence is **live→golden** (how well live walls sit on golden).
A minimum live-visibility gate blocks tiny scribbles from unlocking Overlay.
"""
from __future__ import print_function, division

import logging
import math
import os
import threading
import time

import numpy as np

LOG = logging.getLogger("mapmatch.engine")

DEFAULT_SEARCH_WINDOW_CM = 250.0
DEFAULT_SEARCH_STEP_CM = 25.0
DEFAULT_THETA_WINDOW_DEG = 10.0
DEFAULT_THETA_STEP_DEG = 0.3
# Valetudo/V1 snaps maps to walls → hot rotations are multiples of 90°.
WALL_ALIGN_CARDINALS_DEG = (0.0, 90.0, -90.0, 180.0)
_SEARCH_SAMPLE_STEP = 4
DEFAULT_ICP_ITERATIONS = 8
DEFAULT_ICP_MAX_ASSOC_CM = 50.0
DEFAULT_ICP_SAMPLE_STEP = 3
DEFAULT_ICP_MIN_PAIRS = 24
MAX_GRID_SIDE = 2048
MAX_CANDIDATES = 80000
MAX_GOLDEN_POINTS = 50000
# Olson likelihood field σ in pixels (tighter smear → fewer sloppy matches).
DEFAULT_LF_SIGMA_PX = 1.0
# Raise Gaussian to this power for a steeper near-wall falloff (σ stays 1.0).
DEFAULT_LF_FALLOFF_POWER = 1.25
# Final confidence blend when floors are present.
# Wall priority for pose choice lives in the multi-basin picker / search falloff.
WALL_CONF_WEIGHT = 0.50
FLOOR_CONF_WEIGHT = 0.50
# Live readiness gate before live→golden confidence may be non-zero.
MIN_LIVE_EXTENT_CM = 500.0
MIN_LIVE_WALL_LENGTH_CM = 1200.0
_NEIGHBORS_4 = ((1, 0), (-1, 0), (0, 1), (0, -1))


def resolve_score_mode(payload=None):
    """Return 'hard' or 'likelihood' from payload, else env, else hard."""
    raw = None
    if isinstance(payload, dict):
        if "score_mode" in payload:
            raw = payload.get("score_mode")
        elif "scoreMode" in payload:
            raw = payload.get("scoreMode")
    if raw is None or raw == "":
        raw = os.environ.get("MAPMATCH_SCORE_MODE", "hard")
    mode = str(raw).strip().lower()
    if mode in ("likelihood", "lf", "olson", "soft"):
        return "likelihood"
    return "hard"


def resolve_lf_sigma_px(payload=None):
    raw = None
    if isinstance(payload, dict):
        if "lf_sigma_px" in payload:
            raw = payload.get("lf_sigma_px")
        elif "lfSigmaPx" in payload:
            raw = payload.get("lfSigmaPx")
    if raw is None or raw == "":
        raw = os.environ.get("MAPMATCH_LF_SIGMA_PX", str(DEFAULT_LF_SIGMA_PX))
    sigma = float(raw)
    if sigma <= 0:
        raise ValueError("lf_sigma_px must be > 0")
    return sigma


def resolve_lf_falloff_power(payload=None):
    """Steeper-than-Gaussian near-wall falloff; 1.0 = plain Gaussian."""
    raw = None
    if isinstance(payload, dict):
        if "lf_falloff_power" in payload:
            raw = payload.get("lf_falloff_power")
        elif "lfFalloffPower" in payload:
            raw = payload.get("lfFalloffPower")
    if raw is None or raw == "":
        raw = os.environ.get(
            "MAPMATCH_LF_FALLOFF_POWER", str(DEFAULT_LF_FALLOFF_POWER)
        )
    power = float(raw)
    if power <= 0:
        raise ValueError("lf_falloff_power must be > 0")
    return power


def _normalize_deg(deg):
    return (float(deg) + 180.0) % 360.0 - 180.0


def _theta_candidates_deg(theta_window_deg, theta_step_deg, bases_deg):
    seen = set()
    out = []
    for base in bases_deg:
        for off in _theta_offsets(theta_window_deg, theta_step_deg):
            key = round(_normalize_deg(base + off), 6)
            if key in seen:
                continue
            seen.add(key)
            out.append(key)
    return out


def _theta_offsets(theta_window_deg, theta_step_deg):
    offs = [0.0]
    if theta_window_deg <= 0 or theta_step_deg <= 0:
        return offs
    n_th = int(theta_window_deg / theta_step_deg)
    for i in range(1, n_th + 1):
        deg = i * theta_step_deg
        if deg > theta_window_deg + 1e-9:
            break
        offs.extend([deg, -deg])
    return offs

_CUDA_KERNEL = r"""
extern "C" {

/* Score source points on a float likelihood field (Olson CSM). */
__global__ void score_candidates(
    const float *gx,
    const float *gy,
    int n_pts,
    const float *field,
    int grid_w,
    int grid_h,
    int origin_x,
    int origin_y,
    float pixel_size,
    const float *cand_cos,
    const float *cand_sin,
    const float *cand_dx,
    const float *cand_dy,
    int n_cand,
    float *score_out,
    int *total_out)
{
    int cid = blockDim.x * blockIdx.x + threadIdx.x;
    if (cid >= n_cand) return;

    float cos_t = cand_cos[cid];
    float sin_t = cand_sin[cid];
    float dx = cand_dx[cid];
    float dy = cand_dy[cid];
    float acc = 0.0f;
    int total = 0;
    int i;
    for (i = 0; i < n_pts; ++i) {
        float lx = cos_t * gx[i] - sin_t * gy[i] + dx;
        float ly = sin_t * gx[i] + cos_t * gy[i] + dy;
        int px = (int)floorf(lx / pixel_size + 0.5f);
        int py = (int)floorf(ly / pixel_size + 0.5f);
        int cx = px - origin_x;
        int cy = py - origin_y;
        total += 1;
        if (cx >= 0 && cy >= 0 && cx < grid_w && cy < grid_h) {
            acc += field[cy * grid_w + cx];
        }
    }
    score_out[cid] = (total > 0) ? (acc / (float)total) : 0.0f;
    total_out[cid] = total;
}

}
"""


class _CudaScorer(object):
    """Owns a thread-local CUDA context for candidate scoring."""

    def __init__(self):
        self._lock = threading.Lock()
        self._ready = False
        self._ok = False
        self.device_name = None
        self._cuda = None
        self._ctx = None
        self._k_score = None

    def ensure(self):
        if self._ready:
            return self._ok
        with self._lock:
            if self._ready:
                return self._ok
            try:
                import pycuda.driver as cuda
                from pycuda.compiler import SourceModule

                cuda.init()
                dev = cuda.Device(0)
                self.device_name = dev.name()
                self._ctx = dev.make_context()
                self._cuda = cuda
                mod = SourceModule(_CUDA_KERNEL)
                self._k_score = mod.get_function("score_candidates")
                self._ok = True
                LOG.info("CUDA match scorer ready: %s", self.device_name)
            except Exception as exc:
                LOG.warning("CUDA unavailable (%s) — CPU scoring", exc)
                self._ok = False
                self.device_name = None
                if self._ctx is not None:
                    try:
                        self._ctx.pop()
                    except Exception:
                        pass
                    self._ctx = None
            self._ready = True
            return self._ok

    def score(self, gx, gy, field, origin_x, origin_y, pixel_size, cand_cos, cand_sin, cand_dx, cand_dy):
        """Return float scores array length n_cand (mean field lookup).

        Context is created once, then pushed/popped per call so ThreadingHTTPServer
        worker threads can share the same Kepler device context.
        """
        if not self.ensure():
            raise RuntimeError("CUDA not ready")
        cuda = self._cuda
        field = np.ascontiguousarray(field, dtype=np.float32)
        self._ctx.push()
        try:
            n_pts = int(gx.shape[0])
            n_cand = int(cand_cos.shape[0])
            grid_h, grid_w = field.shape

            d_gx = cuda.mem_alloc(gx.nbytes)
            d_gy = cuda.mem_alloc(gy.nbytes)
            d_field = cuda.mem_alloc(field.nbytes)
            d_cos = cuda.mem_alloc(cand_cos.nbytes)
            d_sin = cuda.mem_alloc(cand_sin.nbytes)
            d_dx = cuda.mem_alloc(cand_dx.nbytes)
            d_dy = cuda.mem_alloc(cand_dy.nbytes)
            d_score = cuda.mem_alloc(n_cand * 4)
            d_tot = cuda.mem_alloc(n_cand * 4)
            try:
                cuda.memcpy_htod(d_gx, gx)
                cuda.memcpy_htod(d_gy, gy)
                cuda.memcpy_htod(d_field, field)
                cuda.memcpy_htod(d_cos, cand_cos)
                cuda.memcpy_htod(d_sin, cand_sin)
                cuda.memcpy_htod(d_dx, cand_dx)
                cuda.memcpy_htod(d_dy, cand_dy)
                block = (256, 1, 1)
                grid = ((n_cand + 255) // 256, 1)
                self._k_score(
                    d_gx,
                    d_gy,
                    np.int32(n_pts),
                    d_field,
                    np.int32(grid_w),
                    np.int32(grid_h),
                    np.int32(origin_x),
                    np.int32(origin_y),
                    np.float32(pixel_size),
                    d_cos,
                    d_sin,
                    d_dx,
                    d_dy,
                    np.int32(n_cand),
                    d_score,
                    d_tot,
                    block=block,
                    grid=grid,
                )
                scores = np.empty(n_cand, dtype=np.float32)
                cuda.memcpy_dtoh(scores, d_score)
            finally:
                for buf in (d_gx, d_gy, d_field, d_cos, d_sin, d_dx, d_dy, d_score, d_tot):
                    try:
                        buf.free()
                    except Exception:
                        pass
            return scores
        finally:
            try:
                self._ctx.pop()
            except Exception:
                pass


_SCORER = _CudaScorer()


def health_info():
    ok = _SCORER.ensure()
    try:
        sigma = resolve_lf_sigma_px()
    except Exception:
        sigma = DEFAULT_LF_SIGMA_PX
    try:
        falloff = resolve_lf_falloff_power()
    except Exception:
        falloff = DEFAULT_LF_FALLOFF_POWER
    return {
        "ok": True,
        "cuda_ok": bool(ok),
        "device": _SCORER.device_name,
        "backend_preferred": "cuda" if ok else "cpu",
        "service": "map-matcher-gpu",
        "score_mode": resolve_score_mode(),
        "lf_sigma_px": float(sigma),
        "lf_falloff_power": float(falloff),
        "port": int(os.environ.get("MAPMATCH_PORT", "8090")),
    }


def _as_points(raw):
    if not isinstance(raw, list):
        raise ValueError("walls must be a list of [x,y]")
    out = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            raise ValueError("wall point must be [x,y]")
        out.append((int(item[0]), int(item[1])))
    return out


def _parse_charger(value):
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        raise ValueError("charger_cm must be [x, y]")
    return float(value[0]), float(value[1])


def _parse_chargers(value):
    """Accept a list of [x,y] docks, a single [x,y], or None."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)) and value and not isinstance(value[0], (list, tuple)):
        one = _parse_charger(value)
        return [one] if one is not None else []
    out = []
    for item in value:
        ch = _parse_charger(item)
        if ch is not None:
            out.append(ch)
    return out


def _bbox_extent_cm(pts, pixel_size):
    if not pts:
        return 0.0, 0.0
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (max(xs) - min(xs)) * float(pixel_size), (max(ys) - min(ys)) * float(
        pixel_size
    )


def _live_floor_closed(floor_pts, wall_pts):
    """True when no floor cell borders unknown (neither floor nor wall)."""
    if not floor_pts:
        return False
    floor = set(floor_pts)
    wall = set(wall_pts or [])
    for x, y in floor:
        for dx, dy in _NEIGHBORS_4:
            n = (x + dx, y + dy)
            if n not in floor and n not in wall:
                return False
    return True


def live_visibility_ok(live_wall_pts, pixel_size, live_floor_pts=None):
    """Gate: closed live area OR ≥5×5 m extent with ≥12 m walls."""
    if not live_wall_pts:
        return False
    wall_len = len(live_wall_pts) * float(pixel_size)
    extent_pts = live_floor_pts if live_floor_pts else live_wall_pts
    ext_x, ext_y = _bbox_extent_cm(extent_pts, pixel_size)
    size_ok = (
        ext_x + 1e-6 >= MIN_LIVE_EXTENT_CM
        and ext_y + 1e-6 >= MIN_LIVE_EXTENT_CM
        and wall_len + 1e-6 >= MIN_LIVE_WALL_LENGTH_CM
    )
    closed_ok = _live_floor_closed(live_floor_pts or [], live_wall_pts)
    return bool(closed_ok or size_ok)


def _anchor_centers(golden_pts, live_pts, pixel_size, g_charger, l_charger):
    """Legacy single-pair anchor (first dock or bbox centre)."""
    pairs = _anchor_pairs(golden_pts, live_pts, pixel_size, g_charger, l_charger, None, None)
    return pairs[0]


def _map_centroid_cm(pts, pixel_size):
    """Axis-aligned bbox centre of wall (or floor) pixels, in cm."""
    if not pts:
        return (0.0, 0.0)
    gs = np.asarray(pts, dtype=np.float64)
    cx = 0.5 * (gs[:, 0].min() + gs[:, 0].max()) * float(pixel_size)
    cy = 0.5 * (gs[:, 1].min() + gs[:, 1].max()) * float(pixel_size)
    return (float(cx), float(cy))


def _anchor_pairs(
    golden_pts,
    live_pts,
    pixel_size,
    g_charger=None,
    l_charger=None,
    g_chargers=None,
    l_chargers=None,
):
    """All (golden_dock, live_dock) pairs for particle seeding.

    Dock×dock only when **both** sides have at least one dock. Pairing a golden
    dock with a live map centroid (or vice versa) seeds translations kilometres
    from the true pose on partial scans — fall back to centroid×centroid then.
    """
    g_list = list(_parse_chargers(g_chargers))
    l_list = list(_parse_chargers(l_chargers))
    one_g = _parse_charger(g_charger)
    one_l = _parse_charger(l_charger)
    if one_g is not None and one_g not in g_list:
        g_list.insert(0, one_g)
    if one_l is not None and one_l not in l_list:
        l_list.insert(0, one_l)
    if g_list and l_list:
        return [(g, l) for g in g_list for l in l_list]
    if not golden_pts or not live_pts:
        return [((0.0, 0.0), (0.0, 0.0))]
    return [
        (
            _map_centroid_cm(golden_pts, pixel_size),
            _map_centroid_cm(live_pts, pixel_size),
        )
    ]


def _build_likelihood_field(
    wall_pts,
    sigma_px=DEFAULT_LF_SIGMA_PX,
    falloff_power=DEFAULT_LF_FALLOFF_POWER,
):
    """Gaussian likelihood field around walls (one-off smear / distance transform).

    ``falloff_power`` > 1 steepens the near-wall decay without widening σ:
    ``field = exp(-d²/(2σ²)) ** power``.
    """
    if not wall_pts:
        raise ValueError("walls empty")
    sigma = float(sigma_px)
    if sigma <= 0:
        raise ValueError("sigma_px must be > 0")
    power = float(falloff_power)
    if power <= 0:
        raise ValueError("falloff_power must be > 0")
    margin = max(1, int(math.ceil(3.0 * sigma)))
    xs = [p[0] for p in wall_pts]
    ys = [p[1] for p in wall_pts]
    min_x = min(xs) - margin
    max_x = max(xs) + margin
    min_y = min(ys) - margin
    max_y = max(ys) + margin
    w = max_x - min_x + 1
    h = max_y - min_y + 1
    if w > MAX_GRID_SIDE or h > MAX_GRID_SIDE:
        raise ValueError(
            "likelihood field too large ({}x{}, max side {})".format(w, h, MAX_GRID_SIDE)
        )
    # Binary mask then EDT via scipy if present, else chamfer BFS.
    mask = np.ones((h, w), dtype=np.uint8)
    for x, y in wall_pts:
        mask[y - min_y, x - min_x] = 0
    try:
        from scipy.ndimage import distance_transform_edt

        dist = distance_transform_edt(mask).astype(np.float64)
    except Exception:
        dist = np.full((h, w), margin + 1, dtype=np.float64)
        from collections import deque

        q = deque()
        for x, y in wall_pts:
            iy = y - min_y
            ix = x - min_x
            dist[iy, ix] = 0.0
            q.append((ix, iy))
        while q:
            cx, cy = q.popleft()
            cd = dist[cy, cx]
            nd = cd + 1.0
            if nd > margin:
                continue
            for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                if nx < 0 or ny < 0 or nx >= w or ny >= h:
                    continue
                if nd < dist[ny, nx]:
                    dist[ny, nx] = nd
                    q.append((nx, ny))
    inv = 1.0 / (2.0 * sigma * sigma)
    field = np.exp(-(dist * dist) * inv).astype(np.float32)
    if abs(power - 1.0) > 1e-9:
        # Peak on the wall stays 1; neighbors drop faster.
        field = np.power(field, power, dtype=np.float32)
    field[dist > margin] = 0.0
    return field, min_x, min_y


# Back-compat alias used by older call sites / tests.
def _build_occ(live_pts, margin_px):
    """Binary occupancy (legacy); prefer _build_likelihood_field."""
    if not live_pts:
        raise ValueError("live_walls empty")
    xs = [p[0] for p in live_pts]
    ys = [p[1] for p in live_pts]
    min_x = min(xs) - margin_px
    max_x = max(xs) + margin_px
    min_y = min(ys) - margin_px
    max_y = max(ys) + margin_px
    w = max_x - min_x + 1
    h = max_y - min_y + 1
    if w > MAX_GRID_SIDE or h > MAX_GRID_SIDE:
        raise ValueError(
            "occupancy grid too large ({}x{}, max side {})".format(w, h, MAX_GRID_SIDE)
        )
    occ = np.zeros((h, w), dtype=np.uint8)
    for x, y in live_pts:
        occ[y - min_y, x - min_x] = 1
    return occ, min_x, min_y


def _sample_points(pts, step):
    if step <= 1:
        return pts
    return [p for i, p in enumerate(pts) if i % step == 0]


def _invert_rigid(dx, dy, theta):
    """Invert golden→live rigid into live→golden (cos/sin/dx/dy)."""
    cos_i = math.cos(-theta)
    sin_i = math.sin(-theta)
    t_dx = -(cos_i * dx - sin_i * dy)
    t_dy = -(sin_i * dx + cos_i * dy)
    return cos_i, sin_i, t_dx, t_dy


def _invert_candidate_arrays(cand_cos, cand_sin, cand_dx, cand_dy):
    """Vectorized invert of golden→live candidates for live→golden field scoring."""
    # cos(-θ)=cos, sin(-θ)=-sin; t' = -R(-θ) @ t
    inv_cos = cand_cos
    inv_sin = -cand_sin
    inv_dx = -(cand_cos * cand_dx + cand_sin * cand_dy)
    inv_dy = cand_sin * cand_dx - cand_cos * cand_dy
    return (
        inv_cos.astype(np.float32, copy=False),
        inv_sin.astype(np.float32, copy=False),
        inv_dx.astype(np.float32, copy=False),
        inv_dy.astype(np.float32, copy=False),
    )


def _score_points_on_field(pts, field, origin_x, origin_y, pixel_size, dx, dy, theta, sample_step=2):
    if not pts:
        return 0.0
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    grid_h, grid_w = field.shape
    total = 0.0
    n = 0
    step = max(1, int(sample_step))
    for index, (x, y) in enumerate(pts):
        if index % step:
            continue
        gx = x * pixel_size
        gy = y * pixel_size
        lx = cos_t * gx - sin_t * gy + dx
        ly = sin_t * gx + cos_t * gy + dy
        px = int(round(lx / pixel_size))
        py = int(round(ly / pixel_size))
        cx = px - origin_x
        cy = py - origin_y
        if 0 <= cx < grid_w and 0 <= cy < grid_h:
            total += float(field[cy, cx])
        n += 1
    return total / float(n) if n else 0.0


def _wall_overlap_score(src_pts, dst_set, pixel_size, dx, dy, theta, sample_step=2):
    """Hard hit fraction: transformed src pixels that land on dst wall set."""
    if not src_pts or not dst_set:
        return 0.0
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    hits = 0
    total = 0
    step = max(1, int(sample_step))
    for index, (x, y) in enumerate(src_pts):
        if index % step:
            continue
        gx = x * pixel_size
        gy = y * pixel_size
        lx = cos_t * gx - sin_t * gy + dx
        ly = sin_t * gx + cos_t * gy + dy
        px = int(round(lx / pixel_size))
        py = int(round(ly / pixel_size))
        total += 1
        if (px, py) in dst_set:
            hits += 1
    return hits / float(total) if total else 0.0


def _floor_agreement(
    live_floor_pts,
    golden_floor_pts,
    golden_wall_pts,
    pixel_size,
    dx,
    dy,
    theta,
    sample_step=4,
):
    """Fraction of live-floor samples that land on golden floor (not in a wall).

    Partial maps get credit for free-space consistency without punishing
    unexplored golden regions. Returns 1.0 when floors are unavailable so
    wall-only scoring stays unchanged. Live→golden matches MapTransform.invert_cm.
    """
    if not live_floor_pts or not golden_floor_pts:
        return 1.0
    g_floor = set(golden_floor_pts)
    g_wall = set(golden_wall_pts or [])
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    ps = float(pixel_size)
    step = max(1, int(sample_step))
    ok = 0
    total = 0
    for i, (x, y) in enumerate(live_floor_pts):
        if i % step != 0:
            continue
        total += 1
        lx = x * ps
        ly = y * ps
        x0 = lx - dx
        y0 = ly - dy
        gx = cos_t * x0 + sin_t * y0
        gy = -sin_t * x0 + cos_t * y0
        px = int(round(gx / ps))
        py = int(round(gy / ps))
        if (px, py) in g_wall:
            continue
        if (px, py) in g_floor:
            ok += 1
            continue
        if (
            (px + 1, py) in g_floor
            or (px - 1, py) in g_floor
            or (px, py + 1) in g_floor
            or (px, py - 1) in g_floor
        ):
            ok += 1
    if total == 0:
        return 1.0
    return float(ok) / float(total)


def _match_confidence(
    golden_pts,
    live_pts,
    pixel_size,
    dx,
    dy,
    theta,
    sample_step=2,
    sigma_px=None,
    falloff_power=None,
    score_mode=None,
    live_floor_pts=None,
    golden_floor_pts=None,
    apply_visibility_gate=True,
):
    """Confidence = live→golden wall likelihood (optionally blended with floor).

    Returns ``(confidence, forward_overlap, backward_overlap)`` where
    ``backward`` is live walls on the golden field (the primary score) and
    ``forward`` is golden walls on the live field (diagnostic only).

    When both floor layers are present, confidence blends wall LF with floor
    agreement. Incomplete live maps keep an honest score (no hard-zero gate).
    """
    if not golden_pts or not live_pts:
        return 0.0, 0.0, 0.0
    mode = score_mode or resolve_score_mode()
    if mode != "likelihood":
        live_set = set(live_pts)
        golden_set = set(golden_pts)
        forward = _wall_overlap_score(
            golden_pts, live_set, pixel_size, dx, dy, theta, sample_step=sample_step
        )
        _c, _s, inv_dx, inv_dy = _invert_rigid(dx, dy, theta)
        backward = _wall_overlap_score(
            live_pts,
            golden_set,
            pixel_size,
            inv_dx,
            inv_dy,
            -theta,
            sample_step=sample_step,
        )
    else:
        if sigma_px is None:
            sigma_px = DEFAULT_LF_SIGMA_PX
        if falloff_power is None:
            falloff_power = DEFAULT_LF_FALLOFF_POWER
        g_field, gox, goy = _build_likelihood_field(
            golden_pts, sigma_px=sigma_px, falloff_power=falloff_power
        )
        l_field, lox, loy = _build_likelihood_field(
            live_pts, sigma_px=sigma_px, falloff_power=falloff_power
        )
        _cos_i, _sin_i, inv_dx, inv_dy = _invert_rigid(dx, dy, theta)
        backward = _score_points_on_field(
            live_pts,
            g_field,
            gox,
            goy,
            pixel_size,
            inv_dx,
            inv_dy,
            -theta,
            sample_step=sample_step,
        )
        forward = _score_points_on_field(
            golden_pts,
            l_field,
            lox,
            loy,
            pixel_size,
            dx,
            dy,
            theta,
            sample_step=sample_step,
        )
    # No hard-zero visibility gate (partial / no-dock maps must keep a usable
    # score). Tiny scribbles are only softly down-weighted by wall length so
    # five lucky pixels cannot claim ~100% confidence.
    _ = apply_visibility_gate  # API compat; no longer zeros conf
    wall_score = float(backward)
    floor_score = _floor_agreement(
        live_floor_pts,
        golden_floor_pts,
        golden_pts,
        pixel_size,
        dx,
        dy,
        theta,
        sample_step=max(2, int(sample_step)),
    )
    if live_floor_pts and golden_floor_pts:
        confidence = (
            WALL_CONF_WEIGHT * wall_score + FLOOR_CONF_WEIGHT * float(floor_score)
        )
    else:
        confidence = wall_score
    wall_len_cm = float(len(live_pts)) * float(pixel_size)
    readiness = min(1.0, wall_len_cm / float(MIN_LIVE_WALL_LENGTH_CM))
    readiness = max(0.15, float(readiness))
    confidence = float(confidence) * readiness
    return float(confidence), float(forward), float(backward)


def _build_wall_grid(pixels):
    grid = {}
    for x, y in pixels:
        grid.setdefault((x, y), []).append((x, y))
    return grid


def _nearest_wall_px(grid, x, y, max_dist_px):
    best = None
    best_d2 = max_dist_px * max_dist_px + 1
    for dy in range(-max_dist_px, max_dist_px + 1):
        for dx in range(-max_dist_px, max_dist_px + 1):
            cell = grid.get((x + dx, y + dy))
            if not cell:
                continue
            for px, py in cell:
                d2 = (px - x) * (px - x) + (py - y) * (py - y)
                if d2 < best_d2:
                    best_d2 = d2
                    best = (px, py)
    if best is None or best_d2 > max_dist_px * max_dist_px:
        return None
    return best


def _rigid_from_correspondences(src_cm, dst_cm):
    n = len(src_cm)
    if n < 2 or n != len(dst_cm):
        return None
    sx = sum(p[0] for p in src_cm) / float(n)
    sy = sum(p[1] for p in src_cm) / float(n)
    dx = sum(p[0] for p in dst_cm) / float(n)
    dy = sum(p[1] for p in dst_cm) / float(n)
    h00 = h01 = h10 = h11 = 0.0
    for (x, y), (u, v) in zip(src_cm, dst_cm):
        cx, cy = x - sx, y - sy
        cu, cv = u - dx, v - dy
        h00 += cx * cu
        h01 += cx * cv
        h10 += cy * cu
        h11 += cy * cv
    theta = math.atan2(h01 - h10, h00 + h11)
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    t_dx = dx - (cos_t * sx - sin_t * sy)
    t_dy = dy - (sin_t * sx + cos_t * sy)
    return t_dx, t_dy, theta


def _icp_mean_residual(golden_pts, live_grid, pixel_size, dx, dy, theta, sample_step, max_assoc_cm):
    max_dist_px = max(1, int(math.ceil(max_assoc_cm / pixel_size)))
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    total = 0.0
    pairs = 0
    for index, (x, y) in enumerate(golden_pts):
        if index % sample_step:
            continue
        gx = x * pixel_size
        gy = y * pixel_size
        lx = cos_t * gx - sin_t * gy + dx
        ly = sin_t * gx + cos_t * gy + dy
        nearest = _nearest_wall_px(
            live_grid,
            int(round(lx / pixel_size)),
            int(round(ly / pixel_size)),
            max_dist_px,
        )
        if nearest is None:
            continue
        nx = nearest[0] * pixel_size
        ny = nearest[1] * pixel_size
        total += math.hypot(lx - nx, ly - ny)
        pairs += 1
    if pairs == 0:
        return float("inf"), 0
    return total / float(pairs), pairs


def refine_icp(golden_pts, live_pts, dx, dy, theta, pixel_size):
    if not golden_pts or not live_pts:
        return dx, dy, theta
    max_dist_px = max(1, int(math.ceil(DEFAULT_ICP_MAX_ASSOC_CM / pixel_size)))
    grid = _build_wall_grid(live_pts)
    cur_dx, cur_dy, cur_th = dx, dy, theta
    best_res, _ = _icp_mean_residual(
        golden_pts,
        grid,
        pixel_size,
        cur_dx,
        cur_dy,
        cur_th,
        DEFAULT_ICP_SAMPLE_STEP,
        DEFAULT_ICP_MAX_ASSOC_CM,
    )
    for _ in range(DEFAULT_ICP_ITERATIONS):
        cos_t = math.cos(cur_th)
        sin_t = math.sin(cur_th)
        src = []
        dst = []
        for index, (x, y) in enumerate(golden_pts):
            if index % DEFAULT_ICP_SAMPLE_STEP:
                continue
            gx = x * pixel_size
            gy = y * pixel_size
            lx = cos_t * gx - sin_t * gy + cur_dx
            ly = sin_t * gx + cos_t * gy + cur_dy
            nearest = _nearest_wall_px(
                grid,
                int(round(lx / pixel_size)),
                int(round(ly / pixel_size)),
                max_dist_px,
            )
            if nearest is None:
                continue
            src.append((gx, gy))
            dst.append((nearest[0] * pixel_size, nearest[1] * pixel_size))
        if len(src) < DEFAULT_ICP_MIN_PAIRS:
            break
        rigid = _rigid_from_correspondences(src, dst)
        if rigid is None:
            break
        ndx, ndy, nth = rigid
        residual, pairs = _icp_mean_residual(
            golden_pts,
            grid,
            pixel_size,
            ndx,
            ndy,
            nth,
            DEFAULT_ICP_SAMPLE_STEP,
            DEFAULT_ICP_MAX_ASSOC_CM,
        )
        if pairs < DEFAULT_ICP_MIN_PAIRS:
            break
        if residual + 1e-6 >= best_res:
            break
        best_res = residual
        cur_dx, cur_dy, cur_th = ndx, ndy, nth
    return cur_dx, cur_dy, cur_th


def _score_cpu(gx, gy, field, origin_x, origin_y, pixel_size, cand_cos, cand_sin, cand_dx, cand_dy):
    n_cand = cand_cos.shape[0]
    n_pts = gx.shape[0]
    grid_h, grid_w = field.shape
    scores = np.zeros(n_cand, dtype=np.float32)
    for cid in range(n_cand):
        cos_t = float(cand_cos[cid])
        sin_t = float(cand_sin[cid])
        dx = float(cand_dx[cid])
        dy = float(cand_dy[cid])
        acc = 0.0
        total = 0
        for i in range(n_pts):
            lx = cos_t * gx[i] - sin_t * gy[i] + dx
            ly = sin_t * gx[i] + cos_t * gy[i] + dy
            px = int(round(lx / pixel_size))
            py = int(round(ly / pixel_size))
            cx = px - origin_x
            cy = py - origin_y
            total += 1
            if 0 <= cx < grid_w and 0 <= cy < grid_h:
                acc += float(field[cy, cx])
        if total:
            scores[cid] = acc / float(total)
    return scores


def match_walls(payload):
    """Score transform golden→live from wall pixel lists + optional chargers."""
    t0 = time.time()
    if not isinstance(payload, dict):
        raise ValueError("body must be object")

    pixel_size = float(payload.get("pixel_size") or payload.get("pixelSize") or 0)
    if pixel_size <= 0:
        raise ValueError("pixel_size must be > 0")

    # Optional dual pixel sizes for validation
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
    search_step_cm = float(payload.get("search_step_cm", DEFAULT_SEARCH_STEP_CM))
    theta_window_deg = float(payload.get("theta_window_deg", DEFAULT_THETA_WINDOW_DEG))
    theta_step_deg = float(payload.get("theta_step_deg", DEFAULT_THETA_STEP_DEG))
    refine = bool(payload.get("refine", True))
    force_cpu = bool(payload.get("force_cpu", False))
    score_mode = resolve_score_mode(payload)
    lf_sigma = resolve_lf_sigma_px(payload)
    lf_falloff = resolve_lf_falloff_power(payload)

    if search_window_cm < 0:
        raise ValueError("search_window_cm must be >= 0")
    if search_step_cm <= 0:
        raise ValueError("search_step_cm must be > 0")
    if theta_window_deg < 0:
        raise ValueError("theta_window_deg must be >= 0")
    if theta_step_deg <= 0:
        raise ValueError("theta_step_deg must be > 0")

    g_ch = payload.get("golden_charger_cm")
    l_ch = payload.get("live_charger_cm")
    live_floor_pts = _as_points(payload.get("live_floor") or [])
    golden_floor_pts = _as_points(payload.get("golden_floor") or [])
    g_anchor, l_anchor = _anchor_centers(golden_pts, live_pts, pixel_size, g_ch, l_ch)
    wall_align = bool(payload.get("wall_align", True))

    offsets = [0.0]
    if search_window_cm > 0:
        n = int(search_window_cm // search_step_cm)
        for i in range(1, n + 1):
            offsets.extend([i * search_step_cm, -i * search_step_cm])

    use_lf = score_mode == "likelihood"
    if use_lf:
        # Live wall samples on once-smeared golden likelihood field.
        sampled = _sample_points(live_pts, _SEARCH_SAMPLE_STEP)
        if len(sampled) > MAX_GOLDEN_POINTS:
            stride = int(math.ceil(len(sampled) / float(MAX_GOLDEN_POINTS)))
            sampled = sampled[::stride]
        field, origin_x, origin_y = _build_likelihood_field(
            golden_pts, sigma_px=lf_sigma, falloff_power=lf_falloff
        )
    else:
        # Classic: golden wall samples against binary live occupancy.
        sampled = _sample_points(golden_pts, _SEARCH_SAMPLE_STEP)
        if len(sampled) > MAX_GOLDEN_POINTS:
            stride = int(math.ceil(len(sampled) / float(MAX_GOLDEN_POINTS)))
            sampled = sampled[::stride]
        margin_px = int(math.ceil(search_window_cm / pixel_size)) + 4
        occ_u8, origin_x, origin_y = _build_occ(live_pts, margin_px)
        field = occ_u8.astype(np.float32)
    gx = np.asarray([p[0] * pixel_size for p in sampled], dtype=np.float32)
    gy = np.asarray([p[1] * pixel_size for p in sampled], dtype=np.float32)

    def _build_candidates(theta_degs):
        n_cand = len(theta_degs) * len(offsets) * len(offsets)
        if n_cand > MAX_CANDIDATES:
            raise ValueError(
                "too many candidates ({}, max {}) — widen step / shrink window".format(
                    n_cand, MAX_CANDIDATES
                )
            )
        cand_cos = np.empty(n_cand, dtype=np.float32)
        cand_sin = np.empty(n_cand, dtype=np.float32)
        cand_dx = np.empty(n_cand, dtype=np.float32)
        cand_dy = np.empty(n_cand, dtype=np.float32)
        cand_theta = np.empty(n_cand, dtype=np.float32)
        idx = 0
        for deg in theta_degs:
            theta = math.radians(deg)
            cos_t = math.cos(theta)
            sin_t = math.sin(theta)
            rgx = cos_t * g_anchor[0] - sin_t * g_anchor[1]
            rgy = sin_t * g_anchor[0] + cos_t * g_anchor[1]
            base_dx = l_anchor[0] - rgx
            base_dy = l_anchor[1] - rgy
            for odx in offsets:
                for ody in offsets:
                    cand_cos[idx] = cos_t
                    cand_sin[idx] = sin_t
                    cand_dx[idx] = base_dx + odx
                    cand_dy[idx] = base_dy + ody
                    cand_theta[idx] = theta
                    idx += 1
        return cand_cos, cand_sin, cand_dx, cand_dy, cand_theta, n_cand

    def _score_batch(cand_cos, cand_sin, cand_dx, cand_dy):
        sc_cos, sc_sin, sc_dx, sc_dy = cand_cos, cand_sin, cand_dx, cand_dy
        if use_lf:
            # Invert golden→live so live points land on golden field.
            sc_cos, sc_sin, sc_dx, sc_dy = _invert_candidate_arrays(
                cand_cos, cand_sin, cand_dx, cand_dy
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
                LOG.warning("CUDA score failed (%s) — CPU", exc)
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

    # Phase 1: wall-align cardinals only.
    bases = WALL_ALIGN_CARDINALS_DEG if wall_align else (0.0,)
    phase1_degs = _theta_candidates_deg(0.0, theta_step_deg, bases)
    c_cos, c_sin, c_dx, c_dy, c_th, n1 = _build_candidates(phase1_degs)
    scores, backend, device = _score_batch(c_cos, c_sin, c_dx, c_dy)
    best_i = int(np.argmax(scores))
    best_dx = float(c_dx[best_i])
    best_dy = float(c_dy[best_i])
    best_th = float(c_th[best_i])
    best_score = float(scores[best_i])
    candidates_evaluated = int(n1)

    # Phase 2: fine ±window around winning cardinal.
    if best_score < 0.995 and theta_window_deg > 0:
        win_deg = _normalize_deg(math.degrees(best_th))
        centre = min(bases, key=lambda c: abs(_normalize_deg(win_deg - c)))
        phase2_degs = _theta_candidates_deg(
            theta_window_deg, theta_step_deg, (centre,)
        )
        c_cos, c_sin, c_dx, c_dy, c_th, n2 = _build_candidates(phase2_degs)
        scores2, backend2, device2 = _score_batch(c_cos, c_sin, c_dx, c_dy)
        if backend2 == "cuda":
            backend, device = backend2, device2
        best_i2 = int(np.argmax(scores2))
        if float(scores2[best_i2]) >= best_score:
            best_dx = float(c_dx[best_i2])
            best_dy = float(c_dy[best_i2])
            best_th = float(c_th[best_i2])
            best_score = float(scores2[best_i2])
        candidates_evaluated += int(n2)

    apply_gate = bool(payload.get("live_visibility_gate", True))
    conf_kw = dict(
        sigma_px=lf_sigma,
        falloff_power=lf_falloff,
        score_mode=score_mode,
        live_floor_pts=live_floor_pts,
        golden_floor_pts=golden_floor_pts,
        apply_visibility_gate=apply_gate,
    )
    if refine:
        coarse_conf, _, _ = _match_confidence(
            golden_pts,
            live_pts,
            pixel_size,
            best_dx,
            best_dy,
            best_th,
            sample_step=_SEARCH_SAMPLE_STEP,
            **conf_kw
        )
        rdx, rdy, rth = refine_icp(golden_pts, live_pts, best_dx, best_dy, best_th, pixel_size)
        refined_conf, _, _ = _match_confidence(
            golden_pts,
            live_pts,
            pixel_size,
            rdx,
            rdy,
            rth,
            sample_step=_SEARCH_SAMPLE_STEP,
            **conf_kw
        )
        if refined_conf + 1e-9 >= coarse_conf:
            best_dx, best_dy, best_th = rdx, rdy, rth

    conf, forward, backward = _match_confidence(
        golden_pts,
        live_pts,
        pixel_size,
        best_dx,
        best_dy,
        best_th,
        sample_step=2,
        **conf_kw
    )
    elapsed_ms = (time.time() - t0) * 1000.0
    return {
        "dx_cm": best_dx,
        "dy_cm": best_dy,
        "theta_rad": best_th,
        "theta_deg": math.degrees(best_th),
        "confidence": max(0.0, min(1.0, float(conf))),
        "forward_overlap": float(forward),
        "backward_overlap": float(backward),
        "candidates_evaluated": int(candidates_evaluated),
        "elapsed_ms": round(elapsed_ms, 2),
        "backend": backend,
        "device": device,
        "score_mode": score_mode,
        "lf_sigma_px": float(lf_sigma) if use_lf else None,
        "golden_points_scored": int(gx.shape[0]),
        "live_wall_count": len(live_pts),
    }
