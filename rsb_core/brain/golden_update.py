"""Atomic golden-map rollover: match old→new, prune clutter, transform assets."""

from __future__ import annotations

import copy
import math
from dataclasses import replace
from typing import Any

from rsb_core.brain.map_io import parse_map
from rsb_core.brain.matcher import match_maps
from rsb_core.brain.pathfinding import fuse_maps_for_golden_update
from rsb_core.brain.transform import MapTransform
from rsb_core.brain.zones import Room


class GoldenUpdateAbort(Exception):
    """Rollover aborted; caller must keep the previous golden dataset."""


def transform_polygon_cm(
    polygon: list[list[float]],
    transform: MapTransform,
) -> list[list[float]]:
    out: list[list[float]] = []
    for vertex in polygon:
        if len(vertex) < 2:
            raise GoldenUpdateAbort(f"invalid polygon vertex: {vertex}")
        x, y = transform.apply_cm(float(vertex[0]), float(vertex[1]))
        out.append([x, y])
    return out


def transform_room(room: Room, transform: MapTransform) -> Room:
    """Map one room (and legacy extra polygons) from old-golden into new-golden cm."""
    meta = dict(room.meta)
    extras = meta.get("legacy_extra_polygons")
    if extras:
        meta["legacy_extra_polygons"] = [
            transform_polygon_cm([list(map(float, p)) for p in poly], transform)
            for poly in extras
        ]
    return replace(
        room,
        polygon_cm=transform_polygon_cm(room.polygon_cm, transform),
        meta=meta,
    )


def transform_path_cm(
    path: list[list[float]],
    transform: MapTransform,
) -> list[list[float]]:
    return transform_polygon_cm(path, transform) if path else []


def _compress_runs(pixels: set[tuple[int, int]] | list[tuple[int, int]]) -> list[int]:
    if not pixels:
        return []
    by_row: dict[int, list[int]] = {}
    for x, y in pixels:
        by_row.setdefault(y, []).append(x)
    out: list[int] = []
    for y in sorted(by_row):
        xs = sorted(set(by_row[y]))
        start = xs[0]
        prev = xs[0]
        for x in xs[1:]:
            if x == prev + 1:
                prev = x
                continue
            out.extend([start, y, prev - start + 1])
            start = prev = x
        out.extend([start, y, prev - start + 1])
    return out


def _dilate(pixels: set[tuple[int, int]], radius_px: int) -> set[tuple[int, int]]:
    if radius_px <= 0:
        return set(pixels)
    out: set[tuple[int, int]] = set()
    for x, y in pixels:
        for dy in range(-radius_px, radius_px + 1):
            for dx in range(-radius_px, radius_px + 1):
                out.add((x + dx, y + dy))
    return out


def _project_pixels_to_live(
    pixels: list[tuple[int, int]],
    *,
    pixel_size: int,
    transform: MapTransform,
) -> set[tuple[int, int]]:
    """Project golden-frame pixels into the live/new map pixel grid."""
    ps = float(pixel_size)
    out: set[tuple[int, int]] = set()
    cos_t = math.cos(transform.theta_rad)
    sin_t = math.sin(transform.theta_rad)
    for x, y in pixels:
        gx_cm = x * ps
        gy_cm = y * ps
        lx_cm = cos_t * gx_cm - sin_t * gy_cm + transform.dx_cm
        ly_cm = sin_t * gx_cm + cos_t * gy_cm + transform.dy_cm
        out.add((int(round(lx_cm / ps)), int(round(ly_cm / ps))))
    return out


def prune_live_map_clutter(
    live_raw: dict[str, Any],
    old_golden_raw: dict[str, Any],
    old_to_new: MapTransform,
    *,
    wall_agree_radius_px: int = 2,
) -> dict[str, Any]:
    """Build a cleaned golden candidate from live by deleting ghost walls (F01).

    Policy:
    - Floor comes from live (exploration growth is kept).
    - Walls in newly explored regions (outside the old map) are kept.
    - Walls that agree with the transformed old wall layer are kept.
    - Walls that land on former free floor are dropped as clutter.
    """
    if wall_agree_radius_px < 0:
        raise ValueError("wall_agree_radius_px must be >= 0")

    live = parse_map(live_raw)
    old = parse_map(old_golden_raw)
    if live.pixel_size != old.pixel_size:
        raise GoldenUpdateAbort(
            f"pixelSize mismatch during clutter prune: "
            f"old={old.pixel_size} live={live.pixel_size}"
        )
    if not live.wall:
        return copy.deepcopy(live_raw)

    ps = live.pixel_size
    old_floor = set(old.floor.pixels) if old.floor else set()
    old_wall = set(old.wall.pixels) if old.wall else set()
    old_floor_live = _project_pixels_to_live(
        list(old_floor), pixel_size=ps, transform=old_to_new
    )
    old_wall_live = _project_pixels_to_live(
        list(old_wall), pixel_size=ps, transform=old_to_new
    )
    old_known = _dilate(old_floor_live | old_wall_live, 1)
    old_wall_agree = _dilate(old_wall_live, wall_agree_radius_px)

    kept_walls: set[tuple[int, int]] = set()
    dropped = 0
    for cell in live.wall.pixels:
        if cell not in old_known:
            kept_walls.add(cell)  # newly explored
        elif cell in old_wall_agree:
            kept_walls.add(cell)  # agrees with previous walls
        else:
            # Wall on former free floor → clutter / furniture ghost.
            dropped += 1

    cleaned = copy.deepcopy(live_raw)
    for layer in cleaned.get("layers") or []:
        if layer.get("type") != "wall":
            continue
        layer["compressedPixels"] = _compress_runs(kept_walls)
        layer["pixels"] = []
        dims = layer.setdefault("dimensions", {})
        dims["pixelCount"] = len(kept_walls)
        meta = layer.setdefault("metaData", {})
        meta["pruned_wall_pixels"] = dropped
    return cleaned


