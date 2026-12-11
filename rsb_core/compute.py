"""CPU work the addon runs so Home Assistant only waits for the answer.

Maps arrive as Valetudo JSON. Results go back as plain dicts. Valetudo
credentials never show up here.
"""

from __future__ import annotations

import math
from typing import Any

from rsb_core.brain.editor import editor_payload, map_view_model_from_parsed
from rsb_core.brain.golden_update import GoldenUpdateAbort, plan_golden_rollover
from rsb_core.brain.map_io import parse_map
from rsb_core.brain.matcher import match_maps
from rsb_core.brain.pathfinding import (
    NoPathError,
    clamp_goal_to_room_floor,
    drive_path_from_plan,
    erode_freespace,
    first_live_block_on_golden_path,
    fuse_maps_for_routing,
    furthest_path_point_on_live,
    goal_inside_room_live,
    map_without_forbidden_polygons,
    path_progress_cm,
    plan_golden_backbone,
    plan_goto_waypoints,
    plan_point_goto_sections,
    polygon_centroid,
    remaining_route_blocked,
    robot_radius_px,
    select_rolling_carrot,
    snap_point_to_floor_cm,
)
from rsb_core.brain.session_integrity import check_session_integrity
from rsb_core.brain.transform import MapTransform
from rsb_core.brain.zone_optimizer import (
    neighbor_polygons_for_room,
    optimize_room_zones,
)
from rsb_core.brain.zones import Room
from rsb_core.zone_coverage import (
    CoverageRun,
    FloorWorld,
    RoomShape,
    build_floor_target,
    remainder_label,
)


class ComputeError(Exception):
    def __init__(self, message: str, *, code: str = "error") -> None:
        super().__init__(message)
        self.code = code


def _transform(data: dict[str, Any] | None) -> MapTransform | None:
    if not data:
        return None
    return MapTransform(
        dx_cm=float(data["dx_cm"]),
        dy_cm=float(data["dy_cm"]),
        theta_rad=float(data["theta_rad"]),
        confidence=float(data.get("confidence") or 0.0),
    )


def _transform_out(transform: MapTransform) -> dict[str, float]:
    return transform.to_dict()


def _points(raw: Any) -> list[list[float]]:
    out: list[list[float]] = []
    for item in raw or []:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            out.append([float(item[0]), float(item[1])])
    return out


def run_compute(op: str, body: dict[str, Any] | None) -> dict[str, Any]:
    payload = body or {}
    name = str(op or "").strip().lower()
    if name == "route":
        return _route(payload)
    if name == "zones":
        return _zones(payload)
    if name == "match":
        return _match(payload)
    if name == "golden_rollover":
        return _golden(payload)
    if name == "editor":
        return _editor(payload)
    if name == "coverage_world":
        return _coverage_world(payload)
    if name == "coverage":
        return _coverage(payload)
    if name == "nav":
        return _nav(payload)
    if name == "room_goal":
        return _room_goal(payload)
    if name == "snap_floor":
        return _snap_floor(payload)
    if name == "fusion_view":
        return _fusion_view(payload)
    if name == "session_integrity":
        return _session_integrity(payload)
    raise ComputeError(f"unknown compute op: {op}", code="unknown")


