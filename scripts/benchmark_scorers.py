#!/usr/bin/env python3
"""Benchmark GPU scorers against a real golden/live/transform ground truth.

Loads the full_map fixture (``testdata/private`` or ``testdata/synthetic``)
and runs match jobs on prod/test GPU URLs from the environment with a matrix of
modes / σ values.

A scorer is "good enough" when the recovered pose is within
``--max-xy-cm`` and ``--max-deg`` of the ground-truth transform.

Examples::

    python3 scripts/benchmark_scorers.py
    python3 scripts/benchmark_scorers.py --quick
    python3 scripts/benchmark_scorers.py --out testdata/synthetic/full_map/last_bench.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))
sys.path.insert(0, str(ROOT))

from robots_second_brain.map_io import parse_map  # noqa: E402
from tests.fixture_paths import fixture_dir, match_service_url  # noqa: E402

GT_DIR = fixture_dir("full_map")
PROD_URL = match_service_url(role="prod")
TEST_URL = match_service_url(role="test")


def _angle_err_deg(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _walls(raw: dict) -> list[list[int]]:
    m = parse_map(raw)
    if not m.wall:
        return []
    return [[int(x), int(y)] for x, y in m.wall.pixels]


def _charger(raw: dict) -> list[float] | None:
    m = parse_map(raw)
    if m.charger_cm is None:
        return None
    return [float(m.charger_cm[0]), float(m.charger_cm[1])]


def _post(url: str, path: str, payload: dict, timeout: float = 180.0) -> dict:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url.rstrip("/") + path,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _get(url: str, path: str = "/health", timeout: float = 10.0) -> dict:
    with urllib.request.urlopen(url.rstrip("/") + path, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _load_gt() -> tuple[dict, dict, dict]:
    golden = json.loads((GT_DIR / "golden_map.json").read_text(encoding="utf-8"))
    live = json.loads((GT_DIR / "live_map.json").read_text(encoding="utf-8"))
    transform = json.loads((GT_DIR / "transform.json").read_text(encoding="utf-8"))
    return golden, live, transform


def _base_payload(golden: dict, live: dict) -> dict:
    ps = int(golden.get("pixelSize") or live.get("pixelSize") or 5)
    payload = {
        "pixel_size": ps,
        "golden_pixel_size": ps,
        "live_pixel_size": ps,
        "golden_walls": _walls(golden),
        "live_walls": _walls(live),
        "refine": True,
    }
    g_ch = _charger(golden)
    l_ch = _charger(live)
    if g_ch is not None:
        payload["golden_charger_cm"] = g_ch
    if l_ch is not None:
        payload["live_charger_cm"] = l_ch
    return payload


def _experiments(quick: bool) -> list[dict]:
    """Matrix of scorer configs to try."""
    n = 2000 if quick else 10000
    rounds = 8 if quick else 25
    n_min = 50
    rows: list[dict] = [
        {
            "id": "prod_hard_particle",
            "url": PROD_URL,
            "path": "/v1/particle_match",
            "extra": {
                "mode": "particle",
                "score_mode": "hard",
                "n_particles": n,
                "n_min": n_min,
                "max_rounds": rounds,
            },
        },
        {
            "id": "prod_hard_grid",
            "url": PROD_URL,
            "path": "/v1/match",
            "extra": {"mode": "grid", "score_mode": "hard"},
        },
    ]
    sigmas = [0.5, 0.75] if quick else [0.4, 0.5, 0.75, 1.0, 1.5, 2.0]
    for sigma in sigmas:
        sid = f"{sigma:g}".replace(".", "p")
        rows.append(
            {
                "id": f"test_lf_particle_s{sid}",
                "url": TEST_URL,
                "path": "/v1/particle_match",
                "extra": {
                    "mode": "particle",
                    "score_mode": "likelihood",
                    "lf_sigma_px": sigma,
                    "n_particles": n,
                    "n_min": n_min,
                    "max_rounds": rounds,
                },
            }
        )
    if not quick:
        for sigma in (0.5, 0.75, 1.5):
            sid = f"{sigma:g}".replace(".", "p")
            rows.append(
                {
                    "id": f"test_lf_grid_s{sid}",
                    "url": TEST_URL,
                    "path": "/v1/match",
                    "extra": {
                        "mode": "grid",
                        "score_mode": "likelihood",
                        "lf_sigma_px": sigma,
                    },
                }
            )
    return rows


def _eval_row(gt: dict, result: dict, max_xy: float, max_deg: float) -> dict:
    dx = float(result.get("dx_cm", 0.0))
    dy = float(result.get("dy_cm", 0.0))
    th = float(result.get("theta_rad", 0.0))
    err_xy = math.hypot(dx - gt["dx_cm"], dy - gt["dy_cm"])
    err_deg = _angle_err_deg(math.degrees(th), float(gt.get("theta_deg") or math.degrees(gt["theta_rad"])))
    ok = err_xy <= max_xy and err_deg <= max_deg
    return {
        "dx_cm": dx,
        "dy_cm": dy,
        "theta_deg": math.degrees(th),
        "confidence": float(result.get("confidence") or 0.0),
        "forward_overlap": result.get("forward_overlap"),
        "backward_overlap": result.get("backward_overlap"),
        "backend": result.get("backend"),
        "score_mode": result.get("score_mode"),
        "lf_sigma_px": result.get("lf_sigma_px"),
        "elapsed_ms": result.get("elapsed_ms"),
        "err_xy_cm": round(err_xy, 2),
        "err_deg": round(err_deg, 3),
        "pass": ok,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true", help="Fewer particles / fewer σ values")
    ap.add_argument("--max-xy-cm", type=float, default=30.0)
    ap.add_argument("--max-deg", type=float, default=2.0)
    ap.add_argument("--out", type=Path, default=GT_DIR / "last_bench.json")
    args = ap.parse_args()

    golden, live, gt = _load_gt()
    base = _base_payload(golden, live)
    print(
        f"GT dx={gt['dx_cm']:.1f} dy={gt['dy_cm']:.1f} "
        f"θ={gt.get('theta_deg', math.degrees(gt['theta_rad'])):.2f}° "
        f"walls g/l={len(base['golden_walls'])}/{len(base['live_walls'])}"
    )

    for url, label in ((PROD_URL, "prod"), (TEST_URL, "test")):
        try:
            h = _get(url)
            print(f"{label} {url} health score_mode={h.get('score_mode')} σ={h.get('lf_sigma_px')} cuda={h.get('cuda_ok')}")
        except Exception as exc:
            print(f"{label} {url} UNREACHABLE: {exc}")
            return 2

    rows_out = []
    for exp in _experiments(args.quick):
        payload = dict(base)
        payload.update(exp["extra"])
        t0 = time.time()
        try:
            result = _post(exp["url"], exp["path"], payload)
            ev = _eval_row(gt, result, args.max_xy_cm, args.max_deg)
            status = "PASS" if ev["pass"] else "FAIL"
        except Exception as exc:
            ev = {"pass": False, "error": str(exc)}
            status = "ERROR"
            result = {}
        wall = time.time() - t0
        row = {
            "id": exp["id"],
            "url": exp["url"],
            "extra": exp["extra"],
            "wall_s": round(wall, 2),
            **ev,
        }
        rows_out.append(row)
        print(
            f"{status:5} {exp['id']:28} "
            f"err_xy={ev.get('err_xy_cm', '—'):>8} cm  "
            f"err_θ={ev.get('err_deg', '—'):>7}°  "
            f"conf={ev.get('confidence', '—')}  "
            f"{ev.get('elapsed_ms', '')}ms  "
            f"{ev.get('error', '')}"
        )

    passed = sum(1 for r in rows_out if r.get("pass"))
    summary = {
        "full_map": gt,
        "max_xy_cm": args.max_xy_cm,
        "max_deg": args.max_deg,
        "quick": args.quick,
        "passed": passed,
        "total": len(rows_out),
        "rows": rows_out,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\n{passed}/{len(rows_out)} within {args.max_xy_cm} cm / {args.max_deg}° → {args.out}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
