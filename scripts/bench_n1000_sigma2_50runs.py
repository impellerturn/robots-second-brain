#!/usr/bin/env python3
"""50-run particle pose recovery on TEST :8091 only (prod untouched).

n_particles=1000, lf_sigma_px=2.0 (higher Match-% from earlier sweep).
"""
from __future__ import annotations

import json
import math
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))
sys.path.insert(0, str(ROOT))
from robots_second_brain.map_io import parse_map  # noqa: E402
from tests.fixture_paths import fixture_dir, match_service_url  # noqa: E402

TEST = match_service_url(role="test")
PROD = match_service_url(role="prod")
GT = fixture_dir("full_map")
MAX_XY = 30.0
MAX_DEG = 2.0
N_RUNS = 50
N_PARTICLES = 1000
SIGMA = 2.0


def angle_err(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.loads(r.read().decode())


def post(payload: dict) -> dict:
    if not TEST:
        raise SystemExit("Set RSB_MATCH_URL or RSB_MATCH_URL_TEST")
    req = urllib.request.Request(
        TEST + "/v1/particle_match",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode())


def pct(xs: list[float], p: float):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round((p / 100) * (len(xs) - 1))))]


def main() -> int:
    health = get_json(TEST + "/health")
    print(
        "TEST health:",
        {k: health.get(k) for k in ("port", "score_mode", "lf_sigma_px", "cuda_ok")},
    )
    assert health.get("port") == 8091
    assert health.get("score_mode") == "likelihood"
    assert abs(float(health.get("lf_sigma_px")) - SIGMA) < 1e-6

    ph = get_json(PROD + "/health")
    print("PROD health:", {k: ph.get(k) for k in ("port", "score_mode")})
    assert ph.get("score_mode") == "hard"

    golden = json.loads((GT / "golden_map.json").read_text(encoding="utf-8"))
    live = json.loads((GT / "live_map.json").read_text(encoding="utf-8"))
    gt = json.loads((GT / "transform.json").read_text(encoding="utf-8"))
    gm, lm = parse_map(golden), parse_map(live)
    base = {
        "pixel_size": gm.pixel_size,
        "golden_walls": [[x, y] for x, y in gm.wall.pixels],
        "live_walls": [[x, y] for x, y in lm.wall.pixels],
        "golden_charger_cm": list(gm.charger_cm),
        "live_charger_cm": list(lm.charger_cm),
        "mode": "particle",
        "score_mode": "likelihood",
        "lf_sigma_px": SIGMA,
        "n_particles": N_PARTICLES,
        "n_min": 50,
        "max_rounds": 25,
        "refine": True,
    }

    rows: list[dict] = []
    t_all = time.time()
    for i in range(N_RUNS):
        payload = dict(base, seed=i)
        t0 = time.time()
        try:
            out = post(payload)
            err_xy = math.hypot(out["dx_cm"] - gt["dx_cm"], out["dy_cm"] - gt["dy_cm"])
            err_deg = angle_err(out["theta_deg"], gt["theta_deg"])
            ok = err_xy <= MAX_XY and err_deg <= MAX_DEG
            row = {
                "run": i,
                "seed": i,
                "ok": ok,
                "err_xy_cm": round(err_xy, 2),
                "err_deg": round(err_deg, 3),
                "dx_cm": out["dx_cm"],
                "dy_cm": out["dy_cm"],
                "theta_deg": out["theta_deg"],
                "confidence": out["confidence"],
                "rounds": out.get("rounds"),
                "n_final": out.get("n_final"),
                "elapsed_ms": out.get("elapsed_ms"),
                "wall_s": round(time.time() - t0, 2),
            }
        except Exception as exc:  # noqa: BLE001 — bench must continue
            row = {
                "run": i,
                "seed": i,
                "ok": False,
                "error": str(exc),
                "wall_s": round(time.time() - t0, 2),
            }
        rows.append(row)
        mark = "PASS" if row.get("ok") else "FAIL"
        print(
            f"{mark} run={i:02d} err_xy={row.get('err_xy_cm', '—'):>7} "
            f"err_θ={row.get('err_deg', '—'):>7} conf={row.get('confidence', '—')} "
            f"{row.get('wall_s')}s {row.get('error', '')}"
        )

    passed = sum(1 for r in rows if r.get("ok"))
    xy = [r["err_xy_cm"] for r in rows if "err_xy_cm" in r]
    deg = [r["err_deg"] for r in rows if "err_deg" in r]
    confs = [r["confidence"] for r in rows if "confidence" in r]
    walls = [r["wall_s"] for r in rows]

    summary = {
        "service": TEST,
        "n_runs": N_RUNS,
        "n_particles": N_PARTICLES,
        "lf_sigma_px": SIGMA,
        "max_xy_cm": MAX_XY,
        "max_deg": MAX_DEG,
        "full_map": {
            k: gt[k] for k in ("dx_cm", "dy_cm", "theta_deg", "confidence")
        },
        "passed": passed,
        "pass_rate": round(passed / N_RUNS, 4),
        "err_xy_cm": {
            "mean": round(sum(xy) / len(xy), 3) if xy else None,
            "p50": pct(xy, 50),
            "p95": pct(xy, 95),
            "max": max(xy) if xy else None,
        },
        "err_deg": {
            "mean": round(sum(deg) / len(deg), 4) if deg else None,
            "p50": pct(deg, 50),
            "p95": pct(deg, 95),
            "max": max(deg) if deg else None,
        },
        "confidence": {
            "mean": round(sum(confs) / len(confs), 4) if confs else None,
            "min": min(confs) if confs else None,
            "max": max(confs) if confs else None,
        },
        "wall_s": {
            "mean": round(sum(walls) / len(walls), 2),
            "p50": pct(walls, 50),
            "max": max(walls) if walls else None,
            "total": round(time.time() - t_all, 1),
        },
        "rows": rows,
    }
    out_path = GT / "bench_n1000_sigma2_50runs.json"
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n=== SUMMARY ===")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, indent=2))
    print("wrote", out_path)
    return 0 if passed == N_RUNS else 1


if __name__ == "__main__":
    raise SystemExit(main())
