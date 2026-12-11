"""F27 GPU particle-filter match katalog."""

from __future__ import annotations

import asyncio
import math
import sys
import threading
import time
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

from robots_second_brain.const import DEFAULT_GPU_MATCH_MODE, EDITOR_AUTO_REMATCH
from robots_second_brain.gpu_match_client import (
    async_match_via_gpu,
    transform_from_result,
    walls_payload,
)
from robots_second_brain.map_io import parse_map
from rsb_core.brain.matcher import match_maps
from tests.katalog_registry import case

_ROOT = Path(__file__).resolve().parents[2]
_ENGINE_DIR = _ROOT / "gpu_match_service"
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))

import server as match_server  # noqa: E402
from particle import (  # noqa: E402
    WALL_ALIGN_INIT_DEG,
    _angle_diff_deg,
    _init_particles,
    _merge_close,
    _resample_near,
    _sample_theta_deg,
    match_walls_particle,
)

from tests.katalog.f26_gpu_match import _box_map  # noqa: E402


def _payload(golden, live, **kwargs):
    body = walls_payload(parse_map(golden), parse_map(live), mode="particle")
    body.update(
        {
            "force_cpu": True,
            "n_particles": 80,
            "n_min": 20,
            "max_rounds": 10,
            "search_window_cm": 80.0,
            "cardinal_bias": 0.9,
            "seed": 42,
            "refine": True,
            # Tiny synthetic boxes fail the prod min-live gate; unit tests score pose only.
            "live_visibility_gate": False,
        }
    )
    body.update(kwargs)
    return body


