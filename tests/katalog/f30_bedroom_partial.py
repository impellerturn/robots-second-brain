"""F30 — Partial-scan ground-truth matcher (quad-fixture)."""

from __future__ import annotations

import json
import math
import sys
import urllib.request
from pathlib import Path

import pytest

from robots_second_brain.gpu_match_client import walls_payload
from robots_second_brain.map_io import parse_map
from tests.fixture_paths import fixture_dir, match_service_url, repo_root
from tests.katalog_registry import case

_ROOT = repo_root()
_BEDROOM = fixture_dir("room_a_partial")
_LEGACY = fixture_dir("full_map")
_FLUR = fixture_dir("hall_partial")
_SCHLAF = fixture_dir("room_b_absent")
_BUERO1 = fixture_dir("room_b_partial")
_ENGINE = _ROOT / "gpu_match_service"
if str(_ENGINE) not in sys.path:
    sys.path.insert(0, str(_ENGINE))

from engine import _as_points, _match_confidence  # noqa: E402
from particle import match_walls_particle  # noqa: E402

TEST = match_service_url(role="test")
_MAX_XY_BED = 25.0
_MAX_XY_LEG = 30.0
_MAX_XY_SCHLAF = 30.0
_MAX_XY_FLUR = 70.0
_MAX_DEG = 2.0
_MAX_DEG_FLUR = 8.0
_MIN_CONF_FLUR = 0.55


def _load(path: Path):
    golden = json.loads((path / "golden_map.json").read_text(encoding="utf-8"))
    live = json.loads((path / "live_map.json").read_text(encoding="utf-8"))
    tf = json.loads((path / "transform.json").read_text(encoding="utf-8"))
    return golden, live, tf


def _gpu_up(url: str | None) -> bool:
    if not url:
        return False
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/health", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def _angle_err_deg(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _blended_conf(g, l, tf, sigma: float = 1.0) -> float:
    gp = _as_points([[x, y] for x, y in g.wall.pixels])
    lp = _as_points([[x, y] for x, y in l.wall.pixels])
    gf = _as_points([[x, y] for x, y in (g.floor.pixels if g.floor else [])])
    lf = _as_points([[x, y] for x, y in (l.floor.pixels if l.floor else [])])
    conf, _, _ = _match_confidence(
        gp,
        lp,
        g.pixel_size,
        float(tf["dx_cm"]),
        float(tf["dy_cm"]),
        float(tf["theta_rad"]),
        sample_step=2,
        sigma_px=sigma,
        score_mode="likelihood",
        live_floor_pts=lf or None,
        golden_floor_pts=gf or None,
        apply_visibility_gate=True,
    )
    return float(conf)


def _post_job(url: str, body: dict) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        url.rstrip("/") + "/v1/jobs",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        jid = json.loads(resp.read().decode())["job_id"]
    import time

    deadline = time.time() + 120
    while time.time() < deadline:
        with urllib.request.urlopen(url.rstrip("/") + f"/v1/jobs/{jid}", timeout=15) as resp:
            job = json.loads(resp.read().decode())
        if job.get("status") == "done":
            return job.get("result") or job
        if job.get("status") == "failed":
            raise RuntimeError(job)
        time.sleep(0.15)
    raise TimeoutError(jid)


def _assert_near(result: dict, tf: dict, max_xy: float) -> None:
    err_xy = math.hypot(
        float(result["dx_cm"]) - float(tf["dx_cm"]),
        float(result["dy_cm"]) - float(tf["dy_cm"]),
    )
    err_deg = _angle_err_deg(float(result["theta_deg"]), float(tf["theta_deg"]))
    assert err_xy <= max_xy, f"xy err {err_xy:.1f}"
    assert err_deg <= _MAX_DEG, f"θ err {err_deg:.2f}"
    assert float(result["confidence"]) + 1e-9 >= 0.70


# --- Gut ---


@case("F30-G01")
def _(ctx):
    golden, live, tf = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    assert g.wall and l.wall and g.floor and l.floor
    assert g.pixel_size == 5
    assert abs(tf["theta_deg"] + 91.0) < 2.0
    assert tf["label"] == "ground_truth_correct"
    assert (_BEDROOM / "overlay_gt.png").is_file()
    assert (_BEDROOM / "README.md").is_file()


@case("F30-G02")
def _(ctx):
    golden, live, tf = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    assert _blended_conf(g, l, tf, 1.0) >= 0.70


