#!/usr/bin/env python3
"""Probe whether a denser local search can beat the approved ground-truth pose.

Uses the fixture maps + transform.json. Scores each candidate with:
  - hard min(fwd,back) overlap
  - likelihood field at σ from good_params.json (default 2.0)

Methods:
  1) ICP refine from GT (more iterations)
  2) Fine grid around GT (±xy_cm / ±deg)

Prod GPU is not touched; scoring runs locally via gpu_match_service/engine.py.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))
sys.path.insert(0, str(ROOT / "gpu_match_service"))

from robots_second_brain.map_io import parse_map  # noqa: E402
from engine import _as_points, _match_confidence, refine_icp  # noqa: E402

GT = ROOT / "testdata" / "synthetic" / "full_map"


def _score(g, l, ps, dx, dy, th, sigma, sample_step=4):
    hard, hf, hb = _match_confidence(
        g, l, ps, dx, dy, th, sample_step=sample_step, score_mode="hard"
    )
    soft, sf, sb = _match_confidence(
        g,
        l,
        ps,
        dx,
        dy,
        th,
        sample_step=sample_step,
        score_mode="likelihood",
        sigma_px=sigma,
    )
    return {
        "dx_cm": dx,
        "dy_cm": dy,
        "theta_rad": th,
        "theta_deg": math.degrees(th),
        "hard": hard,
        "hard_fwd": hf,
        "hard_back": hb,
        "lf": soft,
        "lf_fwd": sf,
        "lf_back": sb,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--xy-cm", type=float, default=8.0, help="± translation window")
    ap.add_argument("--xy-step", type=float, default=1.0)
    ap.add_argument("--deg", type=float, default=1.0, help="± angle window")
    ap.add_argument("--deg-step", type=float, default=0.1)
    ap.add_argument("--icp-extra", type=int, default=16, help="extra ICP iters from GT")
    args = ap.parse_args()

    good = json.loads((GT / "good_params.json").read_text(encoding="utf-8"))
    sigma = float(good.get("lf_sigma_px", 2.0))
    tf = json.loads((GT / "transform.json").read_text(encoding="utf-8"))
    golden = json.loads((GT / "golden_map.json").read_text(encoding="utf-8"))
    live = json.loads((GT / "live_map.json").read_text(encoding="utf-8"))
    g = _as_points([[x, y] for x, y in parse_map(golden).wall.pixels])
    l = _as_points([[x, y] for x, y in parse_map(live).wall.pixels])
    ps = float(parse_map(golden).pixel_size)

    gtdx, gtdy, gtth = float(tf["dx_cm"]), float(tf["dy_cm"]), float(tf["theta_rad"])
    t0 = time.time()
    # Fine score at GT / ICP; coarser sample for the dense grid.
    base = _score(g, l, ps, gtdx, gtdy, gtth, sigma, sample_step=2)
    print(
        f"GT  hard={base['hard']:.4f}  lf={base['lf']:.4f}  "
        f"dx={base['dx_cm']:.2f} dy={base['dy_cm']:.2f} θ={base['theta_deg']:.3f}°"
    )

    # 1) ICP from GT
    rdx, rdy, rth = gtdx, gtdy, gtth
    for _ in range(max(1, args.icp_extra)):
        rdx, rdy, rth = refine_icp(g, l, rdx, rdy, rth, ps)
    icp = _score(g, l, ps, rdx, rdy, rth, sigma, sample_step=2)
    print(
        f"ICP hard={icp['hard']:.4f}  lf={icp['lf']:.4f}  "
        f"dx={icp['dx_cm']:.2f} dy={icp['dy_cm']:.2f} θ={icp['theta_deg']:.3f}°  "
        f"Δxy={math.hypot(rdx-gtdx, rdy-gtdy):.2f}cm  Δθ={abs(math.degrees(rth-gtth)):.3f}°"
    )

    # 2) Fine grid around GT
    best_hard = dict(base)
    best_lf = dict(base)
    n = 0
    xs = []
    x = -args.xy_cm
    while x <= args.xy_cm + 1e-9:
        xs.append(x)
        x += args.xy_step
    degs = []
    d = -args.deg
    while d <= args.deg + 1e-9:
        degs.append(d)
        d += args.deg_step

    for odx in xs:
        for ody in xs:
            for odeg in degs:
                dx = gtdx + odx
                dy = gtdy + ody
                th = gtth + math.radians(odeg)
                sc = _score(g, l, ps, dx, dy, th, sigma, sample_step=4)
                n += 1
                if sc["hard"] > best_hard["hard"] + 1e-12:
                    best_hard = sc
                if sc["lf"] > best_lf["lf"] + 1e-12:
                    best_lf = sc
    # Re-score winners finely so they are comparable to GT.
    best_hard = _score(
        g,
        l,
        ps,
        best_hard["dx_cm"],
        best_hard["dy_cm"],
        best_hard["theta_rad"],
        sigma,
        sample_step=2,
    )
    best_lf = _score(
        g,
        l,
        ps,
        best_lf["dx_cm"],
        best_lf["dy_cm"],
        best_lf["theta_rad"],
        sigma,
        sample_step=2,
    )

    def delta(sc):
        return {
            "dxy_cm": round(math.hypot(sc["dx_cm"] - gtdx, sc["dy_cm"] - gtdy), 3),
            "ddeg": round(math.degrees(sc["theta_rad"] - gtth), 4),
            "hard": sc["hard"],
            "lf": sc["lf"],
            "dx_cm": sc["dx_cm"],
            "dy_cm": sc["dy_cm"],
            "theta_deg": sc["theta_deg"],
        }

    out = {
        "sigma": sigma,
        "gt": base,
        "icp_from_gt": icp,
        "grid": {
            "xy_cm": args.xy_cm,
            "xy_step": args.xy_step,
            "deg": args.deg,
            "deg_step": args.deg_step,
            "candidates": n,
        },
        "best_hard": delta(best_hard),
        "best_lf": delta(best_lf),
        "beats_gt_hard": best_hard["hard"] > base["hard"] + 1e-9,
        "beats_gt_lf": best_lf["lf"] > base["lf"] + 1e-9,
        "elapsed_s": round(time.time() - t0, 1),
    }
    path = GT / "pose_probe.json"
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(
        f"Grid {n} Kandidaten (±{args.xy_cm}cm/{args.xy_step}, ±{args.deg}°/{args.deg_step})"
    )
    print(
        f"Best hard: {out['best_hard']}  beats_gt={out['beats_gt_hard']}"
    )
    print(f"Best lf:   {out['best_lf']}  beats_gt={out['beats_gt_lf']}")
    print("wrote", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
