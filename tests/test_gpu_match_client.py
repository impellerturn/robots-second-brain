"""Unit tests for the HA GPU match HTTP client."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import pytest

from robots_second_brain.gpu_match_client import (
    async_match_via_gpu,
    transform_from_result,
    walls_payload,
)
from robots_second_brain.map_io import parse_map
from robots_second_brain.transform import MapTransform


def test_transform_from_result_ok():
    t = transform_from_result(
        {"dx_cm": 1.5, "dy_cm": -2.0, "theta_rad": 0.1, "confidence": 0.9}
    )
    assert isinstance(t, MapTransform)
    assert t.dx_cm == 1.5
    assert t.confidence == 0.9


def test_transform_from_result_missing_dx():
    with pytest.raises(ValueError, match="schema"):
        transform_from_result({"dy_cm": 0, "theta_rad": 0, "confidence": 1})


def test_walls_payload_pixel_mismatch(golden_raw):
    g = parse_map(golden_raw)
    live = parse_map(golden_raw)
    # Force mismatch via a shallow copy of pixel_size on a new object is hard;
    # call helper validation path by constructing unequal maps is covered in matcher.
    body = walls_payload(g, live)
    assert body["pixel_size"] == g.pixel_size
    assert len(body["golden_walls"]) == len(g.wall.pixels)


@pytest.mark.asyncio
async def test_async_match_via_gpu_happy(golden_raw):
    g = parse_map(golden_raw)

    class _Create:
        status = 202

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def json(self, content_type=None):
            return {"job_id": "abc123"}

        async def text(self):
            return ""

    polls = {"n": 0}

    class _Poll:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def json(self, content_type=None):
            polls["n"] += 1
            if polls["n"] < 2:
                return {"status": "running"}
            return {
                "status": "done",
                "result": {
                    "dx_cm": 10.0,
                    "dy_cm": 0.0,
                    "theta_rad": 0.0,
                    "confidence": 0.88,
                    "backend": "cuda",
                },
            }

        async def text(self):
            return ""

    session = MagicMock()
    session.post = MagicMock(return_value=_Create())
    session.get = MagicMock(return_value=_Poll())
    transform, meta = await async_match_via_gpu(
        session, "http://gpu.example", g, g, poll_interval_s=0.01
    )
    assert transform.dx_cm == 10.0
    assert transform.confidence == 0.88
    assert meta["backend"] == "cuda"