def _route(body: dict[str, Any]) -> dict[str, Any]:
    live_raw = body.get("live")
    if not isinstance(live_raw, dict):
        raise ComputeError("route needs a live map", code="bad_request")
    live = parse_map(live_raw)
    start = body.get("start_cm") or [0, 0]
    goal = body.get("goal_cm") or [0, 0]
    start_cm = (float(start[0]), float(start[1]))
    goal_cm = (float(goal[0]), float(goal[1]))
    spacing = float(120.0 if body.get("spacing_cm") is None else body["spacing_cm"])
    radius = float(15.0 if body.get("robot_radius_cm") is None else body["robot_radius_cm"])
    goal_golden = body.get("goal_golden_cm")
    goal_golden_cm = (
        (float(goal_golden[0]), float(goal_golden[1])) if goal_golden else None
    )
    transform = _transform(body.get("transform"))
    golden_raw = body.get("golden")
    sticky_raw = body.get("sticky_cells_golden") or []
    sticky_cells = [
        (int(c[0]), int(c[1])) for c in sticky_raw if c is not None and len(c) >= 2
    ]
    # Deduplicate sticky cells (F46-S15).
    sticky_seen: set[tuple[int, int]] = set()
    sticky_uniq: list[tuple[int, int]] = []
    for cell in sticky_cells:
        if cell not in sticky_seen:
            sticky_seen.add(cell)
            sticky_uniq.append(cell)
    routing_mode = str(body.get("routing_mode") or "golden_probe")
    try:
        if isinstance(golden_raw, dict) and transform is not None:
            golden = parse_map(golden_raw)
            if routing_mode == "fused":
                live_wps, golden_wps, strategy = plan_point_goto_sections(
                    live,
                    start_cm,
                    goal_cm,
                    golden_map=golden,
                    transform=transform,
                    goal_golden_cm=goal_golden_cm,
                    spacing_cm=spacing,
                    robot_radius_cm=radius,
                    forbidden_live_cm=body.get("forbidden_live_cm") or None,
                    forbidden_golden_cm=body.get("forbidden_golden_cm") or None,
                )
            else:
                live_wps, golden_wps, strategy = plan_golden_backbone(
                    live,
                    start_cm,
                    goal_cm,
                    golden_map=golden,
                    transform=transform,
                    goal_golden_cm=goal_golden_cm,
                    spacing_cm=spacing,
                    robot_radius_cm=radius,
                    forbidden_live_cm=body.get("forbidden_live_cm") or None,
                    forbidden_golden_cm=body.get("forbidden_golden_cm") or None,
                    sticky_cells_golden=sticky_uniq or None,
                )
            drive = drive_path_from_plan(live_wps, golden_wps, transform, goal_cm)
            if goal_golden_cm is None:
                goal_golden_cm = transform.invert_cm(goal_cm[0], goal_cm[1])
            probe = None
            if strategy == "golden_probe" and golden_wps:
                robot_g = transform.invert_cm(start_cm[0], start_cm[1])
                block = first_live_block_on_golden_path(
                    golden_wps,
                    live,
                    transform,
                    robot_radius_cm=radius,
                    robot_golden_cm=robot_g,
                    skip_probed_cells=sticky_uniq or None,
                )
                if block is not None:
                    probe = {
                        "approach_cm": [block.approach_cm[0], block.approach_cm[1]],
                        "beyond_cm": [block.beyond_cm[0], block.beyond_cm[1]],
                        "block_cells_golden": [
                            [c[0], c[1]] for c in block.block_cells_golden
                        ],
                        "path_index": block.path_index,
                    }
        else:
            live_nav = map_without_forbidden_polygons(
                live,
                body.get("forbidden_live_cm") or (),
                keep_cm=[start_cm],
            )
            drive_pts = plan_goto_waypoints(
                live_nav,
                start_cm,
                goal_cm,
                spacing_cm=spacing,
                robot_radius_cm=radius,
            )
            drive = drive_path_from_plan(drive_pts, None, None, goal_cm)
            golden_wps = []
            strategy = "direct_live"
            probe = None
            if goal_golden_cm is None:
                goal_golden_cm = goal_cm
    except NoPathError as exc:
        return {"ok": False, "code": "no_path", "error": str(exc)}
    except ValueError as exc:
        return {"ok": False, "code": "bad_plan", "error": str(exc)}
    out: dict[str, Any] = {
        "ok": True,
        "drive_live_cm": _points(drive),
        "path_golden_cm": _points(golden_wps),
        "strategy": str(strategy),
        "goal_live_cm": [goal_cm[0], goal_cm[1]],
        "goal_golden_cm": [float(goal_golden_cm[0]), float(goal_golden_cm[1])],
        "sticky_cells_golden": [[c[0], c[1]] for c in sticky_uniq],
    }
    if probe is not None:
        out["probe"] = probe
    return out


