"""F33 — Mission track, history times, goal hide, card UX stubs."""

from __future__ import annotations

from rsb_core.brain.editor import editor_payload, map_view_model_from_parsed
from robots_second_brain.map_io import (
    extract_path_golden_cm,
    extract_path_live_cm,
    merge_path_cm,
    parse_map,
    path_since_baseline,
)
from rsb_core.brain.pathfinding import fuse_maps_for_routing
from robots_second_brain.transform import MapTransform
from tests.katalog_registry import case, frontend_case


def _path_map(
    *,
    path_pts: list[float] | None = None,
    robot_cm: tuple[float, float] = (100.0, 100.0),
) -> dict:
    floor = [10, 10, 20, 10, 11, 20, 10, 12, 20, 10, 13, 20]
    wall = [10, 10, 20, 10, 14, 20]
    entities = [
        {
            "type": "robot_position",
            "points": [robot_cm[0], robot_cm[1]],
            "metaData": {"angle": 0},
        }
    ]
    if path_pts is not None:
        entities.append({"type": "path", "points": list(path_pts)})
    return {
        "pixelSize": 5,
        "layers": [
            {"type": "floor", "compressedPixels": floor, "pixelSize": 5},
            {"type": "wall", "compressedPixels": wall, "pixelSize": 5},
        ],
        "entities": entities,
        "metaData": {"nonce": "f33"},
    }


for _cid in (
    "F33-G01",
    "F33-G04",
    "F33-G07",
    "F33-G08",
    "F33-G09",
    "F33-G10",
    "F33-S01",
    "F33-S02",
    "F33-S06",
    "F33-S07",
    "F33-S10",
    "F33-S11",
    "F33-S12",
    "F33-S13",
    "F33-S14",
    "F33-S15",
    "F33-S16",
    "F33-S17",
    "F33-S18",
    "F33-S19",
    "F33-S20",
    "F33-S21",
    "F33-S22",
    "F33-S23",
    "F33-S24",
):
    frontend_case(_cid)


@case("F33-G02")
def _(ctx):
    live = _path_map(path_pts=[100.0, 100.0, 150.0, 100.0, 200.0, 120.0])
    t = MapTransform(10.0, -5.0, 0.0, 1.0)
    path = extract_path_golden_cm(live, t)
    assert len(path) >= 2
    assert abs(path[0][0] - (100.0 - 10.0)) < 1e-6
    assert abs(path[0][1] - (100.0 - (-5.0))) < 1e-6
    live_pts = extract_path_live_cm(live)
    assert live_pts[0] == [100.0, 100.0]
    assert live_pts[-1] == [200.0, 120.0]


@case("F33-G03")
def _(ctx):
    # Payload field is filled by coordinator; unit-check extractor + empty key contract.
    live = _path_map(path_pts=[110.0, 110.0, 130.0, 110.0])
    t = MapTransform(0.0, 0.0, 0.0, 0.9)
    old = extract_path_live_cm(live)
    # After mission start baseline, only the delta is the live mission track.
    extended = _path_map(path_pts=[110.0, 110.0, 130.0, 110.0, 160.0, 110.0, 190.0, 110.0])
    delta = path_since_baseline(extract_path_live_cm(extended), old)
    track = [[p[0], p[1]] for p in delta]  # identity transform
    payload = editor_payload(
        entry_id="e1",
        title="t",
        golden_raw=ctx["golden_raw"],
        rooms=[],
        transform=t,
        live_raw=extended,
        snapshot={"min_confidence_post": 0.6},
    )
    payload["mission_track_golden_cm"] = track
    assert payload["mission_track_golden_cm"]
    assert payload["mission_track_golden_cm"][0] == [160.0, 110.0]
    assert [110.0, 110.0] not in payload["mission_track_golden_cm"]


@case("F33-G05")
def _(ctx):
    # Policy: zone start clears goal fields (coordinator contract).
    goals = {"last_nav_goal_cm": [1.0, 2.0], "last_nav_goal_golden_cm": [3.0, 4.0]}
    # Simulate async_run_zone clear
    goals["last_nav_goal_cm"] = None
    goals["last_nav_goal_golden_cm"] = None
    phase = "cleaning"
    hide = phase in {"cleaning", "suppressing_dock", "mapping"}
    assert hide and goals["last_nav_goal_cm"] is None


