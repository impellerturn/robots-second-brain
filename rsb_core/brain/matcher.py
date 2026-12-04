"""Map registration against a golden Valetudo map."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Callable

from rsb_core.brain.map_io import ValetudoMap
from rsb_core.brain.transform import MapTransform

# Optional injectable hook for tests (F04-S22).
WallOverlapHook = Callable[[ValetudoMap, ValetudoMap, MapTransform], float]
_wall_overlap_hook: WallOverlapHook | None = None

# Search window for dx/dy around the charger/bbox anchor (cm).
# ±2.5 m covers typical Valetudo session drift; coarser step keeps rematch cheap.
DEFAULT_SEARCH_WINDOW_CM = 250.0
DEFAULT_SEARCH_STEP_CM = 25.0
# Fine rotation window around each wall-align cardinal (degrees).
# Valetudo/V1 maps snap to walls → hot hypotheses are multiples of 90°.
DEFAULT_THETA_WINDOW_DEG = 10.0
DEFAULT_THETA_STEP_DEG = 0.3
WALL_ALIGN_CARDINALS_DEG = (0.0, 90.0, -90.0, 180.0)
# Coarser sampling while sweeping candidates; final score is recomputed finely.
_SEARCH_SAMPLE_STEP = 4

# ICP-light defaults (point-to-nearest-wall refine after the coarse grid).
DEFAULT_ICP_ITERATIONS = 8
DEFAULT_ICP_MAX_ASSOC_CM = 50.0
DEFAULT_ICP_SAMPLE_STEP = 3
DEFAULT_ICP_MIN_PAIRS = 24

# Olson-style likelihood field: smear golden walls once with a Gaussian kernel.
# σ≈1.0 px (~5 cm at pixelSize 5). Golden field is cached; final confidence is
# live→golden. Tiny scribbles are softly down-weighted by wall length (never
# hard-zeroed for partial / no-dock maps).
DEFAULT_LF_SIGMA_PX = 1.0
MIN_LIVE_EXTENT_CM = 500.0
MIN_LIVE_WALL_LENGTH_CM = 1200.0
MIN_CONF_READINESS = 0.15
_LF_CACHE_MAX = 8
_lf_cache: dict[tuple, "LikelihoodField"] = {}
_NEIGHBORS_4 = ((1, 0), (-1, 0), (0, 1), (0, -1))


@dataclass(frozen=True)
class LikelihoodField:
    """Precomputed soft occupancy: value = exp(-d² / (2σ²)) from nearest wall."""

    origin_x: int
    origin_y: int
    width: int
    height: int
    sigma_px: float
    values: tuple[float, ...]

    def lookup(self, x: int, y: int) -> float:
        ix = x - self.origin_x
        iy = y - self.origin_y
        if ix < 0 or iy < 0 or ix >= self.width or iy >= self.height:
            return 0.0
        return self.values[iy * self.width + ix]


def set_wall_overlap_hook(hook: WallOverlapHook | None) -> None:
    """Replace or clear the wall-overlap scorer (tests only)."""
    global _wall_overlap_hook
    _wall_overlap_hook = hook


def _wall_fingerprint(
    pixels: list[tuple[int, int]], sigma_px: float
) -> tuple:
    if not pixels:
        return (0, round(sigma_px, 4))
    mid = pixels[len(pixels) // 2]
    return (
        len(pixels),
        pixels[0],
        mid,
        pixels[-1],
        pixels[min(17, len(pixels) - 1)],
        round(float(sigma_px), 4),
    )


def build_likelihood_field(
    wall_pixels: list[tuple[int, int]],
    *,
    sigma_px: float = DEFAULT_LF_SIGMA_PX,
) -> LikelihoodField | None:
    """One-off distance-transform field around wall pixels (kernel smear)."""
    if not wall_pixels or sigma_px <= 0:
        return None
    margin = max(1, int(math.ceil(3.0 * sigma_px)))
    xs = [p[0] for p in wall_pixels]
    ys = [p[1] for p in wall_pixels]
    min_x = min(xs) - margin
    max_x = max(xs) + margin
    min_y = min(ys) - margin
    max_y = max(ys) + margin
    width = max_x - min_x + 1
    height = max_y - min_y + 1
    if width <= 0 or height <= 0:
        return None

    inf = width + height + 1
    dist = [inf] * (width * height)
    q: deque[tuple[int, int]] = deque()
    for x, y in wall_pixels:
        ix = x - min_x
        iy = y - min_y
        idx = iy * width + ix
        if dist[idx] != 0:
            dist[idx] = 0
            q.append((ix, iy))

    # 4-connected BFS ≈ chamfer distance; enough under a few-pixel σ.
    while q:
        cx, cy = q.popleft()
        cd = dist[cy * width + cx]
        nd = cd + 1
        if nd > margin:
            continue
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if nx < 0 or ny < 0 or nx >= width or ny >= height:
                continue
            nidx = ny * width + nx
            if nd < dist[nidx]:
                dist[nidx] = nd
                q.append((nx, ny))

    inv_two_sigma2 = 1.0 / (2.0 * sigma_px * sigma_px)
    values = [
        0.0 if d >= inf else math.exp(-(d * d) * inv_two_sigma2) for d in dist
    ]
    return LikelihoodField(
        origin_x=min_x,
        origin_y=min_y,
        width=width,
        height=height,
        sigma_px=float(sigma_px),
        values=tuple(values),
    )


def likelihood_field_for(
    mapping: ValetudoMap,
    *,
    sigma_px: float = DEFAULT_LF_SIGMA_PX,
) -> LikelihoodField | None:
    """Cached field for a map's walls (golden stays hot across rematches)."""
    wall = mapping.wall
    if wall is None or not wall.pixels:
        return None
    key = _wall_fingerprint(wall.pixels, sigma_px)
    cached = _lf_cache.get(key)
    if cached is not None:
        return cached
    field = build_likelihood_field(wall.pixels, sigma_px=sigma_px)
    if field is None:
        return None
    if len(_lf_cache) >= _LF_CACHE_MAX:
        _lf_cache.pop(next(iter(_lf_cache)))
    _lf_cache[key] = field
    return field


