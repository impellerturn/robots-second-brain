"""F11 Scan-bis-matchbar katalog (hybrid: clean then freepace GoTo)."""

from __future__ import annotations

import asyncio
import copy
import math

import pytest

from tests.katalog_registry import case, ha_case
from tests.fakes import FakeValetudoApi
from robots_second_brain.map_io import parse_map
from robots_second_brain.scan_match import (
    DEFAULT_SCAN_MAX_SECONDS,
    ScanUntilMatchAbort,
    ScanUntilMatchTimeout,
    clamp_scan_max_seconds,
    is_sufficiently_matchable,
    pick_freespace_targets,
    run_scan_until_match,
    validate_min_confidence,
)


class InstantNav:
    """Test double: one GoTo to the last waypoint, no sleeps."""

    def __init__(self, api: FakeValetudoApi) -> None:
        self._api = api
        self.cancelled = False
        self.last_waypoints = None
        self._fusion_golden = None
        self._fusion_transform = None

    def set_map_fusion_context(self, golden, transform) -> None:
        """Match NavigationController API used by scan_match (F11-G06)."""
        self._fusion_golden = golden
        self._fusion_transform = transform

    def plan_route(self, live, start_cm, goal_cm, *, spacing_cm=120.0):
        """Minimal plan: drive straight to the goal (scan unit double)."""
        from types import SimpleNamespace

        goal = (float(goal_cm[0]), float(goal_cm[1]))
        return SimpleNamespace(drive_live_cm=[goal], goal_live_cm=goal)

    async def plan_route_async(self, live, start_cm, goal_cm, *, spacing_cm=120.0, **_kwargs):
        return self.plan_route(live, start_cm, goal_cm, spacing_cm=spacing_cm)

    async def run_waypoints(
        self, waypoints, room=None, on_progress=None, goal_cm=None
    ) -> None:
        if self.cancelled:
            raise asyncio.CancelledError()
        if not waypoints:
            return
        self.last_waypoints = list(waypoints)
        if on_progress:
            goal = goal_cm or waypoints[-1]
            result = on_progress(
                {
                    "status": "navigating",
                    "path_cm": [list(p) for p in waypoints],
                    "goal_cm": list(goal),
                    "target_cm": list(goal),
                }
            )
            if asyncio.iscoroutine(result):
                await result
        x, y = waypoints[-1]
        await self._api.goto(x, y)

    async def cancel(self) -> None:
        self.cancelled = True


def _floor_blob(cx: int = 100, cy: int = 100, w: int = 30, h: int = 30) -> list[int]:
    out: list[int] = []
    for y in range(cy, cy + h):
        out.extend([cx, y, w])
    return out