def _zones(body: dict[str, Any]) -> dict[str, Any]:
    transform = _transform(body.get("transform"))
    if transform is None:
        raise ComputeError("zones need a transform", code="bad_request")
    completed = body.get("completed") or None
    completed_fn = None
    if isinstance(completed, dict) and completed.get("cells") is not None:
        cell_cm = float(completed.get("cell_cm") or 10.0)
        cells = {(int(c[0]), int(c[1])) for c in completed.get("cells") or []}

        def completed_fn(x: float, y: float, _t=transform, _cell=cell_cm, _cells=cells) -> bool:
            gx, gy = _t.invert_cm(x, y)
            return (math.floor(gx / _cell), math.floor(gy / _cell)) in _cells

    foreign = body.get("foreign_polygons_golden")
    forbidden = body.get("forbidden_polygons_golden")
    if body.get("rooms") is not None and foreign is None and forbidden is None:
        foreign, forbidden = neighbor_polygons_for_room(
            [_room_view(item) for item in body.get("rooms") or []],
            str(body.get("room_id") or ""),
            peer_room_ids={str(item) for item in (body.get("peer_room_ids") or [])},
        )
    result = optimize_room_zones(
        body.get("polygon_golden_cm") or [],
        transform,
        foreign_polygons_golden=foreign or None,
        forbidden_polygons_golden=forbidden or None,
        completed_live_cm=completed_fn,
    )
    payload: dict[str, Any] = {
        "ok": True,
        "frame": "live",
        "zones": [
            {"rect_cm": [float(v) for v in rect], "state": "pending"}
            for rect in result.rects
        ],
        "uncovered_cells": int(result.uncovered_cells),
    }
    if completed_fn is not None and not result.rects:
        from rsb_core.zone_coverage import coverage_skip_reason

        skip = coverage_skip_reason(0, int(result.uncovered_cells))
        if skip:
            payload["coverage_skip"] = skip
    if body.get("room_id") is not None:
        payload["room_id"] = body["room_id"]
    if body.get("asset_entry_id") is not None:
        payload["asset_entry_id"] = body["asset_entry_id"]
    return payload


def _match(body: dict[str, Any]) -> dict[str, Any]:
    golden_raw = body.get("golden")
    live_raw = body.get("live")
    if not isinstance(golden_raw, dict) or not isinstance(live_raw, dict):
        raise ComputeError("match needs golden and live maps", code="bad_request")
    # Prefer in-process CUDA/CPU match engine when wall lists are present or buildable.
    embedded = _try_embedded_wall_match(body, golden_raw, live_raw)
    if embedded is not None:
        return embedded
    transform = match_maps(parse_map(golden_raw), parse_map(live_raw))
    return {
        "ok": True,
        "transform": _transform_out(transform),
        "backend": "cpu_matcher",
        "note": "slow CPU fallback — attach a GPU to the brain container",
    }


def _try_embedded_wall_match(
    body: dict[str, Any],
    golden_raw: dict[str, Any],
    live_raw: dict[str, Any],
) -> dict[str, Any] | None:
    """Run gpu_match_service in-process; None → caller uses brain.matcher."""
    import sys
    from pathlib import Path

    payload = body.get("match_payload")
    if not isinstance(payload, dict):
        try:
            golden = parse_map(golden_raw)
            live = parse_map(live_raw)
            if not golden.wall or not live.wall:
                return None
            if golden.pixel_size != live.pixel_size:
                return None
            payload = {
                "pixel_size": int(golden.pixel_size),
                "golden_walls": [[int(x), int(y)] for x, y in golden.wall.pixels],
                "live_walls": [[int(x), int(y)] for x, y in live.wall.pixels],
                "mode": str(body.get("mode") or "particle"),
                "refine": True,
            }
            for key in (
                "n_particles",
                "n_min",
                "max_rounds",
                "score_mode",
                "lf_sigma_px",
                "force_cpu",
            ):
                if key in body:
                    payload[key] = body[key]
            if golden.charger_cm is not None:
                payload["golden_charger_cm"] = [
                    float(golden.charger_cm[0]),
                    float(golden.charger_cm[1]),
                ]
            if live.charger_cm is not None:
                payload["live_charger_cm"] = [
                    float(live.charger_cm[0]),
                    float(live.charger_cm[1]),
                ]
        except Exception:  # noqa: BLE001
            return None
    if not payload.get("golden_walls") or not payload.get("live_walls"):
        return None
    match_dir = Path(__file__).resolve().parents[1] / "gpu_match_service"
    if match_dir.is_dir() and str(match_dir) not in sys.path:
        sys.path.insert(0, str(match_dir))
    try:
        from server import run_match  # type: ignore[import-not-found]
        result = run_match(dict(payload))
    except Exception:  # noqa: BLE001 — fall back to CPU matcher
        return None
    if not isinstance(result, dict):
        return None
    try:
        transform = {
            "dx_cm": float(result["dx_cm"]),
            "dy_cm": float(result["dy_cm"]),
            "theta_rad": float(result["theta_rad"]),
            "confidence": float(result["confidence"]),
        }
    except (KeyError, TypeError, ValueError):
        return None
    out: dict[str, Any] = {
        "ok": True,
        "transform": transform,
        "backend": result.get("backend") or "embedded",
        "mode": result.get("mode") or payload.get("mode"),
    }
    if "elites" in result:
        out["elites"] = result["elites"]
    return out