def _wait_job(store, jid, *, timeout_s: float = 30.0):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        job = store.get(jid)
        if job and job["status"] in ("done", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError(f"job {jid} did not finish")


@case("F27-G01")
def _(ctx):
    raw = _box_map()
    r = match_walls_particle(_payload(raw, raw))
    assert abs(r["dx_cm"]) < 15.0
    assert abs(r["dy_cm"]) < 15.0
    assert abs(math.degrees(r["theta_rad"])) < 8.0 or _angle_diff_deg(
        math.degrees(r["theta_rad"]), 0.0
    ) < 8.0
    assert r["confidence"] >= 0.5
    assert r["mode"] == "particle"
    assert r["backend"] == "cpu"


@case("F27-G02")
def _(ctx):
    g = _box_map()
    live = _box_map(dx_px=4)
    r = match_walls_particle(_payload(g, live))
    assert abs(r["dx_cm"] - 20.0) < 15.0
    assert abs(r["dy_cm"]) < 15.0


@case("F27-G03")
def _(ctx):
    g = _box_map(asymmetric=True)
    live = _box_map(asymmetric=True, theta_deg=90.0)
    r = match_walls_particle(
        _payload(g, live, search_window_cm=120.0, n_particles=120, n_min=30)
    )
    err = _angle_diff_deg(math.degrees(r["theta_rad"]), 90.0)
    assert err < 8.0, r
    assert r["confidence"] > 0.35


@case("F27-G04")
def _(ctx):
    r = match_walls_particle(_payload(_box_map(), _box_map()))
    assert r["rounds"] >= 1
    assert r["rounds"] == len(r["history"])
    assert r["n_final"] >= 1
    h0 = r["history"][0]
    for key in (
        "round",
        "n",
        "best_score",
        "dx_cm",
        "dy_cm",
        "theta_rad",
        "theta_deg",
        "scored_new",
        "scored_cached",
    ):
        assert key in h0
    assert h0["round"] == 1
    assert h0["scored_new"] == h0["n"]
    assert h0["scored_cached"] == 0
    if len(r["history"]) >= 2:
        assert r["history"][1]["scored_cached"] > 0


@case("F27-G05")
def _(ctx):
    r = match_walls_particle(
        _payload(
            _box_map(),
            _box_map(),
            n_particles=200,
            n_min=50,
            max_rounds=20,
        )
    )
    assert r["n_initial"] == 200
    assert r["n_final"] <= 50
    assert r["n_final"] < r["n_initial"]
    ns = [h["n"] for h in r["history"]]
    assert ns[0] == 200
    assert all(ns[i] >= ns[i + 1] for i in range(len(ns) - 1))


@case("F27-G06")
def _(ctx):
    rng = np.random.RandomState(7)
    n = 500
    _, _, th = _init_particles(rng, n, (50.0, 50.0), (50.0, 50.0), 50.0, 0.9, 3.0)
    near = sum(
        1
        for t in th
        if any(
            _angle_diff_deg(math.degrees(float(t)), c) <= 15.0
            for c in WALL_ALIGN_INIT_DEG
        )
    )
    assert near / float(n) >= 0.70
    # First four slots are exact charger-aligned cardinals.
    for i, deg in enumerate(WALL_ALIGN_INIT_DEG):
        assert _angle_diff_deg(math.degrees(float(th[i])), deg) < 1e-3


@case("F27-G07")
def _(ctx):
    dx = np.array([0.0, 1.0, 100.0], dtype=np.float32)
    dy = np.array([0.0, 1.0, 0.0], dtype=np.float32)
    th = np.array([0.0, math.radians(0.1), 0.0], dtype=np.float32)
    sc = np.array([0.9, 0.5, 0.8], dtype=np.float32)
    dx2, dy2, th2, sc2 = _merge_close(dx, dy, th, sc, 5.0, 0.3)
    assert dx2.size == 2
    assert float(sc2[0]) == pytest.approx(0.9, abs=1e-5)
    assert any(abs(float(x) - 0.8) < 1e-5 for x in sc2)


@case("F27-G08")
def _(ctx):
    store = match_server.JobStore()
    body = _payload(_box_map(), _box_map())
    body["mode"] = "particle"
    jid = store.create(body)
    job = _wait_job(store, jid)
    assert job["status"] == "done", job.get("error")
    assert job["result"]["mode"] == "particle"
    assert "dx_cm" in job["result"]
    assert "history" in job["result"]


@case("F27-G09")
def _(ctx):
    """Non-blocking client path: mode=particle reaches transform_from_result."""

    async def _run():
        session = MagicMock()

        class _Create:
            status = 202

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def json(self, content_type=None):
                return {"job_id": "pfjob1"}

            async def text(self):
                return ""

        class _Done:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def json(self, content_type=None):
                return {
                    "status": "done",
                    "result": {
                        "dx_cm": 1.0,
                        "dy_cm": 2.0,
                        "theta_rad": 0.0,
                        "confidence": 0.88,
                        "mode": "particle",
                    },
                }

            async def text(self):
                return ""

        session.post = MagicMock(return_value=_Create())
        session.get = MagicMock(return_value=_Done())
        g = parse_map(_box_map())
        transform, meta = await async_match_via_gpu(
            session,
            "http://example.invalid",
            g,
            g,
            timeout_s=5.0,
            mode="particle",
            n_particles=80,
            n_min=20,
        )
        assert transform.dx_cm == pytest.approx(1.0)
        assert transform.confidence == pytest.approx(0.88)
        assert meta["mode"] == "particle"
        # Post body carried mode=particle (non-blocking job API).
        _args, kwargs = session.post.call_args
        assert kwargs["json"]["mode"] == "particle"

    asyncio.run(_run())
    # When GPU mode is off / URL empty, local CPU grid matcher still works.
    g = parse_map(_box_map())
    local = match_maps(g, g)
    assert local.confidence >= 0.5


@case("F27-G10")
def _(ctx):
    r = match_walls_particle(_payload(_box_map(), _box_map(), refine=False))
    last = r["history"][-1]
    assert abs(last["dx_cm"] - r["dx_cm"]) < 1e-6
    assert abs(last["dy_cm"] - r["dy_cm"]) < 1e-6
    assert abs(last["theta_rad"] - r["theta_rad"]) < 1e-6
    assert last["best_score"] >= 0.0


@case("F27-S01")
def _(ctx):
    with pytest.raises(ValueError, match="n_particles"):
        match_walls_particle(_payload(_box_map(), _box_map(), n_particles=0))
    with pytest.raises(ValueError, match="n_particles"):
        match_walls_particle(_payload(_box_map(), _box_map(), n_particles=-3))


@case("F27-S02")
def _(ctx):
    with pytest.raises(ValueError, match="n_min"):
        match_walls_particle(_payload(_box_map(), _box_map(), n_particles=10, n_min=20))
    with pytest.raises(ValueError, match="n_min"):
        match_walls_particle(_payload(_box_map(), _box_map(), n_min=0))


@case("F27-S03")
def _(ctx):
    with pytest.raises(ValueError, match="elite_fraction"):
        match_walls_particle(_payload(_box_map(), _box_map(), elite_fraction=0))
    with pytest.raises(ValueError, match="elite_fraction"):
        match_walls_particle(_payload(_box_map(), _box_map(), elite_fraction=1.5))


@case("F27-S04")
def _(ctx):
    with pytest.raises(ValueError, match="empty"):
        match_walls_particle(
            {
                "pixel_size": 5,
                "golden_walls": [],
                "live_walls": [[0, 0]],
                "mode": "particle",
            }
        )
    with pytest.raises(ValueError, match="empty"):
        match_walls_particle(
            {
                "pixel_size": 5,
                "golden_walls": [[0, 0]],
                "live_walls": [],
                "mode": "particle",
            }
        )


@case("F27-S05")
def _(ctx):
    with pytest.raises(ValueError, match="mismatch"):
        match_walls_particle(
            {
                "pixel_size": 5,
                "golden_pixel_size": 5,
                "live_pixel_size": 10,
                "golden_walls": [[0, 0]],
                "live_walls": [[0, 0]],
                "mode": "particle",
            }
        )


@case("F27-S06")
def _(ctx):
    with pytest.raises(ValueError, match="max_rounds"):
        match_walls_particle(_payload(_box_map(), _box_map(), max_rounds=0))
    with pytest.raises(ValueError, match="max_rounds"):
        match_walls_particle(_payload(_box_map(), _box_map(), max_rounds=-1))


@case("F27-S07")
def _(ctx):
    with pytest.raises(ValueError, match="merge"):
        match_walls_particle(_payload(_box_map(), _box_map(), merge_xy_cm=-1))
    with pytest.raises(ValueError, match="merge"):
        match_walls_particle(_payload(_box_map(), _box_map(), merge_phi_deg=-0.1))


@case("F27-S08")
def _(ctx):
    r = match_walls_particle(_payload(_box_map(), _box_map(), force_cpu=True))
    assert r["backend"] == "cpu"
    assert math.isfinite(r["confidence"])
    assert math.isfinite(r["dx_cm"])


@case("F27-S09")
def _(ctx):
    with pytest.raises(ValueError, match="too large|occupancy"):
        match_walls_particle(
            {
                "pixel_size": 5,
                "golden_walls": [[0, 0]],
                "live_walls": [[0, 0], [10000, 10000]],
                "search_window_cm": 0,
                "mode": "particle",
                "n_particles": 10,
                "n_min": 5,
                "force_cpu": True,
            }
        )


@case("F27-S10")
def _(ctx):
    """Two particle jobs on one JobStore both finish (GPU work serialized)."""
    store = match_server.JobStore()
    body = _payload(_box_map(), _box_map(), n_particles=40, n_min=15, max_rounds=4)
    a = store.create(body)
    b = store.create(body)
    ja = _wait_job(store, a)
    jb = _wait_job(store, b)
    assert ja["status"] == "done", ja.get("error")
    assert jb["status"] == "done", jb.get("error")
    assert ja["result"]["mode"] == "particle"
    assert jb["result"]["mode"] == "particle"


@case("F27-S11")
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
                return {"job_id": "stuck-pf"}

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
                mode="particle",
            )

    asyncio.run(_run())