def _session_map(
    *,
    floor_cp: list[int] | None = None,
    wall_cp: list[int] | None = None,
    robot_cm: tuple[float, float] = (500.0, 500.0),
    charger_cm: tuple[float, float] | None = (500.0, 500.0),
    pixel_size: int = 5,
) -> dict:
    entities = [
        {
            "type": "robot_position",
            "points": [robot_cm[0], robot_cm[1]],
            "metaData": {"angle": 0},
        }
    ]
    if charger_cm is not None:
        entities.append(
            {"type": "charger_location", "points": [charger_cm[0], charger_cm[1]]}
        )
    layers = []
    if floor_cp is not None:
        layers.append(
            {
                "type": "floor",
                "compressedPixels": floor_cp,
                "dimensions": {"pixelCount": max(1, len(floor_cp) // 3)},
                "metaData": {},
            }
        )
    if wall_cp is not None:
        layers.append(
            {
                "type": "wall",
                "compressedPixels": wall_cp,
                "dimensions": {"pixelCount": max(1, len(wall_cp) // 3)},
                "metaData": {},
            }
        )
    return {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 5120, "y": 5120},
        "pixelSize": pixel_size,
        "layers": layers,
        "entities": entities,
    }


class _Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


async def _noop_sleep(_seconds: float) -> None:
    return None


def _run(coro):
    return asyncio.run(coro)


def _cheap_match(confidence: float):
    """Avoid full attic match_maps in unit scans (tens of seconds each)."""
    from robots_second_brain.transform import MapTransform

    def _fn(_golden, _live):
        return MapTransform(0.0, 0.0, 0.0, confidence)

    return _fn


def _match_after_n_polls(weak: float, strong: float, after: int):
    from robots_second_brain.transform import MapTransform

    state = {"n": 0}

    def _fn(_golden, _live):
        state["n"] += 1
        conf = strong if state["n"] > after else weak
        return MapTransform(1.0, -1.0, 0.0, conf)

    return _fn


@case("F11-G01")
def _(ctx):
    api = FakeValetudoApi(copy.deepcopy(ctx["tiny_map"]))
    api.robot_cm = (50.0, 50.0)
    nav = InstantNav(api)
    events: list[dict] = []

    async def on_progress(d):
        events.append(d)

    transform = _run(
        run_scan_until_match(
            api,
            nav,  # type: ignore[arg-type]
            ctx["tiny_map"],
            min_confidence=0.5,
            max_seconds=60,
            on_progress=on_progress,
            sleep_fn=_noop_sleep,
            match_fn=_cheap_match(0.9),
        )
    )
    assert transform.confidence >= 0.5
    assert api.goto_calls == []
    assert "start" not in api.basic_calls
    assert events[-1]["status"] == "matched"


@case("F11-G02")
def _(ctx):
    # Weak at first; after clean start + rematch polls, confidence rises.
    poor = _session_map(
        floor_cp=_floor_blob(80, 80, 40, 40),
        wall_cp=[80, 80, 5],
        robot_cm=(500.0, 500.0),
        charger_cm=(500.0, 500.0),
    )
    api = FakeValetudoApi(poor)
    api.robot_cm = (500.0, 500.0)
    nav = InstantNav(api)
    transform = _run(
        run_scan_until_match(
            api,
            nav,  # type: ignore[arg-type]
            poor,
            min_confidence=0.75,
            max_seconds=120,
            clean_phase_seconds=60,
            sleep_fn=_noop_sleep,
            match_fn=_match_after_n_polls(0.4, 0.85, after=1),
        )
    )
    assert transform.confidence >= 0.75
    assert "start" in api.basic_calls
    assert "stop" in api.basic_calls
    assert api.goto_calls == []


@case("F11-G03")
def _(ctx):
    live = parse_map(
        _session_map(
            floor_cp=_floor_blob(50, 50, 60, 60),
            wall_cp=[200, 200, 10],
            robot_cm=(300.0, 300.0),
        )
    )
    targets = pick_freespace_targets(live, (300.0, 300.0), limit=5)
    assert targets
    floor = set(live.floor.pixels)  # type: ignore[union-attr]
    wall = set(live.wall.pixels) if live.wall else set()
    ps = live.pixel_size
    for x_cm, y_cm in targets:
        cell = (int(round(x_cm / ps)), int(round(y_cm / ps)))
        assert any(
            abs(cell[0] - fx) <= 2 and abs(cell[1] - fy) <= 2 for fx, fy in floor
        )
        assert cell not in wall


@case("F11-G04")
def _(ctx):
    api = FakeValetudoApi(copy.deepcopy(ctx["tiny_map"]))
    api.robot_cm = (50.0, 50.0)
    nav = InstantNav(api)
    transform = _run(
        run_scan_until_match(
            api,
            nav,  # type: ignore[arg-type]
            ctx["tiny_map"],
            min_confidence=0.5,
            max_seconds=600,
            sleep_fn=_noop_sleep,
            match_fn=_cheap_match(0.9),
        )
    )
    assert transform.confidence >= 0.5
    assert api.goto_calls == []
    assert "start" not in api.basic_calls


@case("F11-G05")
def _(ctx):
    from robots_second_brain.scan_match import async_is_sufficiently_matchable
    from robots_second_brain.transform import MapTransform

    def _fixed(_g, _l):
        return MapTransform(0.0, 0.0, 0.0, 0.8)

    tiny = parse_map(ctx["tiny_map"])
    ok_high, t_high = _run(
        async_is_sufficiently_matchable(tiny, tiny, 0.99, match_fn=_fixed)
    )
    ok_low, t_low = _run(
        async_is_sufficiently_matchable(tiny, tiny, 0.1, match_fn=_fixed)
    )
    assert t_high.confidence == t_low.confidence == 0.8
    assert ok_low is True
    assert ok_high is False


@case("F11-G06")
def _(ctx):
    poor = _session_map(
        floor_cp=_floor_blob(80, 80, 40, 40),
        wall_cp=[80, 80, 5],
        robot_cm=(500.0, 500.0),
    )
    api = FakeValetudoApi(poor)
    api.robot_cm = (500.0, 500.0)
    nav = InstantNav(api)
    events: list[dict] = []

    async def on_progress(d):
        events.append(copy.deepcopy(d))

    _run(
        run_scan_until_match(
            api,
            nav,  # type: ignore[arg-type]
            poor,
            min_confidence=0.75,
            max_seconds=120,
            clean_phase_seconds=60,
            on_progress=on_progress,
            sleep_fn=_noop_sleep,
            match_fn=_match_after_n_polls(0.4, 0.85, after=1),
        )
    )
    assert any(e.get("attempt", 0) >= 1 for e in events)
    assert any(e.get("confidence") is not None for e in events)
    assert any(e.get("mode") == "cleaning" for e in events)
    with_transform = [e for e in events if isinstance(e.get("transform"), dict)]
    assert with_transform
    assert with_transform[0]["transform"].get("confidence") is not None
    assert "dx_cm" in with_transform[0]["transform"]

    # Phase-2 GoTo must publish path_cm + target_cm for the map card (F11).
    roomy = _session_map(
        floor_cp=_floor_blob(40, 40, 80, 80),
        robot_cm=(400.0, 400.0),
    )
    api2 = FakeValetudoApi(roomy)
    api2.robot_cm = (400.0, 400.0)
    nav2 = InstantNav(api2)
    goto_events: list[dict] = []

    async def on_goto(d):
        goto_events.append(copy.deepcopy(d))

    _run(
        run_scan_until_match(
            api2,
            nav2,  # type: ignore[arg-type]
            roomy,
            min_confidence=0.75,
            max_seconds=60,
            clean_phase_seconds=0,
            on_progress=on_goto,
            sleep_fn=_noop_sleep,
            match_fn=_match_after_n_polls(0.3, 0.9, after=2),
        )
    )
    assert any(e.get("mode") == "goto" for e in goto_events)
    with_path = [e for e in goto_events if e.get("path_cm")]
    assert with_path
    assert with_path[0]["target_cm"] is not None
    assert api2.goto_calls


@case("F11-G07")
def _(ctx):
    live = parse_map(
        _session_map(
            floor_cp=_floor_blob(40, 40, 80, 80),
            robot_cm=(400.0, 400.0),
        )
    )
    first = pick_freespace_targets(live, (400.0, 400.0), min_separation_cm=150, limit=3)
    assert first
    second = pick_freespace_targets(
        live, (400.0, 400.0), visited_cm=first, min_separation_cm=150, limit=3
    )
    for a in first:
        for b in second:
            assert math.hypot(a[0] - b[0], a[1] - b[1]) >= 150 - 1e-6

    # Bathroom + east corridor: prefer goals toward unexplored corridor, not wall scrubbing.
    wall_cp: list[int] = []
    for y in range(39, 62):
        wall_cp.extend([39, y, 1])
        if y < 48 or y > 52:
            wall_cp.extend([61, y, 1])
    for x in range(40, 61):
        wall_cp.extend([x, 39, 1])
        wall_cp.extend([x, 61, 1])
    bath = parse_map(
        _session_map(
            floor_cp=_floor_blob(40, 40, 21, 21) + _floor_blob(61, 48, 40, 5),
            wall_cp=wall_cp,
            robot_cm=(250.0, 250.0),
        )
    )
    outward = pick_freespace_targets(bath, (250.0, 250.0), limit=3)
    assert outward
    assert outward[0][0] >= 300.0


@case("F11-G08")
def _(ctx):
    api = FakeValetudoApi(copy.deepcopy(ctx["tiny_map"]))
    api.robot_cm = (50.0, 50.0)
    nav = InstantNav(api)
    transform = _run(
        run_scan_until_match(
            api,
            nav,  # type: ignore[arg-type]
            ctx["tiny_map"],
            min_confidence=0.5,
            max_seconds=30,
            sleep_fn=_noop_sleep,
            match_fn=_cheap_match(0.9),
        )
    )
    assert transform.confidence >= 0.5
    assert abs(transform.dx_cm) < 50 and abs(transform.dy_cm) < 50


ha_case("F11-G09")


@case("F11-G10")
def _(ctx):
    poor = _session_map(
        floor_cp=_floor_blob(80, 80, 40, 40),
        wall_cp=[80, 80, 5],
        robot_cm=(500.0, 500.0),
    )
    api = FakeValetudoApi(poor)
    api.robot_cm = (500.0, 500.0)
    nav = InstantNav(api)
    polls = {"n": 0}

    async def cancel_sleep(_seconds: float) -> None:
        polls["n"] += 1
        if polls["n"] >= 1:
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                poor,
                min_confidence=0.99,
                max_seconds=120,
                clean_phase_seconds=60,
                sleep_fn=cancel_sleep,
                match_fn=_cheap_match(0.4),
            )
        )
    assert "start" in api.basic_calls
    assert "stop" in api.basic_calls


@case("F11-S01")
def _(ctx):
    api = FakeValetudoApi(None)
    nav = InstantNav(api)
    with pytest.raises(ScanUntilMatchAbort):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                {"layers": [], "pixelSize": 5, "entities": []},
                min_confidence=0.75,
                max_seconds=5,
                sleep_fn=_noop_sleep,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S02")
def _(ctx):
    # Wall-only forever during clean phase → timeout (no endless abort loop).
    empty = _session_map(floor_cp=None, wall_cp=[10, 10, 2], robot_cm=(50.0, 50.0))
    empty["layers"] = [layer for layer in empty["layers"] if layer["type"] == "wall"]
    api = FakeValetudoApi(empty)
    api.robot_cm = (50.0, 50.0)
    nav = InstantNav(api)
    clock = _Clock()

    async def sleep_advance(seconds: float) -> None:
        clock.advance(max(seconds, 1.0))

    with pytest.raises(ScanUntilMatchTimeout):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.9,
                max_seconds=4,
                clean_phase_seconds=4,
                sleep_fn=sleep_advance,
                time_fn=clock,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S03")
def _(ctx):
    poor = _session_map(
        floor_cp=_floor_blob(80, 80, 40, 40),
        wall_cp=[80, 80, 5],
        robot_cm=(500.0, 500.0),
    )
    api = FakeValetudoApi(poor)
    api.robot_cm = (500.0, 500.0)
    nav = InstantNav(api)
    clock = _Clock()

    async def sleep_advance(seconds: float) -> None:
        clock.advance(max(seconds, 1.0))

    with pytest.raises(ScanUntilMatchTimeout):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.99,
                max_seconds=5,
                clean_phase_seconds=5,
                sleep_fn=sleep_advance,
                time_fn=clock,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S04")
def _(ctx):
    poor = _session_map(
        floor_cp=_floor_blob(80, 80, 40, 40),
        wall_cp=[80, 80, 5],
        robot_cm=(500.0, 500.0),
    )
    api = FakeValetudoApi(poor)
    api.robot_cm = (500.0, 500.0)
    api.fail_basic_start = True
    nav = InstantNav(api)
    with pytest.raises(ScanUntilMatchAbort, match="Cleaning start failed"):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.99,
                max_seconds=60,
                clean_phase_seconds=30,
                sleep_fn=_noop_sleep,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S05")
def _(ctx):
    api = FakeValetudoApi(copy.deepcopy(ctx["golden_raw"]))
    api.auth_error = True
    nav = InstantNav(api)
    with pytest.raises(ScanUntilMatchAbort):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.5,
                max_seconds=30,
                sleep_fn=_noop_sleep,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S06")
def _(ctx):
    api = FakeValetudoApi(copy.deepcopy(ctx["golden_raw"]))
    api.fail_get_map = True
    nav = InstantNav(api)
    with pytest.raises(ScanUntilMatchAbort, match="Map fetch failed"):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.5,
                max_seconds=30,
                sleep_fn=_noop_sleep,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S07")
def _(ctx):
    # No robot pose: clean phase still runs; with short budget → timeout, not pose abort.
    raw = _session_map(
        floor_cp=_floor_blob(80, 80, 40, 40),
        wall_cp=[80, 80, 5],
        robot_cm=(500.0, 500.0),
    )
    raw["entities"] = [e for e in raw["entities"] if e["type"] != "robot_position"]
    api = FakeValetudoApi(raw)
    api.robot_cm = None
    nav = InstantNav(api)
    clock = _Clock()

    async def sleep_advance(seconds: float) -> None:
        clock.advance(max(seconds, 1.0))

    with pytest.raises(ScanUntilMatchTimeout):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.99,
                max_seconds=3,
                clean_phase_seconds=3,
                sleep_fn=sleep_advance,
                time_fn=clock,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S08")
def _(ctx):
    with pytest.raises(ValueError):
        clamp_scan_max_seconds(0)
    with pytest.raises(ValueError):
        clamp_scan_max_seconds(-5)


@case("F11-S09")
def _(ctx):
    with pytest.raises(ValueError):
        validate_min_confidence(-0.1)
    with pytest.raises(ValueError):
        validate_min_confidence(1.1)


ha_case("F11-S10")


@case("F11-S11")
def _(ctx):
    poor = _session_map(
        floor_cp=_floor_blob(80, 80, 40, 40),
        wall_cp=[80, 80, 5],
        robot_cm=(500.0, 500.0),
    )
    api = FakeValetudoApi(poor)
    api.robot_cm = (500.0, 500.0)
    api.state_value = "error"
    nav = InstantNav(api)
    with pytest.raises(ScanUntilMatchAbort, match="error"):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.99,
                max_seconds=30,
                clean_phase_seconds=10,
                sleep_fn=_noop_sleep,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S12")
def _(ctx):
    # Already cleaning when scan starts → no second start; rematch until timeout.
    poor = _session_map(
        floor_cp=_floor_blob(80, 80, 40, 40),
        wall_cp=[80, 80, 5],
        robot_cm=(500.0, 500.0),
    )
    api = FakeValetudoApi(poor)
    api.robot_cm = (500.0, 500.0)
    api.state_value = "cleaning"
    nav = InstantNav(api)
    clock = _Clock()

    async def sleep_advance(seconds: float) -> None:
        clock.advance(max(seconds, 1.0))

    with pytest.raises(ScanUntilMatchTimeout):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.99,
                max_seconds=3,
                clean_phase_seconds=3,
                sleep_fn=sleep_advance,
                time_fn=clock,
            match_fn=_cheap_match(0.2),
            )
        )
    assert "start" not in api.basic_calls
    assert "stop" in api.basic_calls


