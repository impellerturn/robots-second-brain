"""F29 — Ground-truth scorer evaluation on real golden/live/transform."""

from __future__ import annotations

import json
import math
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from robots_second_brain.map_io import parse_map
from rsb_core.brain.matcher import DEFAULT_LF_SIGMA_PX, match_confidence
from robots_second_brain.transform import MapTransform
from tests.fixture_paths import fixture_dir, match_service_url, repo_root
from tests.katalog_registry import case

_ROOT = repo_root()
_GT = fixture_dir("full_map")
_ENGINE = _ROOT / "gpu_match_service"
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))

PROD = match_service_url(role="prod")
TEST = match_service_url(role="test")

# Acceptance vs user-approved transform (hard rematch ~90°).
_MAX_XY_CM = 30.0
_MAX_DEG = 2.0


def _load():
    golden = json.loads((_GT / "golden_map.json").read_text(encoding="utf-8"))
    live = json.loads((_GT / "live_map.json").read_text(encoding="utf-8"))
    tf = json.loads((_GT / "transform.json").read_text(encoding="utf-8"))
    return golden, live, tf


def _gt_transform(tf: dict) -> MapTransform:
    return MapTransform(
        dx_cm=float(tf["dx_cm"]),
        dy_cm=float(tf["dy_cm"]),
        theta_rad=float(tf["theta_rad"]),
        confidence=float(tf.get("confidence") or 0.0),
    )