def _golden(body: dict[str, Any]) -> dict[str, Any]:
    try:
        rooms = [Room.from_storage(item) for item in (body.get("rooms") or [])]
        transform, new_rooms, path, cleaned = plan_golden_rollover(
            old_golden_raw=body["old_golden"],
            new_golden_raw=body["new_golden"],
            rooms=rooms,
            nav_path_golden_cm=body.get("nav_path_golden_cm") or [],
            keep_rooms=bool(body.get("keep_rooms", True)),
            min_confidence=float(body.get("min_confidence") or 0.6),
            prune_clutter=bool(body.get("prune_clutter", True)),
        )
    except GoldenUpdateAbort as exc:
        return {"ok": False, "code": "abort", "error": str(exc)}
    except (KeyError, TypeError, ValueError) as exc:
        raise ComputeError(str(exc), code="bad_request") from exc
    return {
        "ok": True,
        "transform": _transform_out(transform),
        "rooms": [room.to_storage() for room in new_rooms],
        "nav_path_golden_cm": path,
        "cleaned_raw": cleaned,
    }


def _editor(body: dict[str, Any]) -> dict[str, Any]:
    transform = _transform(body.get("transform"))
    rooms = [Room.from_storage(item) for item in (body.get("rooms") or [])]
    payload = editor_payload(
        entry_id=str(body.get("entry_id") or ""),
        title=str(body.get("title") or ""),
        golden_raw=body.get("golden"),
        rooms=rooms,
        transform=transform,
        live_raw=body.get("live"),
        snapshot=dict(body.get("snapshot") or {}),
        vacuum_entity=body.get("vacuum_entity"),
        matched_live_nonce=body.get("matched_live_nonce"),
        fleet=body.get("fleet"),
        missions=body.get("missions"),
    )
    payload["ok"] = True
    return payload


def _coverage_world(body: dict[str, Any]) -> dict[str, Any]:
    """Fuse and erode in the addon. HA only receives the cell sets."""
    transform = _transform(body.get("transform"))
    golden_raw = body.get("golden")
    live_raw = body.get("live")
    if transform is None or not isinstance(golden_raw, dict) or not isinstance(live_raw, dict):
        raise ComputeError("coverage_world needs maps and a transform", code="bad_request")
    golden = parse_map(golden_raw)
    live = parse_map(live_raw)
    if golden.floor is None or live.floor is None:
        return {"ok": False, "code": "no_floor", "error": "map has no floor"}
    fused = fuse_maps_for_routing(golden, live, transform)
    if fused.floor is None:
        return {"ok": False, "code": "no_floor", "error": "fusion has no floor"}
    ps = int(golden.pixel_size)
    wall = set(fused.wall.pixels) if fused.wall else set()
    radius = robot_radius_px(ps, float(body.get("robot_radius_cm") or 15.0))
    walkable = erode_freespace(set(fused.floor.pixels), radius_px=radius, wall=wall)
    robot = body.get("robot_cm")
    if robot and len(robot) >= 2:
        gx, gy = transform.invert_cm(float(robot[0]), float(robot[1]))
        start = [int(math.floor(gx / ps)), int(math.floor(gy / ps))]
    elif walkable:
        seed = next(iter(walkable))
        start = [int(seed[0]), int(seed[1])]
    else:
        return {"ok": False, "code": "no_floor", "error": "nothing walkable"}
    wanted = {str(rid) for rid in (body.get("mission_room_ids") or [])}
    rooms_out = []
    forbidden = []
    for room in body.get("rooms") or []:
        poly = room.get("polygon_cm") or []
        if room.get("forbidden"):
            if len(poly) >= 3:
                forbidden.append(poly)
            continue
        name = str(room.get("room_id") or room.get("name") or "")
        if name in wanted and len(poly) >= 3:
            rooms_out.append({"room_id": name, "polygon_cm": poly})
    # Touch the target builder so a caller can ask for it in the same process.
    if body.get("include_target"):
        world = FloorWorld(
            walkable=set(walkable),
            start=(start[0], start[1]),
            rooms=[RoomShape(item["room_id"], item["polygon_cm"]) for item in rooms_out],
            forbidden_polygons=forbidden,
            cell_cm=float(ps),
        )
        target = build_floor_target(world)
        target_cells = [list(cell) for cell in target.target]
    else:
        target_cells = None
    return {
        "ok": True,
        "cell_cm": float(ps),
        "walkable": [list(cell) for cell in walkable],
        "start": start,
        "rooms": rooms_out,
        "forbidden_polygons": forbidden,
        "target": target_cells,
    }