@case("F11-S13")
def _(ctx):
    wall_only = _session_map(floor_cp=None, wall_cp=[10, 10, 20], robot_cm=(50.0, 50.0))
    wall_only["layers"] = [
        layer for layer in wall_only["layers"] if layer["type"] == "wall"
    ]
    api = FakeValetudoApi(wall_only)
    api.robot_cm = (50.0, 50.0)
    nav = InstantNav(api)
    clock = _Clock()

    async def sleep_advance(seconds: float) -> None:
        clock.advance(max(seconds, 1.0))

    with pytest.raises(ScanUntilMatchTimeout):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.9,
                max_seconds=3,
                clean_phase_seconds=3,
                sleep_fn=sleep_advance,
                time_fn=clock,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S14")
def _(ctx):
    # Tiny floor + clean_phase=0 → GoTo finds no distant targets → timeout.
    tiny = _session_map(
        floor_cp=[100, 100, 1],
        wall_cp=[100, 100, 1],
        robot_cm=(500.0, 500.0),
    )
    api = FakeValetudoApi(tiny)
    api.robot_cm = (500.0, 500.0)
    nav = InstantNav(api)
    clock = _Clock()

    async def sleep_advance(seconds: float) -> None:
        clock.advance(max(seconds, 0.5))

    with pytest.raises((ScanUntilMatchTimeout, ScanUntilMatchAbort)):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.99,
                max_seconds=3,
                clean_phase_seconds=0,
                sleep_fn=sleep_advance,
                time_fn=clock,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S15")