def _invert_transform(transform: MapTransform) -> MapTransform:
    """MapTransform golden→live → live→golden (same rigid convention)."""
    cos_t = math.cos(-transform.theta_rad)
    sin_t = math.sin(-transform.theta_rad)
    t_dx = -(cos_t * transform.dx_cm - sin_t * transform.dy_cm)
    t_dy = -(sin_t * transform.dx_cm + cos_t * transform.dy_cm)
    return MapTransform(
        dx_cm=t_dx,
        dy_cm=t_dy,
        theta_rad=-transform.theta_rad,
        confidence=0.0,
    )


def score_points_on_field(
    pixels: list[tuple[int, int]],
    transform: MapTransform,
    field: LikelihoodField,
    *,
    pixel_size: float,
    sample_step: int = 2,
) -> float:
    """Mean field value of ``pixels`` after rigid ``transform`` into field frame."""
    if not pixels:
        return 0.0
    step = max(1, int(sample_step))
    cos_t = math.cos(transform.theta_rad)
    sin_t = math.sin(transform.theta_rad)
    total = 0.0
    n = 0
    ps = float(pixel_size)
    for index, (x, y) in enumerate(pixels):
        if index % step:
            continue
        sx_cm = x * ps
        sy_cm = y * ps
        dx_cm = cos_t * sx_cm - sin_t * sy_cm + transform.dx_cm
        dy_cm = sin_t * sx_cm + cos_t * sy_cm + transform.dy_cm
        total += field.lookup(int(round(dx_cm / ps)), int(round(dy_cm / ps)))
        n += 1
    return total / n if n else 0.0


def likelihood_field_score(
    golden: ValetudoMap,
    live: ValetudoMap,
    transform: MapTransform,
    *,
    sample_step: int = 2,
    sigma_px: float = DEFAULT_LF_SIGMA_PX,
    golden_field: LikelihoodField | None = None,
) -> float:
    """Score live walls on the (cached) golden likelihood field."""
    if not live.wall or not live.wall.pixels:
        return 0.0
    field = golden_field or likelihood_field_for(golden, sigma_px=sigma_px)
    if field is None:
        return 0.0
    return score_points_on_field(
        live.wall.pixels,
        _invert_transform(transform),
        field,
        pixel_size=golden.pixel_size,
        sample_step=sample_step,
    )