class _RoomView:
    def __init__(self, item: dict[str, Any]) -> None:
        self.name = str(item.get("name") or item.get("room_id") or "")
        self.polygon_cm = item.get("polygon_cm") or []
        self.forbidden = bool(item.get("forbidden"))


def _room_view(item: Any) -> _RoomView:
    if isinstance(item, dict):
        return _RoomView(item)
    return _RoomView(
        {
            "name": getattr(item, "name", ""),
            "polygon_cm": getattr(item, "polygon_cm", None) or [],
            "forbidden": bool(getattr(item, "forbidden", False)),
        }
    )


def _point_out(point: Any) -> list[float] | None:
    if point is None:
        return None
    return [float(point[0]), float(point[1])]


def _coverage_run(data: dict[str, Any] | None) -> CoverageRun:
    raw = data or {}
    run = CoverageRun(
        cell_cm=float(raw.get("cell_cm") or 10.0),
        max_rounds=int(raw.get("max_rounds") or 8),
        min_edge_cm=float(raw.get("min_edge_cm") or 80.0),
    )
    run.mask.cells = {(int(c[0]), int(c[1])) for c in raw.get("cells") or []}
    run.rounds = int(raw.get("rounds") or 0)
    last = raw.get("last_open")
    run.last_open = None if last is None else int(last)
    inflight = raw.get("inflight")
    run.inflight = inflight if inflight else None
    return run


def _coverage_out(run: CoverageRun) -> dict[str, Any]:
    return {
        "cell_cm": run.cell_cm,
        "cells": [list(cell) for cell in run.mask.cells],
        "rounds": run.rounds,
        "last_open": run.last_open,
        "inflight": run.inflight,
        "max_rounds": run.max_rounds,
        "min_edge_cm": run.min_edge_cm,
    }


def _world_from(body: dict[str, Any]) -> FloorWorld:
    start = body.get("start") or [0, 0]
    return FloorWorld(
        walkable={(int(c[0]), int(c[1])) for c in body.get("walkable") or []},
        start=(int(start[0]), int(start[1])),
        rooms=[
            RoomShape(str(item.get("room_id") or ""), item.get("polygon_cm") or [])
            for item in body.get("rooms") or []
        ],
        forbidden_polygons=list(body.get("forbidden_polygons") or []),
        cell_cm=float(body.get("cell_cm") or 10.0),
    )


def _decision_out(decision: Any, run: CoverageRun) -> dict[str, Any]:
    return {
        "ok": True,
        "needs_more": bool(decision.needs_more),
        "reason": decision.reason,
        "room_ids": list(decision.room_ids),
        "open_count": int(decision.open_count),
        "label": remainder_label(decision),
        "run": _coverage_out(run),
    }


def _coverage(body: dict[str, Any]) -> dict[str, Any]:
    """Mission coverage decisions. The mask travels with the request."""
    action = str(body.get("action") or "")
    run = _coverage_run(body.get("run"))
    rects = body.get("rects") or []
    if action == "arm_zone":
        run.arm_zone(rects)
        return {"ok": True, "run": _coverage_out(run)}
    if action == "abort_zone":
        run.abort_zone()
        return {"ok": True, "run": _coverage_out(run)}
    if action == "commit_success":
        transform = _transform(body.get("transform"))
        if transform is None:
            raise ComputeError("commit_success needs a transform", code="bad_request")
        walkable = {(int(c[0]), int(c[1])) for c in body.get("walkable") or []}
        added = run.commit_success(rects, transform, walkable)
        return {"ok": True, "added": added, "run": _coverage_out(run)}
    if action == "gap_if_stamped":
        transform = _transform(body.get("transform"))
        world = _world_from(body.get("world") or {})
        if transform is None:
            raise ComputeError("gap_if_stamped needs a transform", code="bad_request")
        gap = run.gap_if_stamped(
            build_floor_target(world).target,
            rects,
            transform,
            world.walkable,
        )
        return {"ok": True, "gap": bool(gap), "run": _coverage_out(run)}
    if action == "follow_up":
        world = _world_from(body.get("world") or {})
        decision = run.follow_up(build_floor_target(world), world.rooms)
        return _decision_out(decision, run)
    raise ComputeError(f"unknown coverage action: {action}", code="unknown")