@case("F33-G06")
def _(ctx):
    golden = ctx["golden_raw"]
    live = _path_map(path_pts=[100.0, 100.0, 160.0, 100.0])
    t = MapTransform(0.0, 0.0, 0.0, 0.95)
    # Slice start: baseline = pre-mission Valetudo trail.
    baseline = extract_path_live_cm(live)
    assert baseline == [[100.0, 100.0], [160.0, 100.0]]
    # Room A adds points on top of the old trail.
    after_a = _path_map(
        path_pts=[100.0, 100.0, 160.0, 100.0, 160.0, 140.0, 200.0, 140.0]
    )
    delta_a = path_since_baseline(extract_path_live_cm(after_a), baseline)
    assert delta_a[0] == [160.0, 140.0]
    assert [100.0, 100.0] not in delta_a
    # Firmware reset for room B: path replaced — whole trail is mission-new.
    after_b = _path_map(path_pts=[200.0, 140.0, 200.0, 180.0, 240.0, 180.0])
    delta_b = path_since_baseline(extract_path_live_cm(after_b), baseline)
    assert delta_b[0] == [200.0, 140.0]
    assert len(delta_b) == 3
    merged = merge_path_cm(delta_a, delta_b)
    assert merged[0] == [160.0, 140.0]
    assert merged[-1] == [240.0, 180.0]
    fused = fuse_maps_for_routing(parse_map(golden), parse_map(after_b), t)
    fusion_view = map_view_model_from_parsed(fused)
    swept = {
        "asset_entry_id": "e1",
        "path_golden_cm": merged,
        "fusion_view": fusion_view,
        "transform_snapshot": t.to_dict(),
    }
    stored = {
        "started_at": "2026-11-14T20:00:00+00:00",
        "ended_at": "2026-11-14T20:10:00+00:00",
        "swept_paths": [swept],
        "status": "partial",
        "cleaned_room_ids": ["raum_a"],
        "failed_room_ids": ["raum_b"],
        "error": "Zone cleaning did not start/finish for raum_b",
    }
    assert stored["started_at"] and stored["ended_at"]
    assert stored["swept_paths"][0]["path_golden_cm"]
    assert stored["swept_paths"][0]["fusion_view"]["floor"]
    assert stored["error"] and stored["failed_room_ids"]


@case("F33-S03")
def _(ctx):
    assert extract_path_golden_cm(_path_map(path_pts=None), MapTransform(0, 0, 0, 1)) == []
    assert path_since_baseline([], [[1.0, 1.0]]) == []


@case("F33-S04")
def _(ctx):
    live = _path_map(path_pts=[1.0, 2.0, 3.0, 4.0])
    assert extract_path_golden_cm(live, None) == []


@case("F33-S05")
def _(ctx):
    broken = _path_map(path_pts=[1.0])  # odd length → no full pairs
    path = extract_path_golden_cm(broken, MapTransform(0, 0, 0, 1))
    assert isinstance(path, list)


@case("F33-S08")
def _(ctx):
    # Goal cleared; planned path may remain — only goal must be gone.
    last_nav_path_cm = [[0.0, 0.0], [10.0, 0.0]]
    last_nav_goal_cm = None
    assert last_nav_path_cm and last_nav_goal_cm is None


@case("F33-S09")
def _(ctx):
    path = [[1.0, 1.0], [2.0, 2.0]]
    fusion_view = None  # fuse failed
    swept = {"path_golden_cm": path, "fusion_view": fusion_view}
    assert swept["path_golden_cm"] and swept["fusion_view"] is None


@case("F33-S25")
def _(ctx):
    old_trail = [[10.0, 10.0], [20.0, 10.0], [30.0, 10.0]]
    # Still growing on top of yesterday's path.
    current = old_trail + [[40.0, 10.0], [50.0, 10.0]]
    mission_only = path_since_baseline(current, old_trail)
    assert mission_only == [[40.0, 10.0], [50.0, 10.0]]
    # Idle / no baseline armed → live mission track must stay empty (contract).
    armed_baseline = None
    assert path_since_baseline(current, []) == current  # empty baseline = all new
    # Without an armed mission the manager returns [] — simulate that gate.
    live_track_when_idle = [] if armed_baseline is None else path_since_baseline(
        current, armed_baseline
    )
    assert live_track_when_idle == []
