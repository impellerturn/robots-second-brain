"""Room definitions as shapes on the golden map."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rsb_core.brain.shapes import (
    DEFAULT_ZONE_SLACK_CM,
    DEFAULT_ZONE_SNAP_CM,
    CoverMode,
    rectangle_as_polygon,
    shapes_to_live_rectangles,
)
from rsb_core.brain.transform import MapTransform


@dataclass
class Room:
    """A named room/area drawn on the golden map.

    Stored as a polygon. At clean time it becomes one loose live rectangle
    (AABB + slack up to 50 cm). Exact outline matching is not required.
    """

    name: str
    label: str
    polygon_cm: list[list[float]]
    iterations: int = 1
    cover_mode: CoverMode = "bounding_box"
    slack_cm: float = DEFAULT_ZONE_SLACK_CM
    snap_cm: float = DEFAULT_ZONE_SNAP_CM
    # Kept for storage compatibility; unused by the default loose bbox path.
    grid_cm: float = 50.0
    # No-go area (e.g. shower): not cleaned; zone cover may clip it by ≤10 cm.
    forbidden: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    def to_live_rectangles(self, transform: MapTransform) -> list[list[float]]:
        rects = shapes_to_live_rectangles(
            self.polygon_cm,
            transform,
            mode=self.cover_mode,
            slack_cm=self.slack_cm,
            snap_cm=self.snap_cm,
            grid_cm=self.grid_cm,
        )
        for extra in self.meta.get("legacy_extra_polygons") or []:
            rects.extend(
                shapes_to_live_rectangles(
                    extra,
                    transform,
                    mode=self.cover_mode,
                    slack_cm=self.slack_cm,
                    snap_cm=self.snap_cm,
                    grid_cm=self.grid_cm,
                )
            )
        return rects

    def to_storage(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "polygon_cm": self.polygon_cm,
            "iterations": self.iterations,
            "cover_mode": self.cover_mode,
            "slack_cm": self.slack_cm,
            "snap_cm": self.snap_cm,
            "grid_cm": self.grid_cm,
            "forbidden": bool(self.forbidden),
            "meta": self.meta,
        }

    @classmethod
    def from_storage(cls, data: dict[str, Any]) -> Room:
        polygon = data.get("polygon_cm")
        if not polygon and data.get("rectangles_cm"):
            rects = data["rectangles_cm"]
            polygon = rectangle_as_polygon(rects[0])
            extra = [rectangle_as_polygon(r) for r in rects[1:]]
            meta = dict(data.get("meta") or {})
            if extra:
                meta["legacy_extra_polygons"] = extra
        elif not polygon and data.get("rectangle"):
            polygon = rectangle_as_polygon(data["rectangle"])
            meta = dict(data.get("meta") or {})
        else:
            meta = dict(data.get("meta") or {})
            polygon = [list(map(float, p)) for p in polygon or []]

        mode: CoverMode = data.get("cover_mode") or "bounding_box"
        if mode not in ("bounding_box", "grid"):
            mode = "bounding_box"

        return cls(
            name=str(data["name"]),
            label=str(data.get("label") or data["name"]),
            polygon_cm=polygon,
            iterations=int(data.get("iterations") or 1),
            cover_mode=mode,
            slack_cm=float(data.get("slack_cm", DEFAULT_ZONE_SLACK_CM)),
            snap_cm=float(data.get("snap_cm", DEFAULT_ZONE_SNAP_CM)),
            grid_cm=float(data.get("grid_cm") or 50.0),
            forbidden=bool(data.get("forbidden", False)),
            meta=meta,
        )


Zone = Room


def _normalize_room_item(item: dict[str, Any]) -> Room:
    name = str(item["name"])
    label = str(item.get("label") or name)
    iterations = int(item.get("iterations") or 1)
    cover_mode: CoverMode = item.get("cover_mode") or "bounding_box"
    if cover_mode not in ("bounding_box", "grid"):
        cover_mode = "bounding_box"
    slack_cm = float(item.get("slack_cm", DEFAULT_ZONE_SLACK_CM))
    snap_cm = float(item.get("snap_cm", DEFAULT_ZONE_SNAP_CM))
    grid_cm = float(item.get("grid_cm") or 50.0)
    forbidden = bool(item.get("forbidden", False))

    if item.get("polygon"):
        polygon = [list(map(float, p)) for p in item["polygon"]]
    elif item.get("rectangles"):
        points: list[list[float]] = []
        for rect in item["rectangles"]:
            points.extend(rectangle_as_polygon(rect))
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        polygon = [
            [min(xs), min(ys)],
            [max(xs), min(ys)],
            [max(xs), max(ys)],
            [min(xs), max(ys)],
        ]
    elif item.get("rectangle"):
        polygon = rectangle_as_polygon(item["rectangle"])
    else:
        raise ValueError(f"room '{name}' needs polygon, rectangle, or rectangles")

    if len(polygon) < 3:
        raise ValueError(f"room '{name}' polygon needs at least 3 points")

    return Room(
        name=name,
        label=label,
        polygon_cm=polygon,
        iterations=iterations,
        cover_mode=cover_mode,
        slack_cm=slack_cm,
        snap_cm=snap_cm,
        grid_cm=grid_cm,
        forbidden=forbidden,
    )


def rooms_from_service_data(rooms: list[dict[str, Any]]) -> list[Room]:
    return [_normalize_room_item(item) for item in rooms]


def rename_room_in_list(
    rooms: list[Room],
    old_name: str,
    *,
    new_name: str | None = None,
    new_label: str | None = None,
) -> tuple[list[Room], Room]:
    """Return updated room list and the renamed room.

    Raises ValueError for empty names/labels; KeyError if old_name missing;
    LookupError if new_name collides with another room.
    """
    old = str(old_name or "").strip()
    if not old:
        raise ValueError("old_name is required")
    room = next((r for r in rooms if r.name == old), None)
    if room is None:
        raise KeyError(old)

    target_name = old if new_name is None else str(new_name).strip()
    if not target_name:
        raise ValueError("new_name must not be empty")
    if target_name != old and any(r.name == target_name for r in rooms):
        raise LookupError(target_name)

    target_label = room.label if new_label is None else str(new_label).strip()
    if not target_label:
        raise ValueError("new_label must not be empty")

    if target_name == old and target_label == room.label:
        return list(rooms), room

    updated = Room(
        name=target_name,
        label=target_label,
        polygon_cm=[list(p) for p in room.polygon_cm],
        iterations=room.iterations,
        cover_mode=room.cover_mode,
        slack_cm=room.slack_cm,
        snap_cm=room.snap_cm,
        grid_cm=room.grid_cm,
        forbidden=bool(room.forbidden),
        meta=dict(room.meta),
    )
    out = [r for r in rooms if r.name != old] + [updated]
    out.sort(key=lambda r: r.name)
    return out, updated


zones_from_service_data = rooms_from_service_data