def _(ctx):
    other = _session_map(
        floor_cp=_floor_blob(10, 10, 20, 20),
        wall_cp=[10, 10, 20],
        robot_cm=(100.0, 100.0),
        charger_cm=(100.0, 100.0),
    )
    api = FakeValetudoApi(other)
    api.robot_cm = (100.0, 100.0)
    nav = InstantNav(api)
    clock = _Clock()

    async def sleep_advance(seconds: float) -> None:
        clock.advance(max(seconds, 1.0))

    with pytest.raises(ScanUntilMatchTimeout):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.9,
                max_seconds=4,
                clean_phase_seconds=4,
                sleep_fn=sleep_advance,
                time_fn=clock,
            match_fn=_cheap_match(0.2),
            )
        )


ha_case("F11-S16")


@case("F11-S17")
def _(ctx):
    # Cancel during clean poll sleep — not matched; stop sent.
    poor = _session_map(
        floor_cp=_floor_blob(80, 80, 40, 40),
        wall_cp=[80, 80, 5],
        robot_cm=(500.0, 500.0),
    )
    api = FakeValetudoApi(poor)
    api.robot_cm = (500.0, 500.0)
    nav = InstantNav(api)

    async def cancel_sleep(_seconds: float) -> None:
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.99,
                max_seconds=60,
                clean_phase_seconds=30,
                sleep_fn=cancel_sleep,
            match_fn=_cheap_match(0.2),
            )
        )
    assert "stop" in api.basic_calls