@case("F30-G03")
def _(ctx):
    golden, live, tf = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    peak = _blended_conf(g, l, tf, 1.0)
    bad = dict(tf)
    bad["dx_cm"] = float(tf["dx_cm"]) + 200.0
    assert peak >= _blended_conf(g, l, bad, 1.0) + 0.20


@case("F30-G04")
def _(ctx):
    if not _gpu_up(TEST):
        pytest.skip("RSB_MATCH_URL(_TEST) unset or unreachable")
    assert TEST is not None
    golden, live, tf = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    body = walls_payload(
        g,
        l,
        mode="particle",
        refine=True,
        n_particles=800,
        n_min=50,
        max_rounds=25,
        score_mode="likelihood",
        lf_sigma_px=1.0,
        seed=1,
        live_visibility_gate=True,
        translation_grid_step_cm=40.0,
        multi_basin_elite=True,
    )
    r = _post_job(TEST, body)
    _assert_near(r, tf, _MAX_XY_BED)


@case("F30-G05")
def _(ctx):
    if not _gpu_up(TEST):
        pytest.skip("RSB_MATCH_URL(_TEST) unset or unreachable")
    golden, live, tf = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    body = walls_payload(
        g,
        l,
        mode="particle",
        refine=True,
        n_particles=800,
        score_mode="likelihood",
        lf_sigma_px=1.0,
        seed=7,
        live_visibility_gate=True,
        translation_grid_step_cm=40.0,
        multi_basin_elite=True,
    )
    r = _post_job(TEST, body)
    _assert_near(r, tf, _MAX_XY_BED)


@case("F30-G06")
def _(ctx):
    if not _gpu_up(TEST):
        pytest.skip("RSB_MATCH_URL(_TEST) unset or unreachable")
    golden, live, tf = _load(_LEGACY)
    g, l = parse_map(golden), parse_map(live)
    body = walls_payload(
        g,
        l,
        mode="particle",
        refine=True,
        n_particles=800,
        score_mode="likelihood",
        lf_sigma_px=1.0,
        seed=1,
        live_visibility_gate=True,
        translation_grid_step_cm=40.0,
        multi_basin_elite=True,
    )
    r = _post_job(TEST, body)
    _assert_near(r, tf, _MAX_XY_LEG)

    # Fourth GT: room_b_absent ~−179° with live dock.
    golden_s, live_s, tf_s = _load(_SCHLAF)
    gs, ls = parse_map(golden_s), parse_map(live_s)
    assert ls.charger_cm is not None
    body_s = walls_payload(
        gs,
        ls,
        mode="particle",
        refine=True,
        n_particles=800,
        score_mode="likelihood",
        lf_sigma_px=1.0,
        seed=1,
        live_visibility_gate=True,
        translation_grid_step_cm=40.0,
        multi_basin_elite=True,
    )
    r_s = _post_job(TEST, body_s)
    _assert_near(r_s, tf_s, _MAX_XY_SCHLAF)
    assert abs(float(tf_s["theta_deg"]) + 178.8) < 2.0


@case("F30-G07")
def _(ctx):
    golden, live, tf = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    body = walls_payload(
        g,
        l,
        mode="particle",
        refine=True,
        n_particles=200,
        n_min=40,
        max_rounds=8,
        score_mode="likelihood",
        lf_sigma_px=1.0,
        seed=4,
        force_cpu=True,
        live_visibility_gate=True,
        translation_grid_step_cm=40.0,
        multi_basin_elite=True,
    )
    # Smoke: local CPU path returns finite transform (may be coarse with N=200).
    r = match_walls_particle(body)
    assert math.isfinite(r["dx_cm"]) and math.isfinite(r["confidence"])


@case("F30-G08")
def _(ctx):
    golden, live, _tf = _load(_BEDROOM)
    body = walls_payload(parse_map(golden), parse_map(live), mode="particle")
    assert "golden_floor" in body and "live_floor" in body
    assert "live_robot_cm" in body
    assert (_SCHLAF / "overlay_gt.png").is_file()
    assert (_SCHLAF / "README.md").is_file()
    _g, live_s, tf_s = _load(_SCHLAF)
    assert parse_map(live_s).charger_cm is not None
    assert abs(float(tf_s["theta_deg"]) + 178.8) < 2.0
    assert (_BUERO1 / "overlay_gt.png").is_file()
    assert (_BUERO1 / "README.md").is_file()
    _gb, live_b, tf_b = _load(_BUERO1)
    assert parse_map(live_b).charger_cm is None
    assert abs(float(tf_b["theta_deg"]) + 90.5) < 2.0