def wall_overlap_score(
    golden: ValetudoMap,
    live: ValetudoMap,
    transform: MapTransform,
    *,
    sample_step: int = 2,
) -> float:
    """Candidate score: live walls on precomputed golden likelihood field.

    Hook (tests) still overrides. Exact hard hits are no longer the search metric;
    soft field values tolerate ~1 px Valetudo drift (Olson CSM).
    """
    if _wall_overlap_hook is not None:
        return float(_wall_overlap_hook(golden, live, transform))
    return likelihood_field_score(
        golden, live, transform, sample_step=sample_step
    )


def live_visibility_ok(live: ValetudoMap) -> bool:
    """True when live is a closed area or ≥5×5 m with ≥12 m walls."""
    if not live.wall or not live.wall.pixels:
        return False
    ps = float(live.pixel_size)
    wall_len = len(live.wall.pixels) * ps
    floor_pts = live.floor.pixels if live.floor else []
    extent_pts = floor_pts or live.wall.pixels
    xs = [p[0] for p in extent_pts]
    ys = [p[1] for p in extent_pts]
    ext_x = (max(xs) - min(xs)) * ps
    ext_y = (max(ys) - min(ys)) * ps
    size_ok = (
        ext_x + 1e-6 >= MIN_LIVE_EXTENT_CM
        and ext_y + 1e-6 >= MIN_LIVE_EXTENT_CM
        and wall_len + 1e-6 >= MIN_LIVE_WALL_LENGTH_CM
    )
    closed_ok = False
    if floor_pts:
        floor = set(floor_pts)
        wall = set(live.wall.pixels)
        closed_ok = True
        for x, y in floor:
            for dx, dy in _NEIGHBORS_4:
                n = (x + dx, y + dy)
                if n not in floor and n not in wall:
                    closed_ok = False
                    break
            if not closed_ok:
                break
    return bool(closed_ok or size_ok)


def match_confidence(
    golden: ValetudoMap,
    live: ValetudoMap,
    transform: MapTransform,
    *,
    sample_step: int = 2,
    sigma_px: float = DEFAULT_LF_SIGMA_PX,
) -> float:
    """Live→golden likelihood-field confidence in [0, 1].

    Golden walls are smeared once into a Gaussian field; live wall samples are
    transformed into that frame and averaged. If every live wall lands well on
    golden, the score approaches 100 %. Incomplete / no-dock live maps keep an
    honest score (no hard-zero visibility gate).
    """
    if _wall_overlap_hook is not None:
        return float(_wall_overlap_hook(golden, live, transform))
    if not golden.wall or not live.wall:
        return 0.0

    golden_field = likelihood_field_for(golden, sigma_px=sigma_px)
    if golden_field is None:
        return 0.0

    raw = score_points_on_field(
        live.wall.pixels,
        _invert_transform(transform),
        golden_field,
        pixel_size=golden.pixel_size,
        sample_step=sample_step,
    )
    wall_len_cm = float(len(live.wall.pixels)) * float(live.pixel_size)
    readiness = min(1.0, wall_len_cm / float(MIN_LIVE_WALL_LENGTH_CM))
    readiness = max(MIN_CONF_READINESS, float(readiness))
    return float(raw) * readiness


def _anchor_centers_cm(
    golden: ValetudoMap, live: ValetudoMap
) -> tuple[tuple[float, float], tuple[float, float]]:
    g_ch = golden.charger_cm
    l_ch = live.charger_cm
    if g_ch is not None and l_ch is not None:
        return g_ch, l_ch
    g = golden.bbox_px()
    live_box = live.bbox_px()
    ps = golden.pixel_size
    gcx = (g[0] + g[2]) / 2 * ps
    gcy = (g[1] + g[3]) / 2 * ps
    lcx = (live_box[0] + live_box[2]) / 2 * ps
    lcy = (live_box[1] + live_box[3]) / 2 * ps
    return (gcx, gcy), (lcx, lcy)


