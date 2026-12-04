"""Rigid transform between golden and live map coordinates."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class MapTransform:
    """Maps a point from golden-cm into live-cm.

    live = R(theta) @ golden + (dx, dy)
    """

    dx_cm: float
    dy_cm: float
    theta_rad: float
    confidence: float

    @property
    def theta_deg(self) -> float:
        return math.degrees(self.theta_rad)

    def apply_cm(self, x: float, y: float) -> tuple[float, float]:
        """Golden cm → live cm."""
        cos_t = math.cos(self.theta_rad)
        sin_t = math.sin(self.theta_rad)
        xr = cos_t * x - sin_t * y
        yr = sin_t * x + cos_t * y
        return xr + self.dx_cm, yr + self.dy_cm

    def invert_cm(self, x: float, y: float) -> tuple[float, float]:
        """Live cm → golden cm (where the robot sits on the golden map)."""
        cos_t = math.cos(self.theta_rad)
        sin_t = math.sin(self.theta_rad)
        x0 = x - self.dx_cm
        y0 = y - self.dy_cm
        # R^T
        return cos_t * x0 + sin_t * y0, -sin_t * x0 + cos_t * y0

    def apply_rect_cm(self, x1: float, y1: float, x2: float, y2: float) -> list[float]:
        corners = [(x1, y1), (x1, y2), (x2, y1), (x2, y2)]
        mapped = [self.apply_cm(x, y) for x, y in corners]
        xs = [p[0] for p in mapped]
        ys = [p[1] for p in mapped]
        return [min(xs), min(ys), max(xs), max(ys)]

    def to_dict(self) -> dict[str, float]:
        data = asdict(self)
        data["theta_deg"] = self.theta_deg
        return data


def transform_delta_exceeds(
    previous: MapTransform | None,
    current: MapTransform | None,
    *,
    xy_cm: float,
    theta_deg: float,
) -> bool:
    """True when match drift is large enough to invalidate a fused route (F39).

    Missing either side counts as a change (None→set or set→None). Confidence
    alone does not trigger a replan — only pose (dx/dy/θ).
    """
    if previous is None and current is None:
        return False
    if previous is None or current is None:
        return True
    dxy = math.hypot(
        float(current.dx_cm) - float(previous.dx_cm),
        float(current.dy_cm) - float(previous.dy_cm),
    )
    dtheta = abs(
        math.degrees(float(current.theta_rad) - float(previous.theta_rad))
    ) % 360.0
    dtheta = min(dtheta, 360.0 - dtheta)
    return dxy >= float(xy_cm) or dtheta >= float(theta_deg)