@case("F30-G09")
def _(ctx):
    bench = (_ROOT / "scripts" / "bench_bedroom_partial.py").read_text(encoding="utf-8")
    assert "room_a_partial" in bench
    assert "full_map" in bench
    assert "hall_partial" in bench
    assert "room_b_absent" in bench
    assert "room_b_partial" in bench


@case("F30-G10")
def _(ctx):
    if not _gpu_up(TEST):
        pytest.skip("RSB_MATCH_URL(_TEST) unset or unreachable")
    golden, live, tf = _load(_FLUR)
    g, l = parse_map(golden), parse_map(live)
    assert l.charger_cm is None
    assert g.charger_cm is not None
    body = walls_payload(
        g,
        l,
        mode="particle",
        refine=True,
        n_particles=800,
        score_mode="likelihood",
        lf_sigma_px=1.0,
        seed=1,
        live_visibility_gate=True,
        translation_grid_step_cm=40.0,
        multi_basin_elite=True,
    )
    r = _post_job(TEST, body)
    err_xy = math.hypot(
        float(r["dx_cm"]) - float(tf["dx_cm"]),
        float(r["dy_cm"]) - float(tf["dy_cm"]),
    )
    err_deg = _angle_err_deg(float(r["theta_deg"]), float(tf["theta_deg"]))
    assert err_xy <= _MAX_XY_FLUR, f"xy err {err_xy:.1f}"
    assert err_deg <= _MAX_DEG_FLUR, f"θ err {err_deg:.2f}"
    assert float(r["confidence"]) + 1e-9 >= _MIN_CONF_FLUR
    # A confident hit must sit on the ground-truth angle, not a quarter-turn off.
    assert err_deg < 45.0 or float(r["confidence"]) < 0.40


# --- Schlecht ---


@case("F30-S01")
def _(ctx):
    assert not (_BEDROOM / "missing.json").exists()


@case("F30-S02")
def _(ctx):
    golden, live, _ = _load(_BEDROOM)
    assert parse_map(golden).pixel_size > 0


@case("F30-S03")
def _(ctx):
    _g, live, _ = _load(_BEDROOM)
    assert parse_map(live).wall and len(parse_map(live).wall.pixels) > 0


@case("F30-S04")
def _(ctx):
    _, _, tf = _load(_BEDROOM)
    assert all(math.isfinite(float(tf[k])) for k in ("dx_cm", "dy_cm", "theta_rad"))


@case("F30-S05")
def _(ctx):
    _, _, tf = _load(_BEDROOM)
    assert abs(float(tf["theta_rad"])) <= math.pi + 0.2


@case("F30-S06")
def _(ctx):
    with pytest.raises(ValueError):
        match_walls_particle(
            {
                "pixel_size": 5,
                "golden_walls": [],
                "live_walls": [[1, 1]],
                "force_cpu": True,
            }
        )


@case("F30-S07")
def _(ctx):
    with pytest.raises(ValueError):
        match_walls_particle(
            {
                "pixel_size": 5,
                "golden_walls": [[1, 1]],
                "live_walls": [],
                "force_cpu": True,
            }
        )


@case("F30-S08")
def _(ctx):
    golden, live, _ = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    body = walls_payload(g, l, mode="particle", lf_sigma_px=0.0, force_cpu=True)
    with pytest.raises(ValueError):
        match_walls_particle(body)


@case("F30-S09")
def _(ctx):
    golden, live, tf = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    peak = _blended_conf(g, l, tf, 1.0)
    zero = dict(tf)
    zero["theta_rad"] = 0.0
    zero["theta_deg"] = 0.0
    assert peak > _blended_conf(g, l, zero, 1.0)


@case("F30-S10")
def _(ctx):
    golden, live, tf = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    peak = _blended_conf(g, l, tf, 1.0)
    ident = {"dx_cm": 0.0, "dy_cm": 0.0, "theta_rad": 0.0}
    assert peak > _blended_conf(g, l, ident, 1.0)


@case("F30-S11")
def _(ctx):
    golden, live, _ = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    assert len(g.wall.pixels) > len(l.wall.pixels)


@case("F30-S12")
def _(ctx):
    with pytest.raises(ValueError):
        match_walls_particle(
            {
                "pixel_size": 5,
                "golden_pixel_size": 5,
                "live_pixel_size": 10,
                "golden_walls": [[1, 1], [2, 1]],
                "live_walls": [[1, 1], [2, 1]],
                "force_cpu": True,
            }
        )