def _nav(body: dict[str, Any]) -> dict[str, Any]:
    """Carrot, blockage and progress along a route. Planning is the route op."""
    kind = str(body.get("kind") or "")
    live_raw = body.get("live")
    live = parse_map(live_raw) if isinstance(live_raw, dict) else None
    path = [(float(p[0]), float(p[1])) for p in body.get("path_cm") or []]
    robot_raw = body.get("robot_cm") or [0.0, 0.0]
    robot = (float(robot_raw[0]), float(robot_raw[1]))
    if live is not None and body.get("forbidden_live_cm"):
        live = map_without_forbidden_polygons(
            live,
            body.get("forbidden_live_cm") or (),
            keep_cm=[robot],
        )
    radius = float(15.0 if body.get("robot_radius_cm") is None else body["robot_radius_cm"])
    if kind == "blocked":
        if live is None:
            raise ComputeError("nav blocked needs a live map", code="bad_request")
        return {
            "ok": True,
            "blocked": remaining_route_blocked(
                live, robot, path, robot_radius_cm=radius
            ),
        }
    if kind == "carrot":
        if live is None:
            raise ComputeError("nav carrot needs a live map", code="bad_request")
        goal_raw = body.get("goal_cm")
        goal = (float(goal_raw[0]), float(goal_raw[1])) if goal_raw else None
        point = select_rolling_carrot(
            path,
            robot,
            live,
            robot_radius_cm=radius,
            min_lead_cm=float(body.get("min_lead_cm") or 0.0),
            goal_cm=goal,
            arrival_cm=float(body.get("arrival_cm") or 45.0),
        )
        return {"ok": True, "point": _point_out(point)}
    if kind == "furthest":
        if live is None:
            raise ComputeError("nav furthest needs a live map", code="bad_request")
        return {
            "ok": True,
            "point": _point_out(
                furthest_path_point_on_live(path, live, robot_radius_cm=radius)
            ),
        }
    if kind == "progress":
        if len(robot_raw) < 2 or not path:
            return {"ok": True, "progress_cm": 0.0}
        return {"ok": True, "progress_cm": float(path_progress_cm(path, robot))}
    if kind == "live_block":
        if live is None:
            raise ComputeError("nav live_block needs a live map", code="bad_request")
        transform = _transform(body.get("transform"))
        path_golden = [
            (float(p[0]), float(p[1])) for p in body.get("path_golden_cm") or []
        ]
        if transform is None or not path_golden:
            return {"ok": True, "probe": None}
        sticky_raw = body.get("sticky_cells_golden") or []
        sticky = [
            (int(c[0]), int(c[1])) for c in sticky_raw if c is not None and len(c) >= 2
        ]
        robot_g = None
        if body.get("robot_golden_cm") and len(body["robot_golden_cm"]) >= 2:
            rg = body["robot_golden_cm"]
            robot_g = (float(rg[0]), float(rg[1]))
        elif transform is not None:
            robot_g = transform.invert_cm(robot[0], robot[1])
        block = first_live_block_on_golden_path(
            path_golden,
            live,
            transform,
            robot_radius_cm=radius,
            approach_standoff_cm=float(
                body.get("approach_standoff_cm")
                if body.get("approach_standoff_cm") is not None
                else 25.0
            ),
            beyond_distance_cm=float(
                body.get("beyond_distance_cm")
                if body.get("beyond_distance_cm") is not None
                else 45.0
            ),
            robot_golden_cm=robot_g,
            skip_probed_cells=sticky or None,
        )
        if block is None:
            return {"ok": True, "probe": None}
        return {
            "ok": True,
            "probe": {
                "approach_cm": [block.approach_cm[0], block.approach_cm[1]],
                "beyond_cm": [block.beyond_cm[0], block.beyond_cm[1]],
                "block_cells_golden": [
                    [c[0], c[1]] for c in block.block_cells_golden
                ],
                "path_index": block.path_index,
            },
        }
    raise ComputeError(f"unknown nav kind: {kind}", code="unknown")