@case("F11-S18")
def _(ctx):
    assert clamp_scan_max_seconds(900) == DEFAULT_SCAN_MAX_SECONDS
    assert clamp_scan_max_seconds(900, allow_over_cap=True) == 900


@case("F11-S19")
def _(ctx):
    api = FakeValetudoApi({"layers": [], "pixelSize": 5, "entities": [], "size": {}})
    nav = InstantNav(api)
    with pytest.raises((ScanUntilMatchAbort, ValueError)):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.5,
                max_seconds=20,
                sleep_fn=_noop_sleep,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S20")
def _(ctx):
    api = FakeValetudoApi(copy.deepcopy(ctx["golden_raw"]))
    api.robot_cm = (2547.0, 2563.0)
    nav = InstantNav(api)
    with pytest.raises(Exception):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                {"layers": "bad"},
                min_confidence=0.5,
                max_seconds=20,
                sleep_fn=_noop_sleep,
            match_fn=_cheap_match(0.2),
            )
        )


ha_case("F11-S21")
ha_case("F11-S22")


@case("F11-S23")
def _(ctx):
    api = FakeValetudoApi(copy.deepcopy(ctx["golden_raw"]))
    api.robot_cm = (2547.0, 2563.0)
    nav = InstantNav(api)

    async def bad_progress(_d):
        raise RuntimeError("progress boom")

    with pytest.raises(RuntimeError, match="progress boom"):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.5,
                max_seconds=30,
                on_progress=bad_progress,
                sleep_fn=_noop_sleep,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S24")
