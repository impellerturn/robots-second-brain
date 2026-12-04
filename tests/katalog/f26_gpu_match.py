"""F26 GPU scan-match katalog.

Match cases use a small synthetic wall box so CPU unit runs stay fast; a
reachable remote matcher (RSB_MATCH_URL) still uses the same engine path.
"""

from __future__ import annotations

import asyncio
import math
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from robots_second_brain.const import EDITOR_AUTO_REMATCH
from robots_second_brain.gpu_match_client import (
    async_match_via_gpu,
    transform_from_result,
    walls_payload,
)
from robots_second_brain.map_io import parse_map
from tests.katalog_registry import case, ha_case

_ROOT = Path(__file__).resolve().parents[2]
_ENGINE_DIR = _ROOT / "gpu_match_service"
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))

import server as match_server  # noqa: E402
from engine import match_walls  # noqa: E402

# Coarse windows for fast unit scoring (GPU smoke uses full defaults on the VM).
_FAST = {
    "search_window_cm": 50.0,
    "search_step_cm": 25.0,
    "theta_window_deg": 2.0,
    "theta_step_deg": 1.0,
    "force_cpu": True,
    # Tiny synthetic fixtures are below the live-extent visibility gate.
    "live_visibility_gate": False,
}


def _box_map(
    *,
    dx_px: int = 0,
    dy_px: int = 0,
    theta_deg: float = 0.0,
    asymmetric: bool = False,
) -> dict:
    """Wall fixture with charger at centre.

    Default is a square+cross (fast identity/translation tests). Pass
    ``asymmetric=True`` for an L-shape that is not 90°-symmetric.
    """
    walls: list[tuple[int, int]] = []
    if asymmetric:
        # L: long bottom + short upright arm (breaks 90° symmetry).
        for x in range(0, 50):
            walls.append((x, 0))
            walls.append((x, 1))
        for y in range(0, 36):
            walls.append((0, y))
            walls.append((1, y))
        for x in range(0, 20):
            walls.append((x, 34))
            walls.append((x, 35))
    else:
        # Side length 40 keeps wall length above the readiness floor (1200 cm).
        for x in range(0, 41):
            walls.append((x, 0))
            walls.append((x, 40))
        for y in range(1, 40):
            walls.append((0, y))
            walls.append((40, y))
        for x in range(10, 31):
            walls.append((x, 20))
        for y in range(10, 31):
            walls.append((20, y))

    cx_cm, cy_cm = 100.0, 100.0
    ps = 5.0
    if theta_deg:
        th = math.radians(theta_deg)
        cos_t, sin_t = math.cos(th), math.sin(th)
        rotated = []
        for x, y in walls:
            gx, gy = x * ps, y * ps
            rx = cx_cm + cos_t * (gx - cx_cm) - sin_t * (gy - cy_cm)
            ry = cy_cm + sin_t * (gx - cx_cm) + cos_t * (gy - cy_cm)
            rotated.append((int(round(rx / ps)) + dx_px, int(round(ry / ps)) + dy_px))
        walls = sorted(set(rotated))
        charger = [cx_cm + dx_px * ps, cy_cm + dy_px * ps]
    else:
        walls = [(x + dx_px, y + dy_px) for x, y in walls]
        charger = [cx_cm + dx_px * ps, cy_cm + dy_px * ps]

    wall_set = set(walls)
    xs = [p[0] for p in wall_set]
    ys = [p[1] for p in wall_set]
    floor_pts = [
        (x, y)
        for y in range(min(ys), max(ys) + 1)
        for x in range(min(xs), max(xs) + 1)
        if (x, y) not in wall_set
    ]

    def _compress(points: list[tuple[int, int]]) -> list[int]:
        cp: list[int] = []
        for x, y in sorted(set(points), key=lambda p: (p[1], p[0])):
            cp.extend([x, y, 1])
        return cp

    return {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 200, "y": 200},
        "pixelSize": 5,
        "layers": [
            {"type": "wall", "compressedPixels": _compress(walls)},
            {"type": "floor", "compressedPixels": _compress(floor_pts)},
        ],
        "entities": [
            {
                "type": "charger_location",
                "points": charger,
                "metaData": {},
            }
        ],
    }


def _payload(golden_raw: dict, live_raw: dict, **kwargs: Any) -> dict:
    match_keys = (
        "search_window_cm",
        "search_step_cm",
        "theta_window_deg",
        "theta_step_deg",
        "refine",
    )
    body = walls_payload(
        parse_map(golden_raw),
        parse_map(live_raw),
        **{k: kwargs[k] for k in match_keys if k in kwargs},
    )
    body.update(_FAST)
    body.update(kwargs)
    return body


@case("F26-G01")
def _(ctx):
    raw = _box_map()
    result = match_walls(_payload(raw, raw))
    assert abs(result["dx_cm"]) < 5.0
    assert abs(result["dy_cm"]) < 5.0
    assert result["confidence"] >= 0.5
    assert result["backend"] in ("cpu", "cuda")


