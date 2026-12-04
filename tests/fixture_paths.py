"""Resolve public synthetic vs local private test fixtures."""

from __future__ import annotations

import os
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]

# Public fixture folders. A same-named copy under testdata/private/ wins locally.
FIXTURE_NAMES: tuple[str, ...] = (
    "room_a_partial",
    "full_map",
    "hall_partial",
    "room_b_absent",
    "room_b_partial",
)


def repo_root() -> Path:
    return _ROOT


def fixture_dir(name: str, *, required: bool = True) -> Path | None:
    """Prefer ``testdata/private/<alias>`` when present, else ``testdata/synthetic/<alias>``.

    Returns ``None`` when missing and ``required`` is False.
    """
    if name not in FIXTURE_NAMES:
        if required:
            raise FileNotFoundError(
                f"fixture {name!r} is not a public synthetic name; "
                f"known: {', '.join(FIXTURE_NAMES)}"
            )
        return None
    candidates = (name,)
    for cand in candidates:
        private = _ROOT / "testdata" / "private" / cand
        if (private / "golden_map.json").is_file():
            return private
    for cand in candidates:
        synthetic = _ROOT / "testdata" / "synthetic" / cand
        if (synthetic / "golden_map.json").is_file():
            return synthetic
    if required:
        raise FileNotFoundError(
            f"fixture {name!r} missing under testdata/private or testdata/synthetic "
            f"(tried {candidates}); run scripts/generate_synthetic_fixtures.py"
        )
    return None


def match_service_url(*, role: str = "test") -> str | None:
    """GPU match HTTP base URL from env only (no hardcoded LAN defaults).

    ``RSB_MATCH_URL`` overrides. Else ``RSB_MATCH_URL_TEST`` / ``RSB_MATCH_URL_PROD``.
    """
    override = os.environ.get("RSB_MATCH_URL", "").strip()
    if override:
        return override.rstrip("/")
    key = "RSB_MATCH_URL_PROD" if role == "prod" else "RSB_MATCH_URL_TEST"
    value = os.environ.get(key, "").strip()
    return value.rstrip("/") or None