def _(ctx):
    poor = _session_map(
        floor_cp=_floor_blob(80, 80, 40, 40),
        wall_cp=[80, 80, 5],
        robot_cm=(500.0, 500.0),
    )
    api = FakeValetudoApi(poor)
    api.robot_cm = (500.0, 500.0)
    nav = InstantNav(api)
    clock = _Clock()

    async def sleep_advance(seconds: float) -> None:
        clock.advance(max(seconds, 2.0))

    with pytest.raises(ScanUntilMatchTimeout):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.99,
                max_seconds=6,
                clean_phase_seconds=6,
                sleep_fn=sleep_advance,
                time_fn=clock,
            match_fn=_cheap_match(0.2),
            )
        )


@case("F11-S25")
def _(ctx):
    poor = _session_map(
        floor_cp=_floor_blob(80, 80, 40, 40),
        wall_cp=[80, 80, 5],
        robot_cm=(500.0, 500.0),
    )
    api = FakeValetudoApi(poor)
    api.robot_cm = (500.0, 500.0)
    nav = InstantNav(api)
    clock = _Clock()
    last: dict = {}

    async def on_progress(d):
        last.update(d)

    async def sleep_advance(seconds: float) -> None:
        clock.advance(max(seconds, 1.0))

    with pytest.raises(ScanUntilMatchTimeout):
        _run(
            run_scan_until_match(
                api,
                nav,  # type: ignore[arg-type]
                ctx["golden_raw"],
                min_confidence=0.99,
                max_seconds=4,
                clean_phase_seconds=4,
                on_progress=on_progress,
                sleep_fn=sleep_advance,
                time_fn=clock,
            match_fn=_cheap_match(0.2),
            )
        )
    assert last.get("status") == "timeout"
    assert last.get("status") != "matched"
    if last.get("confidence") is not None:
        assert last["confidence"] < 0.99
