#!/usr/bin/env python3
"""Render golden+live match overlays in Home Assistant card colors/orientation.

Matches the Lovelace card palette (warm amber golden, cool blue live) and the
card coordinate convention: Valetudo pixel Y increases downward — no axis flip.

Examples::

    # Single pose from transform.json
    python3 scripts/render_match_overlay.py \\
        --golden testdata/synthetic/hall_partial/golden_map.json \\
        --live testdata/synthetic/hall_partial/live_map.json \\
        --transform testdata/synthetic/hall_partial/transform.json \\
        --out testdata/synthetic/hall_partial/overlay.png

    # Explicit pose
    python3 scripts/render_match_overlay.py \\
        --golden …/golden_map.json --live …/live_map.json \\
        --dx 1650 --dy 5191 --theta-deg -112.5 --out /tmp/shot.png

    # Contact sheet of several transforms (JSON list or multiple --transform)
    python3 scripts/render_match_overlay.py \\
        --golden …/golden_map.json --live …/live_map.json \\
        --transform a.json --transform b.json --sheet --out /tmp/sheet.png

    # Golden only (optional room polygons for orientation check)
    python3 scripts/render_match_overlay.py \\
        --golden …/golden_map.json --rooms …/rooms.json \\
        --golden-only --out /tmp/golden.png
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))

from robots_second_brain.map_io import ValetudoMap, parse_map  # noqa: E402
from robots_second_brain.transform import MapTransform  # noqa: E402

try:
    from PIL import Image, ImageDraw
except ImportError as err:  # pragma: no cover
    raise SystemExit("Pillow required: pip install Pillow") from err

# Lovelace MAP_PALETTE (robots-second-brain-card.js) — keep in sync.
PALETTE = {
    "background": (20, 20, 20),  # #141414
    "golden_floor": (58, 50, 40),  # #3a3228
    "golden_wall": (232, 145, 58),  # #e8913a
    "live_floor": (40, 48, 56),  # #283038 — opaque stand-in for rgba live floor
    "live_wall": (61, 156, 240),  # #3d9cf0
    "robot": (100, 181, 246),  # #64b5f6 liveAccent
    "charger": (102, 187, 106),  # #66bb6a
    "text": (236, 239, 241),  # #eceff1
    "banner": (10, 10, 14),
    "room_strokes": [
        (72, 150, 110),
        (140, 100, 180),
        (190, 90, 130),
        (60, 140, 145),
        (150, 140, 70),
        (100, 120, 150),
        (170, 110, 80),
        (90, 150, 90),
    ],
}


def _hex_ok(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(c))) for c in rgb)  # type: ignore[return-value]


def _load_map(path: Path) -> ValetudoMap:
    return parse_map(json.loads(path.read_text(encoding="utf-8")))


def _load_transform(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if "theta_deg" not in data and "theta_rad" in data:
        data = dict(data)
        data["theta_deg"] = math.degrees(float(data["theta_rad"]))
    return data


def _pose_from_args(
    dx: float | None,
    dy: float | None,
    theta_deg: float | None,
) -> tuple[float, float, float, str]:
    if dx is None or dy is None or theta_deg is None:
        raise ValueError("need --transform or --dx/--dy/--theta-deg")
    return float(dx), float(dy), float(theta_deg), "pose"


def _live_to_golden_px(
    live: ValetudoMap, tr: MapTransform, pixels: Iterable[tuple[int, int]]
) -> list[tuple[int, int]]:
    ps = float(live.pixel_size)
    out: list[tuple[int, int]] = []
    for x, y in pixels:
        gx, gy = tr.invert_cm(x * ps, y * ps)
        out.append((int(round(gx / ps)), int(round(gy / ps))))
    return out


def render_overlay(
    golden: ValetudoMap,
    live: ValetudoMap | None,
    *,
    dx_cm: float = 0.0,
    dy_cm: float = 0.0,
    theta_deg: float = 0.0,
    title: str = "",
    rooms: Sequence[dict[str, Any]] | None = None,
    golden_only: bool = False,
    scale: float = 2.0,
    max_side: float | None = None,
    conf: float | None = None,
) -> Image.Image:
    """Paint golden (+ optional live projected into golden) like the HA card."""
    ps = float(golden.pixel_size)
    tr = MapTransform(
        dx_cm=float(dx_cm),
        dy_cm=float(dy_cm),
        theta_rad=math.radians(float(theta_deg)),
        confidence=float(conf or 0.0),
    )

    g_walls = list(golden.wall.pixels) if golden.wall else []
    g_floor = list(golden.floor.pixels) if golden.floor else []
    l_walls: list[tuple[int, int]] = []
    l_floor: list[tuple[int, int]] = []
    l_robot: tuple[int, int] | None = None

    if live is not None and not golden_only:
        if live.wall:
            l_walls = _live_to_golden_px(live, tr, live.wall.pixels)
        if live.floor:
            l_floor = _live_to_golden_px(live, tr, live.floor.pixels)
        if live.robot_cm is not None:
            rx, ry = tr.invert_cm(live.robot_cm[0], live.robot_cm[1])
            l_robot = (int(round(rx / ps)), int(round(ry / ps)))

    # Canvas from golden walls/floor only. Entities (charger) and live points
    # may sit far outside after a bad warp — never let them inflate the image.
    frame_pts: list[tuple[float, float]] = list(g_walls) + list(g_floor)
    if not frame_pts:
        frame_pts = list(l_walls) + list(l_floor)
    if not frame_pts:
        raise ValueError("nothing to draw")

    xs = [p[0] for p in frame_pts]
    ys = [p[1] for p in frame_pts]
    pad = 8
    minx, maxx = min(xs) - pad, max(xs) + pad
    miny, maxy = min(ys) - pad, max(ys) + pad
    # Room outlines may extend a little past walls; expand frame modestly only.
    if rooms:
        for room in rooms:
            for p in room.get("polygon_cm") or []:
                rx, ry = float(p[0]) / ps, float(p[1]) / ps
                if minx - 40 <= rx <= maxx + 40 and miny - 40 <= ry <= maxy + 40:
                    minx, maxx = min(minx, rx - pad), max(maxx, rx + pad)
                    miny, maxy = min(miny, ry - pad), max(maxy, ry + pad)
    gw, gh = maxx - minx + 1, maxy - miny + 1

    use_scale = float(scale)
    if max_side is None:
        max_side = 900.0
    if max_side > 0 and gw > 0 and gh > 0:
        use_scale = min(use_scale, max_side / gw, max_side / gh)

    w, h = max(1, int(gw * use_scale)), max(1, int(gh * use_scale))
    # Hard safety: never allocate multi-megapixel preview tiles.
    if w * h > 2_000_000:
        shrink = math.sqrt(2_000_000 / (w * h))
        use_scale *= shrink
        w, h = max(1, int(gw * use_scale)), max(1, int(gh * use_scale))
    img = Image.new("RGB", (w, h), _hex_ok(PALETTE["background"]))
    px = img.load()

    def put(pt: tuple[float, float], color: tuple[int, int, int], radius: int = 0) -> None:
        # HA card: y increases downward — do not flip axes.
        x = int((pt[0] - minx) * use_scale)
        y = int((pt[1] - miny) * use_scale)
        if not (-radius <= x < w + radius and -radius <= y < h + radius):
            return
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                xx, yy = x + dx, y + dy
                if 0 <= xx < w and 0 <= yy < h:
                    px[xx, yy] = color

    for p in g_floor:
        put(p, PALETTE["golden_floor"])
    for p in g_walls:
        put(p, PALETTE["golden_wall"])
    for p in l_floor:
        put(p, PALETTE["live_floor"])
    for p in l_walls:
        put(p, PALETTE["live_wall"])
    if l_robot is not None:
        put(l_robot, PALETTE["robot"], radius=3)
    if golden.charger_cm is not None:
        put(
            (golden.charger_cm[0] / ps, golden.charger_cm[1] / ps),
            PALETTE["charger"],
            radius=3,
        )

    draw = ImageDraw.Draw(img)
    if rooms:
        strokes = PALETTE["room_strokes"]
        for i, room in enumerate(rooms):
            poly = room.get("polygon_cm") or []
            if len(poly) < 3:
                continue
            pts = [
                (
                    int((p[0] / ps - minx) * use_scale),
                    int((p[1] / ps - miny) * use_scale),
                )
                for p in poly
            ]
            color = strokes[i % len(strokes)]
            draw.polygon(pts, outline=color)
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            name = str(room.get("label") or room.get("name") or room.get("id") or "")
            if name:
                draw.text((cx - 18, cy - 6), name[:14], fill=color)

    banner_h = 28
    draw.rectangle([0, 0, w, banner_h], fill=PALETTE["banner"])
    bits = [title] if title else []
    if not golden_only:
        bits.append(f"dx={dx_cm:.1f} dy={dy_cm:.1f} θ={theta_deg:.2f}°")
        if conf is not None:
            bits.append(f"conf={conf:.3f}")
    bits.append("HA y-down")
    draw.text((8, 7), "  ".join(b for b in bits if b), fill=PALETTE["text"])
    return img


def render_sheet(
    tiles: Sequence[Image.Image], *, cols: int = 5
) -> Image.Image:
    if not tiles:
        raise ValueError("no tiles")
    cols = max(1, int(cols))
    rows = int(math.ceil(len(tiles) / cols))
    tw = max(t.size[0] for t in tiles)
    th = max(t.size[1] for t in tiles)
    sheet = Image.new("RGB", (cols * tw, rows * th), PALETTE["banner"])
    for i, tile in enumerate(tiles):
        r, c = divmod(i, cols)
        ox = c * tw + (tw - tile.size[0]) // 2
        oy = r * th + (th - tile.size[1]) // 2
        sheet.paste(tile, (ox, oy))
    return sheet


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--golden", type=Path, required=True)
    p.add_argument("--live", type=Path, default=None)
    p.add_argument("--rooms", type=Path, default=None, help="Optional rooms.json")
    p.add_argument("--transform", type=Path, action="append", default=[])
    p.add_argument("--dx", type=float, default=None)
    p.add_argument("--dy", type=float, default=None)
    p.add_argument("--theta-deg", type=float, default=None)
    p.add_argument("--title", type=str, default="")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--scale", type=float, default=2.0)
    p.add_argument(
        "--max-side",
        type=float,
        default=900.0,
        help="Cap longest image side in pixels (default 900). Use 0 to disable.",
    )
    p.add_argument("--sheet", action="store_true", help="Contact sheet of transforms")
    p.add_argument("--cols", type=int, default=5)
    p.add_argument("--golden-only", action="store_true")
    args = p.parse_args(argv)

    golden = _load_map(args.golden)
    live = _load_map(args.live) if args.live and not args.golden_only else None
    if not args.golden_only and live is None:
        raise SystemExit("--live required unless --golden-only")

    rooms = None
    if args.rooms:
        rooms = json.loads(args.rooms.read_text(encoding="utf-8"))
        if not isinstance(rooms, list):
            raise SystemExit("--rooms must be a JSON list")

    poses: list[tuple[float, float, float, str, float | None]] = []
    if args.golden_only:
        poses.append((0.0, 0.0, 0.0, args.title or "golden only", None))
    elif args.transform:
        for path in args.transform:
            tf = _load_transform(path)
            label = str(
                tf.get("label")
                or tf.get("name")
                or args.title
                or path.stem
            )
            conf = tf.get("confidence")
            poses.append(
                (
                    float(tf["dx_cm"]),
                    float(tf["dy_cm"]),
                    float(tf["theta_deg"]),
                    label,
                    float(conf) if conf is not None else None,
                )
            )
    else:
        dx, dy, th, label = _pose_from_args(args.dx, args.dy, args.theta_deg)
        poses.append((dx, dy, th, args.title or label, None))

    tiles: list[Image.Image] = []
    tile_max = args.max_side
    if args.sheet and tile_max is None:
        tile_max = 260.0
    for dx, dy, th, label, conf in poses:
        tiles.append(
            render_overlay(
                golden,
                live,
                dx_cm=dx,
                dy_cm=dy,
                theta_deg=th,
                title=label,
                rooms=rooms,
                golden_only=args.golden_only,
                scale=args.scale,
                max_side=tile_max,
                conf=conf,
            )
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.sheet or len(tiles) > 1:
        img = render_sheet(tiles, cols=args.cols)
    else:
        img = tiles[0]
    img.save(args.out)
    print(f"wrote {args.out} ({img.size[0]}x{img.size[1]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
