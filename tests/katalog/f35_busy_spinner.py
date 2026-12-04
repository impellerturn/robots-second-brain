"""F35 — Busy spinner / action status (frontend-covered)."""

from __future__ import annotations

from tests.katalog_registry import frontend_case

for _cid in (
    *[f"F35-G{g:02d}" for g in range(1, 11)],
    *[f"F35-S{s:02d}" for s in range(1, 26)],
):
    frontend_case(_cid)