@case("F26-G02")
def _(ctx):
    golden = _box_map()
    live = _box_map(dx_px=4)  # +20 cm
    result = match_walls(_payload(golden, live))
    assert abs(result["dx_cm"] - 20.0) < 8.0


@case("F26-G03")
def _(ctx):
    # L-shape is not 90°-symmetric (square+cross would look identical at 90°).
    golden = _box_map(asymmetric=True)
    live90 = _box_map(asymmetric=True, theta_deg=90.0)
    r90 = match_walls(
        _payload(
            golden,
            live90,
            search_window_cm=100.0,
            search_step_cm=25.0,
            theta_window_deg=5.0,
            theta_step_deg=1.0,
        )
    )
    err90 = abs((math.degrees(r90["theta_rad"]) - 90.0 + 180.0) % 360.0 - 180.0)
    assert err90 < 3.0, r90
    assert r90["confidence"] > 0.4
    # Fine residual around a cardinal.
    live = _box_map(asymmetric=True, theta_deg=5.0)
    result = match_walls(
        _payload(
            golden,
            live,
            search_window_cm=50.0,
            search_step_cm=25.0,
            theta_window_deg=8.0,
            theta_step_deg=1.0,
        )
    )
    assert abs(math.degrees(result["theta_rad"]) - 5.0) < 2.0
    assert result["confidence"] > 0.4


@case("F26-G04")
def _(ctx):
    raw = _box_map()
    result = match_walls(_payload(raw, raw))
    for key in (
        "candidates_evaluated",
        "elapsed_ms",
        "device",
        "forward_overlap",
        "backward_overlap",
        "backend",
    ):
        assert key in result


@case("F26-G05")
def _(ctx):
    store = match_server.JobStore()
    body = _payload(_box_map(), _box_map())
    job_id = store.create(body)
    result = None
    for _ in range(200):
        job = store.get(job_id)
        assert job is not None
        if job["status"] == "done":
            result = job["result"]
            break
        if job["status"] == "failed":
            raise AssertionError(job.get("error"))
        time.sleep(0.05)
    assert result is not None
    assert "dx_cm" in result
    assert result["confidence"] >= 0.5


ha_case("F26-G06")
ha_case("F26-G07")


@case("F26-G08")
def _(ctx):
    info = match_server.health_info()
    assert info.get("ok") is True
    assert "cuda_ok" in info
    assert "backend_preferred" in info


@case("F26-G09")
def _(ctx):
    body = _payload(_box_map(), _box_map())
    r1 = match_walls(body)
    r2 = match_walls(body)
    assert abs(r1["dx_cm"] - r2["dx_cm"]) < 1e-3
    assert abs(r1["confidence"] - r2["confidence"]) < 1e-6


@case("F26-G10")
def _(ctx):
    body = _payload(
        _box_map(),
        _box_map(),
        search_window_cm=50.0,
        search_step_cm=25.0,
        theta_window_deg=1.0,
        theta_step_deg=0.5,
    )
    result = match_walls(body)
    # Phase1: 4 cardinals × 5×5 offsets = 100
    # Phase2: fine around winner (0±0.5±1.0 → 5) × 5×5 = 125
    # Identity map exits early after phase1 if score≥0.995 → often just 100.
    assert result["candidates_evaluated"] in (100, 225)


@case("F26-S01")
def _(ctx):
    with pytest.raises(ValueError, match="empty"):
        match_walls({"pixel_size": 5, "golden_walls": [], "live_walls": [[1, 1]]})


@case("F26-S02")
def _(ctx):
    with pytest.raises(ValueError, match="mismatch"):
        match_walls(
            {
                "pixel_size": 5,
                "golden_pixel_size": 5,
                "live_pixel_size": 10,
                "golden_walls": [[0, 0]],
                "live_walls": [[0, 0]],
            }
        )


ha_case("F26-S03")


@case("F26-S04")
def _(ctx):
    async def _run():
        session = MagicMock()

        class _Resp:
            status = 202

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def json(self, content_type=None):
                return {"job_id": "deadbeef"}

            async def text(self):
                return ""

        class _Poll:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def json(self, content_type=None):
                return {"status": "running"}

            async def text(self):
                return ""

        session.post = MagicMock(return_value=_Resp())
        session.get = MagicMock(return_value=_Poll())
        g = parse_map(_box_map())
        with pytest.raises(TimeoutError):
            await async_match_via_gpu(
                session,
                "http://example.invalid",
                g,
                g,
                timeout_s=0.2,
                poll_interval_s=0.05,
            )

    asyncio.run(_run())


@case("F26-S05")
def _(ctx):
    assert match_server.JOBS.get("no-such-job") is None


@case("F26-S06")
def _(ctx):
    with pytest.raises(ValueError):
        match_walls("not-an-object")  # type: ignore[arg-type]


