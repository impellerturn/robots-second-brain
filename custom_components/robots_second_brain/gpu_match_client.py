"""Async HTTP client for the optional remote GPU map-matcher service."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .map_io import ValetudoMap
from .transform import MapTransform

_LOGGER = logging.getLogger(__name__)

DEFAULT_GPU_MATCH_URL = ""
DEFAULT_JOB_TIMEOUT_S = 120.0
DEFAULT_POLL_INTERVAL_S = 0.15


def walls_payload(
    golden: ValetudoMap,
    live: ValetudoMap,
    *,
    search_window_cm: float | None = None,
    search_step_cm: float | None = None,
    theta_window_deg: float | None = None,
    theta_step_deg: float | None = None,
    refine: bool = True,
    mode: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Serialize two maps into the GPU service request body."""
    if golden.pixel_size != live.pixel_size:
        raise ValueError(
            f"pixelSize mismatch: golden={golden.pixel_size} live={live.pixel_size}"
        )
    if not golden.wall or not live.wall:
        raise ValueError("golden and live maps need wall layers")
    body: dict[str, Any] = {
        "pixel_size": int(golden.pixel_size),
        "golden_pixel_size": int(golden.pixel_size),
        "live_pixel_size": int(live.pixel_size),
        "golden_walls": [[int(x), int(y)] for x, y in golden.wall.pixels],
        "live_walls": [[int(x), int(y)] for x, y in live.wall.pixels],
        "refine": refine,
    }
    if mode:
        body["mode"] = str(mode)
    if golden.charger_cm is not None:
        body["golden_charger_cm"] = [float(golden.charger_cm[0]), float(golden.charger_cm[1])]
    if live.charger_cm is not None:
        body["live_charger_cm"] = [float(live.charger_cm[0]), float(live.charger_cm[1])]
    g_docks = [[float(x), float(y)] for x, y in golden.chargers_cm]
    l_docks = [[float(x), float(y)] for x, y in live.chargers_cm]
    if g_docks:
        body["golden_chargers_cm"] = g_docks
    if l_docks:
        body["live_chargers_cm"] = l_docks
    if live.floor and live.floor.pixels:
        body["live_floor"] = [[int(x), int(y)] for x, y in live.floor.pixels]
    if golden.floor and golden.floor.pixels:
        body["golden_floor"] = [[int(x), int(y)] for x, y in golden.floor.pixels]
    if live.robot_cm is not None:
        body["live_robot_cm"] = [float(live.robot_cm[0]), float(live.robot_cm[1])]
    if search_window_cm is not None:
        body["search_window_cm"] = float(search_window_cm)
    if search_step_cm is not None:
        body["search_step_cm"] = float(search_step_cm)
    if theta_window_deg is not None:
        body["theta_window_deg"] = float(theta_window_deg)
    if theta_step_deg is not None:
        body["theta_step_deg"] = float(theta_step_deg)
    # Particle-filter knobs (n_particles, cardinal_bias, …) pass through.
    for key, value in extra.items():
        if value is not None:
            body[key] = value
    return body


def transform_from_result(result: dict[str, Any]) -> MapTransform:
    """Parse GPU/CPU match response into MapTransform; raises on schema break."""
    try:
        dx = float(result["dx_cm"])
        dy = float(result["dy_cm"])
        theta = float(result["theta_rad"])
        confidence = float(result["confidence"])
    except (KeyError, TypeError, ValueError) as err:
        raise ValueError(f"invalid match result schema: {err}") from err
    return MapTransform(
        dx_cm=dx,
        dy_cm=dy,
        theta_rad=theta,
        confidence=max(0.0, min(1.0, confidence)),
    )


async def async_match_via_gpu(
    session: ClientSession,
    base_url: str,
    golden: ValetudoMap,
    live: ValetudoMap,
    *,
    timeout_s: float = DEFAULT_JOB_TIMEOUT_S,
    poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
    **match_kwargs: Any,
) -> tuple[MapTransform, dict[str, Any]]:
    """Submit async job, poll until done. Does not block the event loop.

    Returns (transform, raw_result_meta).
    """
    url = base_url.rstrip("/")
    body = walls_payload(golden, live, **match_kwargs)
    timeout = ClientTimeout(total=timeout_s)
    async with session.post(f"{url}/v1/jobs", json=body, timeout=timeout) as resp:
        if resp.status >= 400:
            text = await resp.text()
            raise ClientError(f"GPU match job create failed HTTP {resp.status}: {text}")
        created = await resp.json(content_type=None)
    job_id = created.get("job_id")
    if not job_id:
        raise ValueError("GPU match response missing job_id")

    deadline = asyncio.get_running_loop().time() + timeout_s
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError(f"GPU match job {job_id} timed out after {timeout_s}s")
        poll_timeout = ClientTimeout(total=min(10.0, max(1.0, remaining)))
        async with session.get(
            f"{url}/v1/jobs/{job_id}", timeout=poll_timeout
        ) as resp:
            if resp.status == 404:
                raise ValueError(f"unknown GPU job_id {job_id}")
            if resp.status >= 400:
                text = await resp.text()
                raise ClientError(f"GPU job poll failed HTTP {resp.status}: {text}")
            job = await resp.json(content_type=None)
        status = job.get("status")
        if status == "done":
            result = job.get("result") or {}
            return transform_from_result(result), result
        if status == "failed":
            raise RuntimeError(job.get("error") or f"GPU job {job_id} failed")
        await asyncio.sleep(min(poll_interval_s, max(0.05, remaining)))