def _anchor_delta_cm(golden: ValetudoMap, live: ValetudoMap) -> tuple[float, float]:
    g_ch, l_ch = _anchor_centers_cm(golden, live)
    return l_ch[0] - g_ch[0], l_ch[1] - g_ch[1]


def _anchor_delta_for_theta(
    golden: ValetudoMap, live: ValetudoMap, theta_rad: float
) -> tuple[float, float]:
    """dx,dy so the golden anchor rotates onto the live anchor at ``theta_rad``."""
    g_ch, l_ch = _anchor_centers_cm(golden, live)
    cos_t = math.cos(theta_rad)
    sin_t = math.sin(theta_rad)
    rgx = cos_t * g_ch[0] - sin_t * g_ch[1]
    rgy = sin_t * g_ch[0] + cos_t * g_ch[1]
    return l_ch[0] - rgx, l_ch[1] - rgy


def _build_wall_grid(
    pixels: list[tuple[int, int]],
) -> dict[tuple[int, int], list[tuple[int, int]]]:
    """Bucket live wall pixels by integer cell for local nearest-neighbour search."""
    grid: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for x, y in pixels:
        grid.setdefault((x, y), []).append((x, y))
    return grid


def _nearest_wall_px(
    grid: dict[tuple[int, int], list[tuple[int, int]]],
    x: int,
    y: int,
    *,
    max_dist_px: int,
) -> tuple[int, int] | None:
    """Exact nearest live wall pixel within ``max_dist_px`` (Chebyshev cell walk)."""
    best: tuple[int, int] | None = None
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


def _rigid_from_correspondences(
    src_cm: list[tuple[float, float]],
    dst_cm: list[tuple[float, float]],
) -> MapTransform | None:
    """Least-squares rigid 2D map src→dst (Kabsch/Umeyama for planar points)."""
    n = len(src_cm)
    if n < 2 or n != len(dst_cm):
        return None
    sx = sum(p[0] for p in src_cm) / n
    sy = sum(p[1] for p in src_cm) / n
    dx = sum(p[0] for p in dst_cm) / n
    dy = sum(p[1] for p in dst_cm) / n

    # Cross-covariance H = Σ (src - mean_src)(dst - mean_dst)^T
    h00 = h01 = h10 = h11 = 0.0
    for (x, y), (u, v) in zip(src_cm, dst_cm, strict=True):
        cx, cy = x - sx, y - sy
        cu, cv = u - dx, v - dy
        h00 += cx * cu
        h01 += cx * cv
        h10 += cy * cu
        h11 += cy * cv

    # θ = atan2(H01 - H10, H00 + H11) for 2D rotation maximizing Trace(R H)
    theta = math.atan2(h01 - h10, h00 + h11)
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    # t = mean_dst - R @ mean_src
    t_dx = dx - (cos_t * sx - sin_t * sy)
    t_dy = dy - (sin_t * sx + cos_t * sy)
    return MapTransform(dx_cm=t_dx, dy_cm=t_dy, theta_rad=theta, confidence=0.0)


def _icp_mean_residual_cm(
    golden: ValetudoMap,
    live: ValetudoMap,
    transform: MapTransform,
    *,
    sample_step: int,
    max_assoc_cm: float,
) -> tuple[float, int]:
    """Mean association distance (cm) and pair count under ``transform``."""
    if not golden.wall or not live.wall:
        return float("inf"), 0
    ps = float(golden.pixel_size)
    max_dist_px = max(1, int(math.ceil(max_assoc_cm / ps)))
    grid = _build_wall_grid(live.wall.pixels)
    cos_t = math.cos(transform.theta_rad)
    sin_t = math.sin(transform.theta_rad)
    total = 0.0
    pairs = 0
    for index, (x, y) in enumerate(golden.wall.pixels):
        if index % sample_step:
            continue
        gx_cm = x * ps
        gy_cm = y * ps
        lx_cm = cos_t * gx_cm - sin_t * gy_cm + transform.dx_cm
        ly_cm = sin_t * gx_cm + cos_t * gy_cm + transform.dy_cm
        nearest = _nearest_wall_px(
            grid,
            int(round(lx_cm / ps)),
            int(round(ly_cm / ps)),
            max_dist_px=max_dist_px,
        )
        if nearest is None:
            continue
        nx_cm = nearest[0] * ps
        ny_cm = nearest[1] * ps
        total += math.hypot(lx_cm - nx_cm, ly_cm - ny_cm)
        pairs += 1
    if pairs == 0:
        return float("inf"), 0
    return total / pairs, pairs