@case("F26-S07")
def _(ctx):
    body = _payload(_box_map(), _box_map())
    body["force_cpu"] = True
    result = match_walls(body)
    assert result["backend"] == "cpu"


@case("F26-S08")
def _(ctx):
    with pytest.raises(ValueError, match="candidates"):
        match_walls(
            {
                "pixel_size": 5,
                "golden_walls": [[0, 0], [1, 0]],
                "live_walls": [[0, 0], [1, 0]],
                "search_window_cm": 500.0,
                "search_step_cm": 1.0,
                "theta_window_deg": 20.0,
                "theta_step_deg": 0.1,
                "force_cpu": True,
            }
        )


@case("F26-S09")
def _(ctx):
    store = match_server.JobStore()
    body = _payload(_box_map(), _box_map())
    a = store.create(body)
    b = store.create(body)
    done = set()
    for _ in range(400):
        for jid in (a, b):
            job = store.get(jid)
            if job and job["status"] in ("done", "failed"):
                done.add(jid)
        if len(done) == 2:
            break
        time.sleep(0.05)
    assert done == {a, b}
    assert store.get(a)["status"] == "done"
    assert store.get(b)["status"] == "done"


ha_case("F26-S10")
ha_case("F26-S11")


@case("F26-S12")
def _(ctx):
    store = match_server.JobStore()

    def boom(_payload):
        raise RuntimeError("simulated crash")

    orig = match_server.match_walls
    match_server.match_walls = boom
    try:
        jid = store.create(
            {"pixel_size": 5, "golden_walls": [[0, 0]], "live_walls": [[0, 0]]}
        )
        for _ in range(100):
            job = store.get(jid)
            if job["status"] == "failed":
                assert "crash" in (job.get("error") or "")
                break
            time.sleep(0.05)
        else:
            raise AssertionError("job never failed")
    finally:
        match_server.match_walls = orig


@case("F26-S13")
def _(ctx):
    with pytest.raises(ValueError, match="too large|occupancy"):
        match_walls(
            {
                "pixel_size": 5,
                "golden_walls": [[0, 0]],
                "live_walls": [[0, 0], [10000, 10000]],
                "search_window_cm": 0,
                "force_cpu": True,
            }
        )


@case("F26-S14")
def _(ctx):
    with pytest.raises(ValueError, match="search_window"):
        match_walls(
            {
                "pixel_size": 5,
                "golden_walls": [[0, 0]],
                "live_walls": [[0, 0]],
                "search_window_cm": -1,
            }
        )


@case("F26-S15")
def _(ctx):
    with pytest.raises(ValueError, match="theta_step"):
        match_walls(
            {
                "pixel_size": 5,
                "golden_walls": [[0, 0]],
                "live_walls": [[0, 0]],
                "theta_step_deg": 0,
            }
        )


@case("F26-S16")
def _(ctx):
    result = match_walls(_payload(_box_map(), _box_map()))
    assert "confidence" in result
    assert "forward_overlap" in result
    assert "backward_overlap" in result


@case("F26-S17")
def _(ctx):
    tiny = {
        "metaData": {"version": 2},
        "size": {"x": 10, "y": 10},
        "pixelSize": 5,
        "layers": [
            {"type": "wall", "compressedPixels": [0, 0, 1]},
            {"type": "floor", "compressedPixels": [1, 1, 1]},
        ],
        "entities": [],
    }
    body = _payload(_box_map(), tiny)
    result = match_walls(body)
    assert result["confidence"] < 0.55


@case("F26-S18")
def _(ctx):
    text = (_ENGINE_DIR / "server.py").read_text()
    assert "8090" in text
    assert "no built-in auth" in text.lower() or "restrict reachability" in text.lower()


@case("F26-S19")
def _(ctx):
    unit = (_ENGINE_DIR / "map-matcher-gpu.service").read_text()
    assert "map-matcher-gpu" in unit
    assert "/opt/map-matcher-gpu" in unit


@case("F26-S20")
def _(ctx):
    body = _payload(_box_map(), _box_map())
    body["golden_charger_cm"] = "bad"
    with pytest.raises(ValueError, match="charger"):
        match_walls(body)


@case("F26-S21")
def _(ctx):
    text = (_ENGINE_DIR / "server.py").read_text()
    assert "405" in text
    assert "method not allowed" in text


@case("F26-S22")
def _(ctx):
    with pytest.raises(ValueError, match="schema"):
        transform_from_result({"dy_cm": 0, "theta_rad": 0, "confidence": 1})


@case("F26-S23")
def _(ctx):
    text = (_ENGINE_DIR / "server.py").read_text()
    assert "MAX_BODY_BYTES" in text


ha_case("F26-S24")


@case("F26-S25")
def _(ctx):
    # Hard default stays off; dashboard helper arms rematch explicitly.
    from robots_second_brain.const import DEFAULT_LIVE_MATCH_ENTITY

    assert EDITOR_AUTO_REMATCH is False
    assert DEFAULT_LIVE_MATCH_ENTITY.endswith("live_matching")
