"""Build compact payloads for the Lovelace map editor card."""

from __future__ import annotations

from typing import Any

from rsb_core.brain.map_io import ValetudoMap, parse_map
from rsb_core.brain.pathfinding import fuse_maps_for_routing
from rsb_core.brain.transform import MapTransform
from rsb_core.brain.zones import Room


class LiveOverlayError(ValueError):
    """Live cannot be projected onto golden for overlay."""


def _layer_compressed(raw_map: dict[str, Any], layer_type: str) -> list[int]:
    for layer in raw_map.get("layers") or []:
        if layer.get("type") == layer_type:
            compressed = layer.get("compressedPixels")
            if compressed:
                return list(compressed)
            # Fallback: recompress plain pixels as horizontal runs
            pixels = layer.get("pixels") or []
            pts = [(int(pixels[i]), int(pixels[i + 1])) for i in range(0, len(pixels), 2)]
            return _compress_runs(pts)
    return []


def _compress_runs(pixels: list[tuple[int, int]]) -> list[int]:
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


def map_view_model(raw_map: dict[str, Any]) -> dict[str, Any]:
    parsed = parse_map(raw_map)
    min_x, min_y, max_x, max_y = parsed.bbox_px()
    return {
        "pixel_size": parsed.pixel_size,
        "bbox_px": [min_x, min_y, max_x, max_y],
        "floor": _layer_compressed(raw_map, "floor"),
        "wall": _layer_compressed(raw_map, "wall"),
        "charger_cm": list(parsed.charger_cm) if parsed.charger_cm else None,
    }


def map_view_model_from_parsed(parsed: ValetudoMap) -> dict[str, Any]:
    """Build the card view-model from an already-parsed (e.g. fused) map."""
    min_x, min_y, max_x, max_y = parsed.bbox_px()
    floor_px = list(parsed.floor.pixels) if parsed.floor else []
    wall_px = list(parsed.wall.pixels) if parsed.wall else []
    return {
        "pixel_size": parsed.pixel_size,
        "bbox_px": [min_x, min_y, max_x, max_y],
        "floor": _compress_runs(floor_px),
        "wall": _compress_runs(wall_px),
        "charger_cm": list(parsed.charger_cm) if parsed.charger_cm else None,
    }


def robot_on_golden(
    live: ValetudoMap,
    transform: MapTransform | None,
) -> dict[str, Any] | None:
    """Project live robot pose into golden-map centimeters."""
    if live.robot_cm is None:
        return None
    lx, ly = live.robot_cm
    angle = live.robot_angle_deg
    if transform is None:
        return {
            "x_cm": lx,
            "y_cm": ly,
            "angle_deg": angle,
            "projected": False,
            "note": "no_transform",
        }
    gx, gy = transform.invert_cm(lx, ly)
    # Heading in golden frame: subtract map rotation
    angle_golden = None if angle is None else angle - transform.theta_deg
    return {
        "x_cm": gx,
        "y_cm": gy,
        "angle_deg": angle_golden,
        "live_cm": [lx, ly],
        "projected": True,
    }


def robot_on_live(live: ValetudoMap) -> dict[str, Any] | None:
    """Robot pose in live-map centimeters (no golden required)."""
    if live.robot_cm is None:
        return None
    lx, ly = live.robot_cm
    return {
        "x_cm": lx,
        "y_cm": ly,
        "angle_deg": live.robot_angle_deg,
    }


def live_walls_on_golden(
    live_raw: dict[str, Any],
    transform: MapTransform,
    *,
    golden_pixel_size: int,
    include_floor: bool = False,
) -> dict[str, Any]:
    """Project live wall (optional floor) pixels into golden pixel space.

    Raises LiveOverlayError on pixelSize mismatch or empty walls.
    """
    live = parse_map(live_raw)
    if live.pixel_size != golden_pixel_size:
        raise LiveOverlayError(
            f"pixelSize mismatch: live={live.pixel_size} golden={golden_pixel_size}"
        )
    ps = float(live.pixel_size)

    def _project_layer(layer_type: str) -> list[int]:
        layer = live.wall if layer_type == "wall" else live.floor
        if layer is None or not layer.pixels:
            return []
        out: list[tuple[int, int]] = []
        for x, y in layer.pixels:
            gx_cm, gy_cm = transform.invert_cm(x * ps, y * ps)
            out.append((int(round(gx_cm / ps)), int(round(gy_cm / ps))))
        return _compress_runs(out)

    wall = _project_layer("wall")
    floor = _project_layer("floor") if include_floor else []
    if not wall and not floor:
        raise LiveOverlayError("no live wall/floor pixels to overlay")

    xs: list[int] = []
    ys: list[int] = []
    runs = wall + floor
    for i in range(0, len(runs), 3):
        x0, y, count = runs[i], runs[i + 1], runs[i + 2]
        xs.extend([x0, x0 + count - 1])
        ys.append(y)
    bbox = [min(xs), min(ys), max(xs), max(ys)] if xs else [0, 0, 0, 0]
    return {
        "pixel_size": golden_pixel_size,
        "bbox_px": bbox,
        "wall": wall,
        "floor": floor,
    }


