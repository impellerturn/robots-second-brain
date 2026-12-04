
"""F04 match katalog."""
from __future__ import annotations

import copy
import math

import pytest

from tests.katalog_registry import case, ha_case
from robots_second_brain.map_io import decompress_pixels, parse_map
from rsb_core.brain.matcher import (
    match_maps,
    refine_transform_icp,
    set_wall_overlap_hook,
)
from robots_second_brain.transform import MapTransform


def _rotate_map_around_charger(raw: dict, theta_deg: float) -> dict:
    """Rigidly rotate wall/floor pixels and entities around the charger (cm)."""
    data = copy.deepcopy(raw)
    parsed = parse_map(data)
    if parsed.charger_cm is None:
        raise AssertionError("fixture needs charger_location for rotation test")
    cx, cy = parsed.charger_cm
    ps = float(parsed.pixel_size)
    theta = math.radians(theta_deg)
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)

    def rot_cm(x: float, y: float) -> tuple[float, float]:
        dx, dy = x - cx, y - cy
        return cx + cos_t * dx - sin_t * dy, cy + sin_t * dx + cos_t * dy

    for layer in data.get("layers") or []:
        # Expand either storage form, rotate, then write compressed runs.
        # Synthetic fixtures use ``pixels``; older samples use ``compressedPixels``.
        src: list[tuple[int, int]] = []
        cp = layer.get("compressedPixels") or []
        if cp:
            for i in range(0, len(cp), 3):
                x0, y0, run = int(cp[i]), int(cp[i + 1]), int(cp[i + 2])
                for k in range(run):
                    src.append((x0 + k, y0))
        pix = layer.get("pixels") or []
        if pix:
            for i in range(0, len(pix), 2):
                src.append((int(pix[i]), int(pix[i + 1])))
        if not src:
            continue
        pixels: list[tuple[int, int]] = []
        for x0, y0 in src:
            x_cm = x0 * ps
            y_cm = y0 * ps
            rx, ry = rot_cm(x_cm, y_cm)
            pixels.append((int(round(rx / ps)), int(round(ry / ps))))
        pixels = sorted(set(pixels), key=lambda p: (p[1], p[0]))
        out: list[int] = []
        i = 0
        while i < len(pixels):
            x, y = pixels[i]
            run = 1
            while (
                i + run < len(pixels)
                and pixels[i + run][1] == y
                and pixels[i + run][0] == x + run
            ):
                run += 1
            out.extend([x, y, run])
            i += run
        layer["compressedPixels"] = out
        layer["pixels"] = [v for p in pixels for v in p]

    for entity in data.get("entities") or []:
        pts = entity.get("points") or []
        if len(pts) >= 2:
            rx, ry = rot_cm(float(pts[0]), float(pts[1]))
            entity["points"] = [rx, ry, *pts[2:]]
    return data


@case("F04-G01")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["golden_raw"]))
    assert t.confidence >= 0.5


@case("F04-G02")
def _(ctx):
    from tests.conftest import shift_map

    live = shift_map(ctx["golden_raw"], dx_px=4)  # +20 cm
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(live))
    assert abs(t.dx_cm - 20.0) < 5.0


def _angle_err_deg(got: float, want: float) -> float:
    return abs((got - want + 180.0) % 360.0 - 180.0)


@case("F04-G03")
def _(ctx):
    golden = parse_map(ctx["golden_raw"])
    # Small dock-centered rotation (fine window around 0°).
    live_raw = _rotate_map_around_charger(ctx["golden_raw"], theta_deg=2.1)
    t = match_maps(golden, parse_map(live_raw))
    assert _angle_err_deg(math.degrees(t.theta_rad), 2.1) < 0.8
    assert t.confidence > 0.7
    # Wall-align: Valetudo often snaps maps to ±90°/180°.
    live90 = _rotate_map_around_charger(ctx["golden_raw"], theta_deg=90.0)
    t90 = match_maps(golden, parse_map(live90))
    assert _angle_err_deg(math.degrees(t90.theta_rad), 90.0) < 2.0
    assert t90.confidence > 0.7


