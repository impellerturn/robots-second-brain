#!/usr/bin/env python3
"""Build the Lovelace-card payload used for public screenshots.

The map, rooms and alignment come from the synthetic ``full_map`` fixture.
Labels are the neutral room names. Nothing from a real dwelling is read.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rsb_core.brain.editor import editor_payload
from rsb_core.brain.transform import MapTransform
from rsb_core.brain.zones import Room

FIXTURE = ROOT / "testdata" / "synthetic" / "full_map"
OUT = ROOT / "frontend" / "harness" / "showcase-payload.json"

LABELS = {
    "room_a": "Room A",
    "hall": "Hall",
    "room_b": "Room B",
    "room_blocked": "Keep-out",
}


def _centroid(polygon: list[list[float]]) -> list[float]:
    n = len(polygon) or 1
    return [sum(p[0] for p in polygon) / n, sum(p[1] for p in polygon) / n]


def main() -> None:
    golden = json.loads((FIXTURE / "golden_map.json").read_text())
    live = json.loads((FIXTURE / "live_map.json").read_text())
    raw_rooms = json.loads((FIXTURE / "rooms.json").read_text())
    tf = json.loads((FIXTURE / "transform.json").read_text())
    rooms = []
    for item in raw_rooms:
        item = dict(item)
        item["label"] = LABELS.get(item["name"], item.get("label") or item["name"])
        rooms.append(Room.from_storage(item))
    transform = MapTransform(
        dx_cm=float(tf["dx_cm"]),
        dy_cm=float(tf["dy_cm"]),
        theta_rad=float(tf["theta_rad"]),
        confidence=0.92,
    )
    snapshot = {
        "confidence": 0.92,
        "dx_cm": transform.dx_cm,
        "dy_cm": transform.dy_cm,
        "theta_deg": transform.theta_deg,
        "has_previous_golden": True,
        "min_confidence_post": 0.6,
        "navigation": {"status": "idle"},
    }
    payload = editor_payload(
        entry_id="showcase",
        title="Synthetic home",
        golden_raw=golden,
        rooms=rooms,
        transform=transform,
        live_raw=live,
        snapshot=snapshot,
    )
    by_name = {room.name: room for room in rooms}
    payload["mission_track_golden_cm"] = [
        _centroid(by_name[name].polygon_cm)
        for name in ("room_a", "hall", "room_b")
        if name in by_name
    ]
    payload["missions"] = {
        "missions": [],
        "history": [],
        "mission_view": {"headline": "Ready", "busy": False},
    }
    payload["fleet"] = [
        {
            "title": "Vacuum",
            "vacuum_state": "docked",
            "session_headline": "Ready",
            "confidence": 0.92,
        }
    ]
    payload["nav_ready"] = True
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    golden_box = payload["golden"]["bbox_px"]
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes), golden bbox {golden_box}")


if __name__ == "__main__":
    main()