def editor_payload(
    *,
    entry_id: str,
    title: str,
    golden_raw: dict[str, Any] | None,
    rooms: list[Room],
    transform: MapTransform | None,
    live_raw: dict[str, Any] | None,
    snapshot: dict[str, Any],
    vacuum_entity: str | None = None,
    matched_live_nonce: str | None = None,
    fleet: list[dict[str, Any]] | None = None,
    missions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    transform_dict = transform.to_dict() if transform else None
    asset = {
        "entry_id": entry_id,
        "title": title,
        "vacuum_entity": vacuum_entity,
        "dx_cm": transform.dx_cm if transform else None,
        "dy_cm": transform.dy_cm if transform else None,
        "theta_deg": transform.theta_deg if transform else None,
        "theta_rad": transform.theta_rad if transform else None,
        "confidence": transform.confidence if transform else None,
        "matched_live_nonce": matched_live_nonce,
        "transform": transform_dict,
    }
    conf = float(transform.confidence) if transform is not None else None
    # Snapshot carries the same threshold the coordinator uses for navigate/clean.
    min_conf = snapshot.get("min_confidence_post")
    try:
        min_conf_f = float(min_conf) if min_conf is not None else None
    except (TypeError, ValueError):
        min_conf_f = None
    nav_ready = (
        conf is not None and min_conf_f is not None and conf >= min_conf_f - 1e-9
    )
    payload: dict[str, Any] = {
        "entry_id": entry_id,
        "title": title,
        "has_golden": golden_raw is not None,
        "has_previous_golden": bool(snapshot.get("has_previous_golden")),
        "rooms": [room.to_storage() for room in rooms],
        "state": snapshot,
        "transform": transform_dict,
        "asset": asset,
        "fleet": fleet or [asset],
        "missions": missions,
        "min_confidence_post": min_conf_f,
        "nav_ready": nav_ready,
        "golden": map_view_model(golden_raw) if golden_raw else None,
        "live": None,
        "live_on_golden": None,
        "live_on_golden_error": None,
        # F32: fused occupancy preview for the Golden-Update tab (golden frame).
        "golden_update": None,
        "golden_update_error": None,
        "robot_on_golden": None,
        "robot_on_live": None,
        "live_has_map": live_raw is not None,
    }
    live_parsed: ValetudoMap | None = None
    if live_raw:
        try:
            payload["live"] = map_view_model(live_raw)
            live_parsed = parse_map(live_raw)
            payload["robot_on_live"] = robot_on_live(live_parsed)
        except ValueError:
            # Empty/corrupt live layers — keep live_has_map but no view model.
            payload["live"] = None
            payload["robot_on_live"] = None
            live_parsed = None
            try:
                live_parsed = parse_map(live_raw)
                payload["robot_on_live"] = robot_on_live(live_parsed)
            except Exception:  # noqa: BLE001
                live_parsed = None

    if live_parsed is not None and golden_raw:
        payload["robot_on_golden"] = robot_on_golden(live_parsed, transform)

    if live_raw and golden_raw and transform is not None:
        try:
            golden_parsed = parse_map(golden_raw)
            golden_ps = int(golden_parsed.pixel_size)
            payload["live_on_golden"] = live_walls_on_golden(
                live_raw,
                transform,
                golden_pixel_size=golden_ps,
                include_floor=False,
            )
        except LiveOverlayError as err:
            payload["live_on_golden"] = None
            payload["live_on_golden_error"] = str(err)
        except ValueError as err:
            payload["live_on_golden"] = None
            payload["live_on_golden_error"] = str(err)
        try:
            live_for_fuse = live_parsed or parse_map(live_raw)
            fused = fuse_maps_for_routing(
                parse_map(golden_raw), live_for_fuse, transform
            )
            payload["golden_update"] = map_view_model_from_parsed(fused)
        except Exception as err:  # noqa: BLE001 — preview must not break editor
            payload["golden_update"] = None
            payload["golden_update_error"] = str(err)
    elif live_raw and not golden_raw and payload.get("live"):
        # First save: Live is the golden candidate.
        payload["golden_update"] = payload["live"]

    return payload