def refine_transform_icp(
    golden: ValetudoMap,
    live: ValetudoMap,
    initial: MapTransform,
    *,
    iterations: int = DEFAULT_ICP_ITERATIONS,
    max_assoc_cm: float = DEFAULT_ICP_MAX_ASSOC_CM,
    sample_step: int = DEFAULT_ICP_SAMPLE_STEP,
    min_pairs: int = DEFAULT_ICP_MIN_PAIRS,
) -> MapTransform:
    """Point-to-nearest-wall ICP refine; returns ``initial`` if associations are thin."""
    if not golden.wall or not live.wall:
        return initial
    if golden.pixel_size != live.pixel_size:
        return initial

    ps = float(golden.pixel_size)
    max_dist_px = max(1, int(math.ceil(max_assoc_cm / ps)))
    grid = _build_wall_grid(live.wall.pixels)
    current = initial
    best_residual, _ = _icp_mean_residual_cm(
        golden,
        live,
        current,
        sample_step=sample_step,
        max_assoc_cm=max_assoc_cm,
    )

    for _ in range(max(0, iterations)):
        cos_t = math.cos(current.theta_rad)
        sin_t = math.sin(current.theta_rad)
        src: list[tuple[float, float]] = []
        dst: list[tuple[float, float]] = []
        for index, (x, y) in enumerate(golden.wall.pixels):
            if index % sample_step:
                continue
            gx_cm = x * ps
            gy_cm = y * ps
            lx_cm = cos_t * gx_cm - sin_t * gy_cm + current.dx_cm
            ly_cm = sin_t * gx_cm + cos_t * gy_cm + current.dy_cm
            nearest = _nearest_wall_px(
                grid,
                int(round(lx_cm / ps)),
                int(round(ly_cm / ps)),
                max_dist_px=max_dist_px,
            )
            if nearest is None:
                continue
            src.append((gx_cm, gy_cm))
            dst.append((nearest[0] * ps, nearest[1] * ps))

        if len(src) < min_pairs:
            break

        candidate = _rigid_from_correspondences(src, dst)
        if candidate is None:
            break

        residual, pairs = _icp_mean_residual_cm(
            golden,
            live,
            candidate,
            sample_step=sample_step,
            max_assoc_cm=max_assoc_cm,
        )
        if pairs < min_pairs:
            break
        # Accept only strict improvement; otherwise stop (avoid jitter).
        if residual + 1e-6 >= best_residual:
            break
        best_residual = residual
        current = candidate

    return current


def _normalize_deg(deg: float) -> float:
    """Map degrees into (-180, 180]."""
    return (float(deg) + 180.0) % 360.0 - 180.0


def theta_candidates_rad(
    theta_window_deg: float,
    theta_step_deg: float,
    *,
    wall_align: bool = True,
    bases_deg: tuple[float, ...] | None = None,
) -> list[float]:
    """Rotation hypotheses: wall-align cardinals, then ±window at step.

    Robots that snap maps to walls (Valetudo/V1) rarely need arbitrary angles —
    multiples of 90° are the hot set; the fine window catches dock residual.
    """
    if bases_deg is None:
        bases_deg = WALL_ALIGN_CARDINALS_DEG if wall_align else (0.0,)
    seen: set[float] = set()
    out: list[float] = []

    def add_deg(deg: float) -> None:
        key = round(_normalize_deg(deg), 6)
        if key in seen:
            return
        seen.add(key)
        out.append(math.radians(key))

    for base in bases_deg:
        add_deg(base)
        if theta_window_deg <= 0 or theta_step_deg <= 0:
            continue
        n_th = int(theta_window_deg / theta_step_deg)
        for i in range(1, n_th + 1):
            off = i * theta_step_deg
            if off > theta_window_deg + 1e-9:
                break
            add_deg(base + off)
            add_deg(base - off)
    return out