@case("F04-G04")
def _(ctx):
    from rsb_core.brain.matcher import match_confidence
    from tests.katalog.f11_scan_match import _floor_blob, _session_map

    g = parse_map(ctx["golden_raw"])
    t = match_maps(g, g)
    score = match_confidence(g, g, t)
    assert 0.0 <= score <= 1.0
    assert score > 0.9
    # Tiny scribble: soft wall-length readiness caps conf; never hard-zero.
    tiny = parse_map(
        _session_map(
            floor_cp=_floor_blob(80, 80, 40, 40),
            wall_cp=[80, 80, 5],
            robot_cm=(500.0, 500.0),
        )
    )
    tiny_score = match_maps(g, tiny).confidence
    assert 0.0 < tiny_score < 0.25


@case("F04-G05")
def _(ctx):
    from tests.conftest import shift_map
    from rsb_core.brain.matcher import DEFAULT_LF_SIGMA_PX, match_confidence

    # Symmetric confidence: an unshifted identity must not claim ~100% on a translated live map
    g = parse_map(ctx["golden_raw"])
    live = parse_map(shift_map(ctx["golden_raw"], dx_px=4, dy_px=0))
    assert match_confidence(g, live, MapTransform(0.0, 0.0, 0.0, 0.0)) < 0.99
    t = match_maps(g, live)
    assert isinstance(t.confidence, float)
    assert abs(t.dx_cm - 20.0) < 5.0

    # 1-px residual without correction: soft field still scores (not a binary cliff).
    # Along-wall shift keeps many exact hits on long runs; use a perpendicular nudge.
    live_1px = parse_map(shift_map(ctx["golden_raw"], dx_px=0, dy_px=1))
    soft = match_confidence(g, live_1px, MapTransform(0.0, 0.0, 0.0, 0.0))
    expect = math.exp(-1.0 / (2.0 * DEFAULT_LF_SIGMA_PX * DEFAULT_LF_SIGMA_PX))
    assert soft > 0.2
    assert soft < 0.95
    assert abs(soft - expect) < 0.35  # chamfer + dual-direction slack

    # Far-from-dock residual: small rotation + ICP must beat pure charger-anchor guess.
    live_rot = parse_map(_rotate_map_around_charger(ctx["golden_raw"], theta_deg=1.5))
    g_ch, l_ch = g.charger_cm, live_rot.charger_cm
    assert g_ch is not None and l_ch is not None
    # Anchor-only (θ=0) leaves tangential error far from dock; full match recovers.
    anchor_only = MapTransform(
        dx_cm=l_ch[0] - g_ch[0],
        dy_cm=l_ch[1] - g_ch[1],
        theta_rad=0.0,
        confidence=0.0,
    )
    matched = match_maps(g, live_rot)
    conf_anchor = match_confidence(g, live_rot, anchor_only)
    assert matched.confidence >= conf_anchor - 1e-6
    assert abs(math.degrees(matched.theta_rad)) > 0.4


@case("F04-G06")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["golden_raw"]))
    assert t.dx_cm == pytest.approx(0.0, abs=50)


@case("F04-G07")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["tiny_map"]))
    assert t.confidence < 0.9


@case("F04-G08")
def _(ctx):
    g = parse_map(ctx["golden_raw"])
    assert g.charger_cm is not None or g.bbox_px()


@case("F04-G09")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["golden_raw"]))
    assert t.confidence >= 0


@case("F04-G10")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["golden_raw"]))
    assert hasattr(t, "invert_cm")


@case("F04-S01")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["tiny_map"]))
    assert t.confidence < 0.85


@case("F04-S02")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["tiny_map"]))
    assert t.confidence < 0.9


@case("F04-S03")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["tiny_map"]))
    assert t.confidence < 0.95


@case("F04-S04")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["tiny_map"]))
    assert t.confidence < 0.8


@case("F04-S05")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["tiny_map"]))
    assert t.confidence < 0.85


@case("F04-S06")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["tiny_map"]))
    assert t.confidence < 0.75


@case("F04-S07")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["tiny_map"]))
    assert t.confidence < 0.85


@case("F04-S08")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["tiny_map"]))
    assert t.confidence < 0.5


@case("F04-S09")
def _(ctx):
    m = parse_map({"pixelSize": 5, "layers": [], "entities": []})
    with pytest.raises(ValueError):
        m.bbox_px()