@case("F27-S12")
def _(ctx):
    assert match_server.JOBS.get("nope-particle") is None
    # HTTP 404 path for unknown job id.
    httpd = match_server._ThreadingHTTPServer(("127.0.0.1", 0), match_server.Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/v1/jobs/nope-particle")
        resp = conn.getresponse()
        body = resp.read().decode("utf-8")
        assert resp.status == 404
        assert "unknown" in body
        conn.close()
    finally:
        httpd.shutdown()


@case("F27-S13")
def _(ctx):
    with pytest.raises(ValueError):
        match_walls_particle("bad")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        match_walls_particle(None)  # type: ignore[arg-type]


@case("F27-S14")
def _(ctx):
    with pytest.raises(ValueError, match="cardinal_bias"):
        match_walls_particle(_payload(_box_map(), _box_map(), cardinal_bias=1.5))
    with pytest.raises(ValueError, match="cardinal_bias"):
        match_walls_particle(_payload(_box_map(), _box_map(), cardinal_bias=-0.1))


@case("F27-S15")
def _(ctx):
    tiny = {
        "metaData": {},
        "size": {"x": 10, "y": 10},
        "pixelSize": 5,
        "layers": [
            {"type": "wall", "compressedPixels": [0, 0, 1]},
            {"type": "floor", "compressedPixels": [1, 1, 1]},
        ],
        "entities": [],
    }
    # Tiny live keeps an honest score (no hard-zero visibility gate).
    r = match_walls_particle(
        _payload(
            _box_map(),
            tiny,
            n_particles=40,
            n_min=10,
            live_visibility_gate=True,
        )
    )
    assert 0.0 <= r["confidence"] <= 1.0
    assert r["confidence"] <= r["backward_overlap"] + 1e-6


@case("F27-S16")
def _(ctx):
    r = match_walls_particle(_payload(_box_map(), _box_map()))
    assert isinstance(r.get("history"), list) and r["history"]
    assert r["rounds"] == len(r["history"])


@case("F27-S17")
def _(ctx):
    r = match_walls_particle(
        _payload(_box_map(), _box_map(), n_particles=80, n_min=20, max_rounds=12)
    )
    assert r["n_final"] < r["n_initial"]
    # Shrink is ratcheted; never grows across history.
    ns = [h["n"] for h in r["history"]]
    assert all(ns[i] >= ns[i + 1] for i in range(len(ns) - 1))


@case("F27-S18")
def _(ctx):
    # Empty elite → resample reinits a full cloud (no crash).
    rng = np.random.RandomState(3)
    empty = np.array([], dtype=np.float32)
    dx, dy, th, scores = _resample_near(
        rng,
        empty,
        empty,
        empty,
        empty,
        25,
        40.0,
        5.0,
        0.3,
        0.9,
        3.0,
        (50.0, 50.0),
        (50.0, 50.0),
    )
    assert dx.shape == (25,)
    assert dy.shape == (25,)
    assert th.shape == (25,)
    assert scores.shape == (25,)
    assert not np.isfinite(scores).any()
    # All-zero scores on a tiny mismatched map still return a structured result.
    r = match_walls_particle(
        _payload(
            _box_map(),
            _box_map(dx_px=12),
            n_particles=30,
            n_min=10,
            max_rounds=3,
            search_window_cm=5.0,
            refine=False,
        )
    )
    assert "dx_cm" in r
    assert math.isfinite(r["confidence"])


@case("F27-S19")
def _(ctx):
    r = match_walls_particle(
        _payload(
            _box_map(),
            _box_map(),
            n_particles=60,
            n_min=15,
            search_window_cm=400.0,
            max_rounds=4,
        )
    )
    assert r["n_final"] >= 15
    assert r["n_final"] <= 60


@case("F27-S20")
def _(ctx):
    httpd = match_server._ThreadingHTTPServer(("127.0.0.1", 0), match_server.Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/v1/particle_match")
        resp = conn.getresponse()
        body = resp.read().decode("utf-8")
        assert resp.status == 405
        assert "method not allowed" in body
        conn.close()
    finally:
        httpd.shutdown()


@case("F27-S21")
def _(ctx):
    with pytest.raises(ValueError, match="schema"):
        transform_from_result({"dy_cm": 0, "theta_rad": 0, "confidence": 1})
    with pytest.raises(ValueError, match="schema"):
        transform_from_result(
            {"dx_cm": "x", "dy_cm": 0, "theta_rad": 0, "confidence": 1}
        )


@case("F27-S22")
def _(ctx):
    import socket

    assert match_server.MAX_BODY_BYTES >= 1024 * 1024
    httpd = match_server._ThreadingHTTPServer(("127.0.0.1", 0), match_server.Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        # Announce oversized Content-Length without streaming the body (avoids BrokenPipe).
        over = match_server.MAX_BODY_BYTES + 1
        req = (
            "POST /v1/particle_match HTTP/1.1\r\n"
            "Host: 127.0.0.1\r\n"
            f"Content-Length: {over}\r\n"
            "Content-Type: application/json\r\n"
            "Connection: close\r\n"
            "\r\n"
        ).encode("ascii")
        raw = b""
        last_err: Exception | None = None
        for _ in range(20):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                    sock.sendall(req)
                    raw = b""
                    while True:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        raw += chunk
                        if len(raw) > 65536:
                            break
                if b"400" in raw.split(b"\r\n", 1)[0] and b"too large" in raw:
                    break
            except OSError as err:
                last_err = err
                time.sleep(0.05)
        else:
            raise AssertionError(
                f"oversized body not rejected; raw={raw[:200]!r} err={last_err}"
            )
    finally:
        httpd.shutdown()


@case("F27-S23")
def _(ctx):
    """GPU host unreachable → client errors; local CPU matcher remains usable."""
    from aiohttp import ClientError

    async def _run():
        session = MagicMock()
        session.post = MagicMock(side_effect=ClientError("connection refused"))
        g = parse_map(_box_map())
        with pytest.raises(ClientError):
            await async_match_via_gpu(
                session,
                "http://192.0.2.1:8090",
                g,
                g,
                timeout_s=1.0,
                mode="particle",
            )

    asyncio.run(_run())
    g = parse_map(_box_map())
    fallback = match_maps(g, g)
    assert fallback.confidence >= 0.5


@case("F27-S24")
def _(ctx):
    rng = np.random.RandomState(1)
    near = 0
    n = 400
    for _ in range(n):
        deg = _sample_theta_deg(rng, 0.0, 3.0)
        if any(_angle_diff_deg(deg, c) <= 5.0 for c in WALL_ALIGN_INIT_DEG):
            near += 1
    assert near / float(n) < 0.35
    # Bias=1 still validates and piles on cardinals.
    deg = _sample_theta_deg(np.random.RandomState(2), 1.0, 0.0)
    assert any(_angle_diff_deg(deg, c) < 1e-6 for c in WALL_ALIGN_INIT_DEG)


@case("F27-S25")
def _(ctx):
    from pathlib import Path

    from robots_second_brain.const import (
        DEFAULT_LF_SIGMA_PX,
        DEFAULT_PARTICLE_N_PARTICLES,
        DEFAULT_PARTICLE_SCORE_MODE,
        MATCH_LOCK_WAIT_S,
    )

    assert EDITOR_AUTO_REMATCH is False
    assert DEFAULT_GPU_MATCH_MODE == "particle"
    assert DEFAULT_PARTICLE_N_PARTICLES == 800
    assert DEFAULT_LF_SIGMA_PX == 1.0
    assert DEFAULT_PARTICLE_SCORE_MODE == "likelihood"
    assert MATCH_LOCK_WAIT_S > 0
    coord = (
        Path(__file__).resolve().parents[2]
        / "custom_components"
        / "robots_second_brain"
        / "coordinator.py"
    ).read_text()
    assert "_schedule_editor_rematch" in coord
    assert "editor_light" in coord
    assert "async_create_task" in coord
    assert "_match_lock" in coord
    assert "MATCH_LOCK_WAIT_S" in coord
    # HA no longer runs a local CPU matcher; rematch goes through the brain.
    assert 'compute("match"' in coord or "compute('match'" in coord
    assert "Brain erforderlich" in coord
    assert "skipping CPU fallback" not in coord