def match_maps(
    golden: ValetudoMap,
    live: ValetudoMap,
    *,
    search_window_cm: float = DEFAULT_SEARCH_WINDOW_CM,
    search_step_cm: float = DEFAULT_SEARCH_STEP_CM,
    theta_window_deg: float = DEFAULT_THETA_WINDOW_DEG,
    theta_step_deg: float = DEFAULT_THETA_STEP_DEG,
    refine: bool = True,
    wall_align: bool = True,
) -> MapTransform:
    """Estimate transform mapping golden → live (anchor grid + optional ICP).

    Two-phase theta: (1) wall-align cardinals 0/±90/180 with translation grid,
    (2) fine ±``theta_window_deg`` around the winning cardinal.
    """
    if golden.pixel_size != live.pixel_size:
        raise ValueError(
            f"pixelSize mismatch: golden={golden.pixel_size} live={live.pixel_size}"
        )
    if search_window_cm < 0:
        raise ValueError("search_window_cm must be >= 0")
    if search_step_cm <= 0:
        raise ValueError("search_step_cm must be > 0")
    if theta_window_deg < 0:
        raise ValueError("theta_window_deg must be >= 0")
    if theta_step_deg <= 0:
        raise ValueError("theta_step_deg must be > 0")

    # Translational offsets around the rotated anchor.
    offsets = [0.0]
    window = float(search_window_cm)
    step = float(search_step_cm)
    if window > 0:
        n = int(window // step)
        for i in range(1, n + 1):
            offsets.extend([i * step, -i * step])
    ordered_offsets = [0.0] + [o for o in offsets if o != 0.0]

    def _sweep(thetas: list[float]) -> tuple[MapTransform, float]:
        best_local: MapTransform | None = None
        best_score = -1.0
        # Prefer near-identity / first listed theta for early exit.
        ordered_thetas = list(thetas)
        done = False
        for theta in ordered_thetas:
            base_dx, base_dy = _anchor_delta_for_theta(golden, live, theta)
            for odx in ordered_offsets:
                for ody in ordered_offsets:
                    candidate = MapTransform(
                        dx_cm=base_dx + odx,
                        dy_cm=base_dy + ody,
                        theta_rad=theta,
                        confidence=0.0,
                    )
                    score = wall_overlap_score(
                        golden, live, candidate, sample_step=_SEARCH_SAMPLE_STEP
                    )
                    if score > best_score:
                        best_score = score
                        best_local = candidate
                    if best_score >= 0.995:
                        done = True
                        break
                if done:
                    break
            if done:
                break
        assert best_local is not None
        return best_local, best_score

    # Phase 1: wall-align cardinals (cheap hot set).
    cardinals = theta_candidates_rad(
        0.0, theta_step_deg, wall_align=wall_align
    )
    best, best_score = _sweep(cardinals)

    # Phase 2: fine window around the winning cardinal (unless already perfect).
    if best_score < 0.995 and theta_window_deg > 0:
        win_deg = _normalize_deg(math.degrees(best.theta_rad))
        # Snap to nearest cardinal for the fine centre.
        centre = min(
            WALL_ALIGN_CARDINALS_DEG if wall_align else (0.0,),
            key=lambda c: abs(_normalize_deg(win_deg - c)),
        )
        fine = theta_candidates_rad(
            theta_window_deg,
            theta_step_deg,
            wall_align=False,
            bases_deg=(centre,),
        )
        fine_best, fine_score = _sweep(fine)
        if fine_score >= best_score:
            best, best_score = fine_best, fine_score

    if refine:
        refined = refine_transform_icp(golden, live, best)
        # Guard: keep refined only when wall overlap does not get worse.
        coarse_conf = match_confidence(golden, live, best, sample_step=_SEARCH_SAMPLE_STEP)
        refined_conf = match_confidence(
            golden, live, refined, sample_step=_SEARCH_SAMPLE_STEP
        )
        if refined_conf + 1e-9 >= coarse_conf:
            best = refined

    final = match_confidence(golden, live, best)
    return MapTransform(
        dx_cm=best.dx_cm,
        dy_cm=best.dy_cm,
        theta_rad=best.theta_rad,
        confidence=max(0.0, min(1.0, final)),
    )