@case("F04-S10")
def _(ctx):
    t = match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["tiny_map"]))
    assert t.confidence < 0.75
    # ICP with almost no walls must not invent a high-confidence pose.
    from tests.katalog.f11_scan_match import _floor_blob, _session_map

    g = parse_map(ctx["golden_raw"])
    tiny = parse_map(
        _session_map(
            floor_cp=_floor_blob(80, 80, 40, 40),
            wall_cp=[80, 80, 5],
            robot_cm=(500.0, 500.0),
        )
    )
    seed = MapTransform(0.0, 0.0, 0.0, 0.0)
    refined = refine_transform_icp(g, tiny, seed, min_pairs=24)
    # Too few associations → seed unchanged (no Fake-Match from ICP alone).
    assert refined.dx_cm == seed.dx_cm
    assert refined.dy_cm == seed.dy_cm
    assert refined.theta_rad == seed.theta_rad
    assert match_maps(g, tiny).confidence < 0.25


@case("F04-S11")
def _(ctx):
    with pytest.raises(ValueError):
        decompress_pixels([1, 2])  # not divisible by 3
    with pytest.raises((ValueError, TypeError, IndexError)):
        decompress_pixels([1, 2, "x"])  # type: ignore[list-item]


@case("F04-S12")
def _(ctx):
    golden = parse_map(ctx["golden_raw"])
    live_raw = copy.deepcopy(ctx["golden_raw"])
    live_raw["pixelSize"] = int(live_raw.get("pixelSize") or 5) * 2
    live = parse_map(live_raw)
    with pytest.raises(ValueError, match="pixelSize mismatch"):
        match_maps(golden, live)


@case("F04-S13")
def _(ctx):
    # Translational search offsets stay inside the window around the θ≈0 anchor.
    # Cardinal rotation candidates intentionally change absolute dx/dy (dock fixed).
    seen: list[tuple[float, float, float]] = []

    def hook(_g, _l, transform):
        seen.append((transform.dx_cm, transform.dy_cm, transform.theta_deg))
        return 0.0

    set_wall_overlap_hook(hook)
    try:
        g = parse_map(ctx["golden_raw"])
        match_maps(
            g, g, search_window_cm=50, search_step_cm=25, theta_window_deg=0.0
        )
    finally:
        set_wall_overlap_hook(None)
    assert seen
    near_zero = [
        (dx, dy)
        for dx, dy, th in seen
        if abs(th) < 0.5 or abs(abs(th) - 360.0) < 0.5
    ]
    assert near_zero
    assert all(abs(dx) <= 50.0 + 1e-6 and abs(dy) <= 50.0 + 1e-6 for dx, dy in near_zero)
    with pytest.raises(ValueError):
        match_maps(g, g, search_window_cm=-1)


@case("F04-S20")
def _(ctx):
    import asyncio

    from tests.test_valetudo_network import test_f04_s20_timeout_on_state

    asyncio.run(test_f04_s20_timeout_on_state())


@case("F04-S21")
def _(ctx):
    # Vendor drift: unknown top-level keys must still parse if core fields present.
    raw = copy.deepcopy(ctx["tiny_map"])
    raw["vendorExtra"] = {"foo": 1}
    raw["layers"][0]["unknownLayerField"] = True
    m = parse_map(raw)
    assert m.floor is not None


@case("F04-S22")
def _(ctx):
    def boom(*_a, **_k):
        raise RuntimeError("forced wall overlap failure")

    set_wall_overlap_hook(boom)
    try:
        with pytest.raises(RuntimeError, match="forced"):
            match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["golden_raw"]))
    finally:
        set_wall_overlap_hook(None)


@case("F04-S19")
def _(ctx):
    import asyncio

    from tests.fakes import FakeValetudoApi
    from robots_second_brain.valetudo_api import ValetudoApiError

    api = FakeValetudoApi(ctx["golden_raw"])
    api.auth_error = True
    with pytest.raises(ValetudoApiError):
        asyncio.run(api.get_map())


for _sid in (
    "F04-S14",
    "F04-S15",
    "F04-S16",
    "F04-S17",
    "F04-S18",
    "F04-S23",
    "F04-S24",
    "F04-S25",
):
    ha_case(_sid)