def _room_goal(body: dict[str, Any]) -> dict[str, Any]:
    live_raw = body.get("live")
    if not isinstance(live_raw, dict):
        raise ComputeError("room_goal needs a live map", code="bad_request")
    live = parse_map(live_raw)
    polygon = body.get("polygon") or []
    preferred_raw = body.get("preferred")
    if preferred_raw:
        preferred = (float(preferred_raw[0]), float(preferred_raw[1]))
    else:
        preferred = polygon_centroid(polygon)
    mode = str(body.get("mode") or "navigate")
    if mode == "mission":
        try:
            goal = goal_inside_room_live(
                live, polygon, require_floor=bool(live.floor)
            )
        except ValueError:
            goal = polygon_centroid(polygon)
        return {"ok": True, "point": _point_out(goal)}
    try:
        goal = clamp_goal_to_room_floor(
            live, polygon, preferred, require_floor=bool(live.floor)
        )
    except ValueError:
        try:
            goal = goal_inside_room_live(live, polygon, require_floor=False)
        except ValueError:
            goal = preferred
    return {"ok": True, "point": _point_out(goal)}


def _snap_floor(body: dict[str, Any]) -> dict[str, Any]:
    live_raw = body.get("live")
    if not isinstance(live_raw, dict):
        raise ComputeError("snap_floor needs a live map", code="bad_request")
    live = parse_map(live_raw)
    radius = int(body.get("max_radius") or 80)
    points = []
    for item in body.get("points") or []:
        snapped = snap_point_to_floor_cm(
            live, (float(item[0]), float(item[1])), max_radius=radius
        )
        points.append(_point_out(snapped))
    return {"ok": True, "points": points}


def _fusion_view(body: dict[str, Any]) -> dict[str, Any]:
    transform = _transform(body.get("transform"))
    golden_raw = body.get("golden")
    live_raw = body.get("live")
    if transform is None or not isinstance(golden_raw, dict) or not isinstance(live_raw, dict):
        raise ComputeError("fusion_view needs maps and a transform", code="bad_request")
    fused = fuse_maps_for_routing(parse_map(golden_raw), parse_map(live_raw), transform)
    return {"ok": True, "fusion_view": map_view_model_from_parsed(fused)}


def _session_integrity(body: dict[str, Any]) -> dict[str, Any]:
    live_raw = body.get("live")
    if not isinstance(live_raw, dict):
        raise ComputeError("session_integrity needs a live map", code="bad_request")
    live = parse_map(live_raw)
    golden = None
    golden_raw = body.get("golden")
    if isinstance(golden_raw, dict):
        golden = parse_map(golden_raw)
    robot = body.get("robot_cm")
    robot_cm = (
        (float(robot[0]), float(robot[1]))
        if robot is not None and len(robot) >= 2
        else live.robot_cm
    )
    live_chargers = list(live.chargers_cm)
    if live.charger_cm is not None and live.charger_cm not in live_chargers:
        live_chargers.insert(0, live.charger_cm)
    golden_chargers: list[tuple[float, float]] = []
    if golden is not None:
        golden_chargers = list(golden.chargers_cm)
        if golden.charger_cm is not None and golden.charger_cm not in golden_chargers:
            golden_chargers.insert(0, golden.charger_cm)
    override_live = body.get("live_chargers_cm")
    if override_live is not None:
        live_chargers = [
            (float(p[0]), float(p[1]))
            for p in override_live
            if p is not None and len(p) >= 2
        ]
    override_golden = body.get("golden_chargers_cm")
    if override_golden is not None:
        golden_chargers = [
            (float(p[0]), float(p[1]))
            for p in override_golden
            if p is not None and len(p) >= 2
        ]
    transform = _transform(body.get("transform"))
    kwargs: dict[str, Any] = {
        "robot_cm": robot_cm,
        "live_chargers_cm": live_chargers,
        "golden_chargers_cm": golden_chargers,
        "transform": transform,
        "status_value": body.get("status_value"),
        "status_flag": body.get("status_flag"),
    }
    if body.get("docked_away_cm") is not None:
        kwargs["docked_away_cm"] = float(body["docked_away_cm"])
    if body.get("dock_disagree_cm") is not None:
        kwargs["dock_disagree_cm"] = float(body["dock_disagree_cm"])
    try:
        result = check_session_integrity(**kwargs)
    except ValueError as err:
        raise ComputeError(str(err), code="bad_request") from err
    out = result.to_dict()
    out["ok"] = True
    out["integrity_ok"] = result.ok
    return out