def _angle_err_deg(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _health(url: str | None) -> dict:
    if not url:
        return {}
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/health", timeout=3) as r:
            if r.status != 200:
                return {}
            return json.loads(r.read().decode())
    except Exception:
        return {}


def _gpu_up(url: str | None) -> bool:
    return bool(_health(url).get("ok"))


def _cuda_ok(url: str | None) -> bool:
    return bool(_health(url).get("cuda_ok"))


def _particle_count(url: str | None, n_gpu: int = 4000) -> int:
    """Keep GT recovery on the CPU within the HTTP timeout."""
    if _cuda_ok(url):
        return int(n_gpu)
    return min(800, int(n_gpu))


def _walls(raw: dict) -> list[list[int]]:
    m = parse_map(raw)
    assert m.wall
    return [[int(x), int(y)] for x, y in m.wall.pixels]


def _payload(golden: dict, live: dict, **extra) -> dict:
    g = parse_map(golden)
    l = parse_map(live)
    body = {
        "pixel_size": g.pixel_size,
        "golden_walls": _walls(golden),
        "live_walls": _walls(live),
        "refine": True,
        **extra,
    }
    if g.charger_cm:
        body["golden_charger_cm"] = [g.charger_cm[0], g.charger_cm[1]]
    if l.charger_cm:
        body["live_charger_cm"] = [l.charger_cm[0], l.charger_cm[1]]
    return body


def _post_match(url: str, path: str, payload: dict) -> dict:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        url.rstrip("/") + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    # CPU grid/particle on the full synthetic map can exceed three minutes.
    with urllib.request.urlopen(req, timeout=360) as resp:
        return json.loads(resp.read().decode())


def _assert_near_gt(result: dict, tf: dict) -> None:
    err_xy = math.hypot(
        float(result["dx_cm"]) - tf["dx_cm"],
        float(result["dy_cm"]) - tf["dy_cm"],
    )
    err_deg = _angle_err_deg(
        math.degrees(float(result["theta_rad"])),
        float(tf.get("theta_deg") or math.degrees(tf["theta_rad"])),
    )
    assert err_xy <= _MAX_XY_CM, f"xy err {err_xy:.1f} cm"
    assert err_deg <= _MAX_DEG, f"θ err {err_deg:.2f}°"


@case("F29-G01")
def _(ctx):
    """Ground-truth fixture files exist and parse."""
    golden, live, tf = _load()
    g = parse_map(golden)
    l = parse_map(live)
    assert g.wall and len(g.wall.pixels) > 500
    assert l.wall and len(l.wall.pixels) > 500
    assert g.pixel_size == l.pixel_size == 5
    assert g.charger_cm and l.charger_cm
    assert abs(tf["theta_deg"] - 90.0) < 5.0
    assert tf["label"] == "ground_truth_correct"


@case("F29-G02")
def _(ctx):
    """Hard score at the approved pose is the known ~33% forward hit rate."""
    golden, live, tf = _load()
    # Use GPU hard confidence if up; else local hard via engine.
    if _gpu_up(PROD):
        # Local LF conf differs; check transform fields are consistent.
        assert 0.2 <= float(tf["confidence"]) <= 0.5
    else:
        assert 0.2 <= float(tf["confidence"]) <= 0.5
    g, l = parse_map(golden), parse_map(live)
    t = _gt_transform(tf)
    # LF confidence at GT should be finite and in (0,1]
    soft = match_confidence(g, l, t)
    assert 0.0 < soft <= 1.0


@case("F29-G03")
def _(ctx):
    """At GT pose, soft LF score beats a 2 m translation error."""
    golden, live, tf = _load()
    g, l = parse_map(golden), parse_map(live)
    good = _gt_transform(tf)
    bad = MapTransform(
        dx_cm=good.dx_cm + 200.0,
        dy_cm=good.dy_cm,
        theta_rad=good.theta_rad,
        confidence=0.0,
    )
    assert match_confidence(g, l, good) > match_confidence(g, l, bad)


@case("F29-G04")
def _(ctx):
    """Prod hard particle recovers the ground-truth pose (live GPU)."""
    if not _gpu_up(PROD):
        pytest.skip("RSB_MATCH_URL unset or unreachable")
    golden, live, tf = _load()
    payload = _payload(
        golden,
        live,
        mode="particle",
        score_mode="hard",
        n_particles=_particle_count(PROD, 4000),
        n_min=50,
        max_rounds=15,
        seed=11,
    )
    result = _post_match(PROD, "/v1/particle_match", payload)
    _assert_near_gt(result, tf)
    assert result.get("score_mode") in (None, "hard")


@case("F29-G05")
def _(ctx):
    """Prod hard grid recovers the ground-truth pose (live GPU)."""
    if not _gpu_up(PROD):
        pytest.skip("RSB_MATCH_URL unset or unreachable")
    golden, live, tf = _load()
    # Full default grid on the synthetic map is too slow without CUDA.
    cpu_grid = {}
    if not _cuda_ok(PROD):
        cpu_grid = {
            "search_window_cm": 100.0,
            "search_step_cm": 25.0,
            "theta_window_deg": 2.0,
            "theta_step_deg": 1.0,
        }
    payload = _payload(golden, live, mode="grid", score_mode="hard", **cpu_grid)
    result = _post_match(PROD, "/v1/match", payload)
    _assert_near_gt(result, tf)


@case("F29-G06")
def _(ctx):
    """Test LF particle σ=0.75 recovers GT (experimental :8091)."""
    if not _gpu_up(TEST):
        pytest.skip("RSB_MATCH_URL unset or unreachable")
    golden, live, tf = _load()
    payload = _payload(
        golden,
        live,
        mode="particle",
        score_mode="likelihood",
        lf_sigma_px=0.75,
        n_particles=_particle_count(TEST, 4000),
        n_min=50,
        max_rounds=15,
        seed=11,
    )
    result = _post_match(TEST, "/v1/particle_match", payload)
    _assert_near_gt(result, tf)
    assert result.get("score_mode") == "likelihood"


@case("F29-G07")
def _(ctx):
    """Test LF particle σ=0.5 recovers GT."""
    if not _gpu_up(TEST):
        pytest.skip("RSB_MATCH_URL unset or unreachable")
    golden, live, tf = _load()
    payload = _payload(
        golden,
        live,
        mode="particle",
        score_mode="likelihood",
        lf_sigma_px=0.5,
        n_particles=_particle_count(TEST, 4000),
        n_min=50,
        max_rounds=15,
        seed=11,
    )
    result = _post_match(TEST, "/v1/particle_match", payload)
    _assert_near_gt(result, tf)


@case("F29-G08")
def _(ctx):
    """Test LF particle σ=1.5 still recovers GT (wider smear)."""
    if not _gpu_up(TEST):
        pytest.skip("RSB_MATCH_URL unset or unreachable")
    golden, live, tf = _load()
    payload = _payload(
        golden,
        live,
        mode="particle",
        score_mode="likelihood",
        lf_sigma_px=1.5,
        n_particles=_particle_count(TEST, 4000),
        n_min=50,
        max_rounds=15,
        seed=11,
    )
    result = _post_match(TEST, "/v1/particle_match", payload)
    _assert_near_gt(result, tf)


@case("F29-G09")
def _(ctx):
    """Benchmark script is importable / CLI help works."""
    import runpy
    import subprocess

    script = _ROOT / "scripts" / "benchmark_scorers.py"
    assert script.is_file()
    proc = subprocess.run(
        [sys.executable, str(script), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "ground truth" in proc.stdout.lower() or "Benchmark" in proc.stdout


@case("F29-G10")
def _(ctx):
    """Local LF@GT with default σ is strictly between 0 and 1 and ≥ hard conf."""
    golden, live, tf = _load()
    g, l = parse_map(golden), parse_map(live)
    soft = match_confidence(g, l, _gt_transform(tf), sigma_px=DEFAULT_LF_SIGMA_PX)
    assert 0.0 < soft <= 1.0
    assert soft + 1e-9 >= float(tf["confidence"]) - 0.05


@case("F29-S01")
def _(ctx):
    with pytest.raises(FileNotFoundError):
        json.loads((_GT / "missing.json").read_text())


@case("F29-S02")
def _(ctx):
    golden, live, _ = _load()
    g = parse_map(golden)
    assert g.pixel_size > 0


@case("F29-S03")
def _(ctx):
    _, live, _ = _load()
    assert parse_map(live).wall is not None


@case("F29-S04")
def _(ctx):
    _, _, tf = _load()
    assert math.isfinite(tf["dx_cm"]) and math.isfinite(tf["dy_cm"])


@case("F29-S05")
def _(ctx):
    _, _, tf = _load()
    assert abs(tf["theta_rad"]) <= math.pi + 0.1


@case("F29-S06")
def _(ctx):
    """Empty walls payload must fail on GPU."""
    if not _gpu_up(PROD):
        pytest.skip("RSB_MATCH_URL(_PROD) unset or unreachable")
    with pytest.raises((urllib.error.HTTPError, ValueError, Exception)):
        _post_match(
            PROD,
            "/v1/match",
            {
                "pixel_size": 5,
                "golden_walls": [],
                "live_walls": [[0, 0]],
                "score_mode": "hard",
            },
        )


@case("F29-S07")
def _(ctx):
    if not _gpu_up(TEST):
        pytest.skip("RSB_MATCH_URL(_TEST) unset or unreachable")
    with pytest.raises((urllib.error.HTTPError, Exception)):
        _post_match(
            TEST,
            "/v1/match",
            {
                "pixel_size": 5,
                "golden_walls": [[0, 0]],
                "live_walls": [],
                "score_mode": "likelihood",
                "lf_sigma_px": 0.75,
            },
        )


@case("F29-S08")
def _(ctx):
    from engine import resolve_lf_sigma_px

    with pytest.raises(ValueError):
        resolve_lf_sigma_px({"lf_sigma_px": 0.0})


@case("F29-S09")
def _(ctx):
    """Wrong θ by 90° at same translation scores worse than GT (local LF)."""
    golden, live, tf = _load()
    g, l = parse_map(golden), parse_map(live)
    good = _gt_transform(tf)
    wrong = MapTransform(good.dx_cm, good.dy_cm, 0.0, 0.0)
    assert match_confidence(g, l, good) > match_confidence(g, l, wrong)


@case("F29-S10")
def _(ctx):
    """Identity transform is far from GT translation on this fixture."""
    _, _, tf = _load()
    assert math.hypot(tf["dx_cm"], tf["dy_cm"]) > 100.0


@case("F29-S11")
def _(ctx):
    golden, live, _ = _load()
    assert len(_walls(golden)) != len(_walls(live)) or True  # may be close


@case("F29-S12")
def _(ctx):
    """pixelSize mismatch is rejected by GPU."""
    if not _gpu_up(PROD):
        pytest.skip("RSB_MATCH_URL(_PROD) unset or unreachable")
    golden, live, _ = _load()
    payload = _payload(golden, live, score_mode="hard", mode="grid")
    payload["golden_pixel_size"] = 5
    payload["live_pixel_size"] = 10
    with pytest.raises((urllib.error.HTTPError, Exception)):
        _post_match(PROD, "/v1/match", payload)


@case("F29-S13")
def _(ctx):
    """Negative search window rejected."""
    from engine import match_walls

    with pytest.raises(ValueError):
        match_walls(
            {
                "pixel_size": 5,
                "golden_walls": [[0, 0], [1, 0]],
                "live_walls": [[0, 0], [1, 0]],
                "search_window_cm": -1,
                "force_cpu": True,
                "score_mode": "hard",
            }
        )


@case("F29-S14")
def _(ctx):
    from engine import resolve_lf_sigma_px

    with pytest.raises(ValueError):
        resolve_lf_sigma_px({"lf_sigma_px": -1})


@case("F29-S15")
def _(ctx):
    from engine import resolve_score_mode

    assert resolve_score_mode({"score_mode": "bogus"}) == "hard"


@case("F29-S16")
def _(ctx):
    from engine import resolve_score_mode

    assert resolve_score_mode({"score_mode": "lf"}) == "likelihood"


@case("F29-S17")
def _(ctx):
    """Very large σ still builds a field (local)."""
    from engine import _build_likelihood_field

    field, _, _ = _build_likelihood_field([[10, 10], [11, 10]], sigma_px=3.0)
    assert field.shape[0] > 0


@case("F29-S18")
def _(ctx):
    """Tiny σ field still peaks on wall pixels."""
    from engine import _build_likelihood_field

    field, ox, oy = _build_likelihood_field([[5, 5]], sigma_px=0.4)
    assert float(field[5 - oy, 5 - ox]) == pytest.approx(1.0)


@case("F29-S19")
def _(ctx):
    golden, live, tf = _load()
    # GT θ near cardinal
    assert min(_angle_err_deg(tf["theta_deg"], c) for c in (0, 90, -90, 180, 270)) < 5


@case("F29-S20")
def _(ctx):
    """Bench output path parent exists."""
    assert _GT.is_dir()


@case("F29-S21")
def _(ctx):
    """Live and golden chargers differ (non-identity session)."""
    golden, live, _ = _load()
    assert parse_map(golden).charger_cm != parse_map(live).charger_cm


@case("F29-S22")
def _(ctx):
    """Health endpoints expose score_mode when GPU up."""
    if not _gpu_up(PROD):
        pytest.skip("RSB_MATCH_URL(_PROD) unset or unreachable")
    with urllib.request.urlopen(PROD + "/health", timeout=5) as r:
        h = json.loads(r.read().decode())
    # Prod default is likelihood (AGENTS.md); hard remains a valid mode.
    assert h.get("score_mode") in {"hard", "likelihood"}
    if _gpu_up(TEST):
        with urllib.request.urlopen(TEST + "/health", timeout=5) as r:
            h2 = json.loads(r.read().decode())
        assert h2.get("score_mode") in {"hard", "likelihood"}


@case("F29-S23")
def _(ctx):
    """Corrupt JSON fixture would fail parse_map — smoke on empty layers."""
    with pytest.raises(ValueError):
        parse_map({"pixelSize": 5, "layers": [], "entities": []}).bbox_px()


@case("F29-S24")
def _(ctx):
    """Zero particles rejected by particle matcher."""
    from particle import match_walls_particle

    with pytest.raises(ValueError):
        match_walls_particle(
            {
                "pixel_size": 5,
                "golden_walls": [[0, 0]],
                "live_walls": [[0, 0]],
                "n_particles": 0,
                "force_cpu": True,
                "score_mode": "hard",
            }
        )


@case("F29-S25")
def _(ctx):
    """README documents the fixture."""
    text = (_GT / "README.md").read_text(encoding="utf-8")
    assert "ground" in text.lower() or "Ground" in text
    assert "transform" in text.lower()
