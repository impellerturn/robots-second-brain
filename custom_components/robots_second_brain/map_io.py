"""Load and decode ValetudoMap JSON (stdlib only)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable


@dataclass
class MapLayer:
    type: str
    pixels: list[tuple[int, int]]
    area: int | None = None


@dataclass
class MapEntity:
    type: str
    points_cm: list[float]
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def xy_cm(self) -> tuple[float, float] | None:
        if len(self.points_cm) < 2:
            return None
        return float(self.points_cm[0]), float(self.points_cm[1])


@dataclass
class ValetudoMap:
    raw: dict[str, Any]
    size: dict[str, int]
    pixel_size: int
    meta: dict[str, Any]
    layers: list[MapLayer]
    entities: list[MapEntity]

    @property
    def wall(self) -> MapLayer | None:
        return next((layer for layer in self.layers if layer.type == "wall"), None)

    @property
    def floor(self) -> MapLayer | None:
        return next((layer for layer in self.layers if layer.type == "floor"), None)

    def entity(self, entity_type: str) -> MapEntity | None:
        """Return first matching entity (stable order from map JSON)."""
        return next((entity for entity in self.entities if entity.type == entity_type), None)

    def entities_of(self, entity_type: str) -> list[MapEntity]:
        return [entity for entity in self.entities if entity.type == entity_type]

    def _preferred_robot_entity(self) -> MapEntity | None:
        """Deterministic pick when multiple robot_position entities exist (F05-S18).

        Prefer the first entry that has a full xy pair; else the first entry.
        """
        robots = self.entities_of("robot_position")
        if not robots:
            return None
        for entity in robots:
            if entity.xy_cm is not None:
                return entity
        return robots[0]

    @property
    def charger_cm(self) -> tuple[float, float] | None:
        entity = self.entity("charger_location")
        return entity.xy_cm if entity else None

    @property
    def chargers_cm(self) -> list[tuple[float, float]]:
        """All dock stations on this map (multi-robot floors may have several)."""
        out: list[tuple[float, float]] = []
        for entity in self.entities_of("charger_location"):
            xy = entity.xy_cm
            if xy is None:
                continue
            out.append((float(xy[0]), float(xy[1])))
        return out

    @property
    def robot_cm(self) -> tuple[float, float] | None:
        entity = self._preferred_robot_entity()
        return entity.xy_cm if entity else None

    @property
    def robot_angle_deg(self) -> float | None:
        entity = self._preferred_robot_entity()
        if not entity:
            return None
        angle = entity.meta.get("angle")
        return float(angle) if angle is not None else None

    def bbox_px(self) -> tuple[int, int, int, int]:
        xs: list[int] = []
        ys: list[int] = []
        for layer in self.layers:
            if layer.type not in {"wall", "floor"}:
                continue
            for x, y in layer.pixels:
                xs.append(x)
                ys.append(y)
        if not xs:
            raise ValueError("map has no wall/floor pixels")
        return min(xs), min(ys), max(xs), max(ys)


def decompress_pixels(compressed: Iterable[int]) -> list[tuple[int, int]]:
    values = list(compressed)
    if len(values) % 3 != 0:
        raise ValueError("compressedPixels length must be divisible by 3")
    out: list[tuple[int, int]] = []
    for i in range(0, len(values), 3):
        x0, y, count = values[i], values[i + 1], values[i + 2]
        for offset in range(count):
            out.append((x0 + offset, y))
    return out


def _parse_layer(raw: dict[str, Any]) -> MapLayer:
    pixels = raw.get("pixels") or []
    if pixels:
        pts = [(int(pixels[i]), int(pixels[i + 1])) for i in range(0, len(pixels), 2)]
    else:
        pts = decompress_pixels(raw.get("compressedPixels") or [])
    meta = raw.get("metaData") or {}
    return MapLayer(type=str(raw.get("type")), pixels=pts, area=meta.get("area"))


def _parse_entity(raw: dict[str, Any]) -> MapEntity:
    return MapEntity(
        type=str(raw.get("type")),
        points_cm=[float(v) for v in (raw.get("points") or [])],
        meta=raw.get("metaData") or {},
    )


def parse_map(data: dict[str, Any]) -> ValetudoMap:
    raw_ps = data.get("pixelSize")
    try:
        pixel_size = int(raw_ps if raw_ps is not None else 5)
    except (TypeError, ValueError) as err:
        raise ValueError(f"invalid pixelSize: {raw_ps!r}") from err
    if pixel_size <= 0:
        raise ValueError("pixelSize must be > 0")
    return ValetudoMap(
        raw=data,
        size=data.get("size") or {},
        pixel_size=pixel_size,
        meta=data.get("metaData") or {},
        layers=[_parse_layer(layer) for layer in data.get("layers") or []],
        entities=[_parse_entity(entity) for entity in data.get("entities") or []],
    )


def extract_path_live_cm(live_raw: dict[str, Any] | None) -> list[list[float]]:
    """Raw Valetudo path entity points in live cm (F33)."""
    if not live_raw:
        return []
    try:
        parsed = parse_map(live_raw)
    except Exception:  # noqa: BLE001
        return []
    path_entity = parsed.entity("path")
    if path_entity is None or not path_entity.points_cm:
        return []
    pts = path_entity.points_cm
    out: list[list[float]] = []
    for i in range(0, len(pts) - 1, 2):
        out.append([float(pts[i]), float(pts[i + 1])])
    return out


def extract_path_golden_cm(
    live_raw: dict[str, Any] | None,
    transform: Any,
) -> list[list[float]]:
    """Convert Valetudo path entity points (live cm) into golden-cm via transform."""
    if transform is None:
        return []
    out: list[list[float]] = []
    for lx, ly in extract_path_live_cm(live_raw):
        gx, gy = transform.invert_cm(lx, ly)
        out.append([gx, gy])
    return out


def path_since_baseline(
    current: list[list[float]],
    baseline: list[list[float]] | None,
    *,
    match_cm: float = 30.0,
) -> list[list[float]]:
    """Keep only the trail that appeared after ``baseline`` (F33-G06 / S25).

    Same coordinate frame for both lists (prefer live-cm so match drift does not
    break the prefix). If ``current`` still starts with ``baseline``, return the
    suffix. If the firmware replaced/reset the path (no prefix match) or
    ``baseline`` is empty, return ``current`` as the fresh mission trail.
    """
    cur = [list(p) for p in current if p is not None and len(p) >= 2]
    if not baseline:
        return cur
    base = [list(p) for p in baseline if p is not None and len(p) >= 2]
    if not base:
        return cur
    if len(cur) < len(base):
        return cur
    limit_sq = float(match_cm) * float(match_cm)
    for i, bp in enumerate(base):
        dx = float(cur[i][0]) - float(bp[0])
        dy = float(cur[i][1]) - float(bp[1])
        if (dx * dx + dy * dy) > limit_sq:
            return cur
    return cur[len(base) :]


def merge_path_cm(
    existing: list[list[float]],
    segment: list[list[float]],
    *,
    min_dist_cm: float = 8.0,
) -> list[list[float]]:
    """Concatenate path segments, skipping near-duplicate joins (F33-G06).

    Valetudo often keeps only the recent trail and re-emits overlapping points
    when a later room is cleaned — merging after each room preserves the full
    mission track for history preview.
    """
    out = [list(p) for p in existing if p is not None and len(p) >= 2]
    limit_sq = float(min_dist_cm) * float(min_dist_cm)
    for raw in segment:
        if raw is None or len(raw) < 2:
            continue
        pt = [float(raw[0]), float(raw[1])]
        if out:
            dx = pt[0] - out[-1][0]
            dy = pt[1] - out[-1][1]
            if (dx * dx + dy * dy) < limit_sq:
                continue
            already = False
            for prev in out[-40:]:
                ddx = pt[0] - prev[0]
                ddy = pt[1] - prev[1]
                if (ddx * ddx + ddy * ddy) < limit_sq:
                    already = True
                    break
            if already:
                continue
        out.append(pt)
    return out
