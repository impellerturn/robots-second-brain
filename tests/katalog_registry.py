"""Registry of katalog case callables: fn(ctx) -> None."""

from __future__ import annotations

from typing import Any, Callable

CaseFn = Callable[[dict[str, Any]], None]
REGISTRY: dict[str, CaseFn] = {}
BLOCKERS: dict[str, str] = {}


def case(case_id: str):
    def deco(fn: CaseFn) -> CaseFn:
        REGISTRY[case_id] = fn
        return fn

    return deco


def blocker(case_id: str, reason: str):
    BLOCKERS[case_id] = reason

    @case(case_id)
    def _blocked(ctx: dict[str, Any]) -> None:
        from tests.conftest import katalog_skip

        katalog_skip(ctx["blockers_log"], case_id, reason)

    return _blocked


def ha_case(case_id: str):
    """Register a katalog ID implemented under tests/ha (not the unit runner)."""

    @case(case_id)
    def _ha(_ctx: dict[str, Any]) -> None:
        raise RuntimeError(
            f"{case_id} is an HA katalog case — run ./scripts/run_ha_tests.sh "
            "(or omit via --skip-ha / ./scripts/run_unit_tests.sh)"
        )

    return _ha


def frontend_case(case_id: str):
    """Register a katalog ID implemented under frontend/ (Vitest/Playwright)."""

    @case(case_id)
    def _fe(_ctx: dict[str, Any]) -> None:
        raise RuntimeError(
            f"{case_id} is a frontend katalog case — run "
            "./scripts/run_frontend_e2e_tests.sh "
            "(unit runner excludes FRONTEND_KATALOG_IDS)"
        )

    return _fe