@case("F30-S13")
def _(ctx):
    golden, live, _ = _load(_BEDROOM)
    body = walls_payload(
        parse_map(golden),
        parse_map(live),
        mode="particle",
        search_window_cm=-1,
        force_cpu=True,
    )
    with pytest.raises(ValueError):
        match_walls_particle(body)


@case("F30-S14")
def _(ctx):
    golden, live, _ = _load(_BEDROOM)
    body = walls_payload(
        parse_map(golden),
        parse_map(live),
        mode="particle",
        translation_grid_step_cm=-5,
        force_cpu=True,
    )
    with pytest.raises(ValueError):
        match_walls_particle(body)


@case("F30-S15")
def _(ctx):
    golden, live, tf = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    # +90° with GT translation should score worse than approved −91°.
    bad = dict(tf)
    bad["theta_rad"] = math.radians(90.0)
    bad["theta_deg"] = 90.0
    assert _blended_conf(g, l, tf, 1.0) > _blended_conf(g, l, bad, 1.0)


@case("F30-S16")
def _(ctx):
    golden, live, _ = _load(_BEDROOM)
    body = walls_payload(parse_map(golden), parse_map(live), mode="particle", score_mode="lf")
    # alias accepted by resolve_score_mode on server; local particle uses resolve too
    body["force_cpu"] = True
    body["n_particles"] = 40
    body["n_min"] = 10
    body["max_rounds"] = 3
    body["live_visibility_gate"] = False
    r = match_walls_particle(body)
    assert r.get("score_mode") == "likelihood"


@case("F30-S17")
def _(ctx):
    golden, live, tf = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    assert _blended_conf(g, l, tf, 2.5) >= _blended_conf(g, l, tf, 1.0) - 1e-6


@case("F30-S18")
def _(ctx):
    golden, live, tf = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    # Small σ still peaks (finite).
    assert 0.0 < _blended_conf(g, l, tf, 0.5) <= 1.0


@case("F30-S19")
def _(ctx):
    _, _, tf = _load(_BEDROOM)
    # Approved pose is near wall-align cardinal 270° / −90°.
    assert _angle_err_deg(tf["theta_deg"], -90.0) < 5.0 or _angle_err_deg(
        tf["theta_deg"], 270.0
    ) < 5.0


@case("F30-S20")
def _(ctx):
    for path in (_BEDROOM, _LEGACY, _FLUR, _SCHLAF, _BUERO1):
        assert path.is_dir()
        assert (path / "overlay_gt.png").is_file()
        assert (path / "transform.json").is_file()


@case("F30-S21")
def _(ctx):
    golden, live, _ = _load(_BEDROOM)
    g, l = parse_map(golden), parse_map(live)
    assert g.charger_cm is not None
    assert l.charger_cm is None  # partial scan: no live dock
    _fg, fl_live, _ = _load(_FLUR)
    assert parse_map(fl_live).charger_cm is None
    _gb, b_live, _ = _load(_BUERO1)
    assert parse_map(b_live).charger_cm is None



@case("F30-S22")
def _(ctx):
    if not _gpu_up(TEST):
        pytest.skip("RSB_MATCH_URL(_TEST) unset or unreachable")
    with urllib.request.urlopen(TEST + "/health", timeout=5) as resp:
        h = json.loads(resp.read().decode())
    assert h.get("ok") is True
    assert h.get("score_mode") in ("likelihood", "hard", "lf")


@case("F30-S23")
def _(ctx):
    with pytest.raises(ValueError):
        parse_map({"pixelSize": 5, "layers": [], "entities": []}).bbox_px()


@case("F30-S24")
def _(ctx):
    golden, live, _ = _load(_BEDROOM)
    body = walls_payload(
        parse_map(golden),
        parse_map(live),
        mode="particle",
        n_particles=0,
        force_cpu=True,
    )
    with pytest.raises(ValueError):
        match_walls_particle(body)


@case("F30-S25")
def _(ctx):
    hall = (_FLUR / "README.md").read_text(encoding="utf-8")
    assert "165" in hall
    assert "hall_partial" in hall
    absent = (_SCHLAF / "README.md").read_text(encoding="utf-8")
    assert "178" in absent or "179" in absent
    assert "room_b" in absent
    partial = (_BUERO1 / "README.md").read_text(encoding="utf-8")
    assert "90" in partial
    assert "room_b" in partial