def fused_map_to_raw(
    template_raw: dict[str, Any],
    fused_floor: set[tuple[int, int]],
    fused_wall: set[tuple[int, int]],
    *,
    fusion_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write fused floor/wall pixels into a ValetudoMap JSON (live template)."""
    cleaned = copy.deepcopy(template_raw)
    saw_floor = False
    saw_wall = False
    layers = list(cleaned.get("layers") or [])
    for layer in layers:
        ltype = layer.get("type")
        if ltype == "floor":
            layer["compressedPixels"] = _compress_runs(fused_floor)
            layer["pixels"] = []
            dims = layer.setdefault("dimensions", {})
            dims["pixelCount"] = len(fused_floor)
            meta = layer.setdefault("metaData", {})
            if fusion_meta:
                meta.update(fusion_meta)
            saw_floor = True
        elif ltype == "wall":
            layer["compressedPixels"] = _compress_runs(fused_wall)
            layer["pixels"] = []
            dims = layer.setdefault("dimensions", {})
            dims["pixelCount"] = len(fused_wall)
            meta = layer.setdefault("metaData", {})
            if fusion_meta:
                meta.update(fusion_meta)
            saw_wall = True
    if not saw_floor:
        layers.insert(
            0,
            {
                "type": "floor",
                "compressedPixels": _compress_runs(fused_floor),
                "pixels": [],
                "dimensions": {"pixelCount": len(fused_floor)},
                "metaData": dict(fusion_meta or {}),
            },
        )
    if not saw_wall:
        layers.append(
            {
                "type": "wall",
                "compressedPixels": _compress_runs(fused_wall),
                "pixels": [],
                "dimensions": {"pixelCount": len(fused_wall)},
                "metaData": dict(fusion_meta or {}),
            }
        )
    cleaned["layers"] = layers
    return cleaned


def plan_golden_rollover(
    *,
    old_golden_raw: dict[str, Any],
    new_golden_raw: dict[str, Any],
    rooms: list[Room],
    nav_path_golden_cm: list[list[float]],
    keep_rooms: bool,
    min_confidence: float,
    prune_clutter: bool = True,
) -> tuple[MapTransform, list[Room], list[list[float]], dict[str, Any]]:
    """Compute old→new transform, fused golden candidate, and migrated assets.

    The committed map is the F31 fusion of old golden + live (in live frame):
    live walls are added, live freespace clears golden occupied cells. Optional
    clutter prune runs on live first so ghost walls on former free floor do not
    re-enter the fusion.

    Returns:
        (old_to_new, rooms_in_new_frame, nav_path_in_new_frame, cleaned_new_raw)
    """
    old_map = parse_map(old_golden_raw)
    new_map = parse_map(new_golden_raw)
    old_to_new = match_maps(old_map, new_map)

    if old_to_new.confidence < min_confidence:
        raise GoldenUpdateAbort(
            f"Golden update match confidence {old_to_new.confidence:.3f} "
            f"below threshold {min_confidence:.3f}; keeping previous golden data"
        )

    live_for_fuse_raw = (
        prune_live_map_clutter(new_golden_raw, old_golden_raw, old_to_new)
        if prune_clutter
        else copy.deepcopy(new_golden_raw)
    )
    live_for_fuse = parse_map(live_for_fuse_raw)
    fused = fuse_maps_for_golden_update(old_map, live_for_fuse, old_to_new)
    fused_floor = set(fused.floor.pixels) if fused.floor else set()
    fused_wall = set(fused.wall.pixels) if fused.wall else set()
    cleaned_raw = fused_map_to_raw(
        live_for_fuse_raw,
        fused_floor,
        fused_wall,
        fusion_meta={"fused_for_golden_update": True},
    )

    if not keep_rooms:
        return old_to_new, [], [], cleaned_raw

    migrated_rooms = [transform_room(room, old_to_new) for room in rooms]
    migrated_nav = transform_path_cm(nav_path_golden_cm, old_to_new)
    return old_to_new, migrated_rooms, migrated_nav, cleaned_raw
