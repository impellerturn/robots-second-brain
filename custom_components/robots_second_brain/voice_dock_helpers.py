"""Pure helpers for F38: Valetudo retry class, dock goal, voice status.

No Home Assistant imports — unit-testable like ``map_io.merge_path_cm``.
Floor aliases for spoken room clean stay on the HA Assist / script side.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Sequence

# HTTP statuses that may be retried when the body looks transient.
_TRANSIENT_HTTP = frozenset({408, 500, 502, 503})
_TRANSIENT_BODY_TOKENS = ("miiotimeout", "miio timeout", "timeout", "temporarily")

# Backoff between attempts 1→2, 2→3, 3→(exhausted unused).
RETRY_BACKOFFS_S: tuple[float, ...] = (0.4, 0.8, 1.6)
MAX_REQUEST_ATTEMPTS = 3

DEFAULT_DOCK_ACCEPT_NEAR_CM = 100.0
DEFAULT_DOCK_HANDOFF_CM = 200.0
DEFAULT_DOCK_SEARCH_OFFSET_CM = 40.0
# How far a ring point may snap onto live floor and still count as "on freespace".
DEFAULT_DOCK_SEARCH_SNAP_CM = 15.0
DEFAULT_FLOOR_HINT = "floor"

_ROBOT_STATE_PHRASE = {
    "cleaning": "putzt",
    "returning": "fährt zur Ladestation",
    "returning_home": "fährt zur Ladestation",
    "docking": "dockt an",
    "docked": "steht an der Ladestation",
    "charging": "lädt",
    "idle": "ist bereit",
    "paused": "ist pausiert",
    "error": "meldet einen Fehler",
    "going": "fährt",
    "moving": "fährt",
    "manual_control": "wird gesteuert",
}


def is_transient_http_error(status: int, body: str | None = None) -> bool:
    """True when an HTTP error should be retried (F38).

    Retries 408 and 500/502/503 whose body mentions MiioTimeout / timeout /
    temporarily. Obvious 4xx (400/401/404/…) stay non-retryable except 408.
    """
    try:
        code = int(status)
    except (TypeError, ValueError):
        return False
    if code not in _TRANSIENT_HTTP:
        return False
    if code == 408:
        return True
    text = (body or "").lower()
    return any(tok in text for tok in _TRANSIENT_BODY_TOKENS)


def is_retryable_transport_error(exc: BaseException) -> bool:
    """Timeouts and aiohttp ClientError-like transport failures are retryable."""
    if isinstance(exc, (TimeoutError, asyncio_timeout_types())):
        return True
    # Avoid hard aiohttp import for pure unit tests of the classifier.
    name = type(exc).__name__
    module = type(exc).__module__ or ""
    if name in {"ClientError", "ClientConnectionError", "ClientPayloadError", "ServerTimeoutError"}:
        return True
    if "aiohttp" in module and "Client" in name:
        return True
    return False


def asyncio_timeout_types() -> tuple[type, ...]:
    """``asyncio.TimeoutError`` (alias of TimeoutError on 3.11+)."""
    import asyncio

    types: list[type] = [TimeoutError]
    ato = getattr(asyncio, "TimeoutError", None)
    if isinstance(ato, type) and ato not in types:
        types.append(ato)
    return tuple(types)


def select_dock_goal_live_cm(
    *,
    live_charger_cm: tuple[float, float] | None = None,
    live_chargers_cm: Sequence[tuple[float, float]] | None = None,
    golden_charger_cm: tuple[float, float] | None = None,
    apply_golden_to_live: Callable[[float, float], tuple[float, float]] | None = None,
) -> tuple[tuple[float, float] | None, str]:
    """Pick a dock goal in live-cm.

    Preference: single live charger → first of live chargers → golden charger
    transformed into live. Returns ``(goal_or_none, source)`` where source is
    ``live_charger`` / ``live_chargers`` / ``golden_transformed`` / ``none``.
    """
    if live_charger_cm is not None:
        return (float(live_charger_cm[0]), float(live_charger_cm[1])), "live_charger"
    for xy in live_chargers_cm or ():
        if xy is None or len(xy) < 2:
            continue
        return (float(xy[0]), float(xy[1])), "live_chargers"
    if golden_charger_cm is not None and apply_golden_to_live is not None:
        gx, gy = float(golden_charger_cm[0]), float(golden_charger_cm[1])
        lx, ly = apply_golden_to_live(gx, gy)
        return (float(lx), float(ly)), "golden_transformed"
    return None, "none"


def dock_search_ring_cm(
    dock_cm: tuple[float, float],
    *,
    offset_cm: float = DEFAULT_DOCK_SEARCH_OFFSET_CM,
) -> list[tuple[float, float]]:
    """Four cardinal points at ``offset_cm`` around the dock (E, N, W, S)."""
    x, y = float(dock_cm[0]), float(dock_cm[1])
    o = float(offset_cm)
    return [(x + o, y), (x, y + o), (x - o, y), (x, y - o)]


def order_points_nearest_first(
    origin_cm: tuple[float, float],
    points: Sequence[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Stable nearest-first order from ``origin_cm``."""
    ox, oy = float(origin_cm[0]), float(origin_cm[1])
    return sorted(
        [(float(p[0]), float(p[1])) for p in points],
        key=lambda p: math.hypot(p[0] - ox, p[1] - oy),
    )


def keep_points_near_floor(
    points: Sequence[tuple[float, float]],
    *,
    snap_fn: Callable[[tuple[float, float]], tuple[float, float] | None],
    max_snap_cm: float = DEFAULT_DOCK_SEARCH_SNAP_CM,
) -> list[tuple[float, float]]:
    """Keep ring points that snap onto floor within ``max_snap_cm`` (use snapped pose)."""
    kept: list[tuple[float, float]] = []
    for raw in points:
        p = (float(raw[0]), float(raw[1]))
        snapped = snap_fn(p)
        if snapped is None or len(snapped) < 2:
            continue
        sx, sy = float(snapped[0]), float(snapped[1])
        if math.hypot(sx - p[0], sy - p[1]) <= float(max_snap_cm):
            kept.append((sx, sy))
    return kept


def should_native_dock_handoff(
    *,
    robot_cm: tuple[float, float] | None,
    live_charger_cm: tuple[float, float] | None = None,
    live_chargers_cm: Sequence[tuple[float, float]] | None = None,
    within_cm: float = DEFAULT_DOCK_HANDOFF_CM,
) -> tuple[bool, float | None]:
    """True only when the *live* map shows a charger and robot is within *within_cm*.

    Firmware ``home`` needs Valetudo's own ``charger_location`` on the live map.
    A golden/fused dock overlay alone must not trigger handoff (F38).
    Returns ``(handoff, distance_cm_or_none)``.
    """
    if robot_cm is None or within_cm < 0:
        return False, None
    docks: list[tuple[float, float]] = []
    if live_charger_cm is not None and len(live_charger_cm) >= 2:
        docks.append((float(live_charger_cm[0]), float(live_charger_cm[1])))
    for xy in live_chargers_cm or ():
        if xy is None or len(xy) < 2:
            continue
        docks.append((float(xy[0]), float(xy[1])))
    if not docks:
        return False, None
    rx, ry = float(robot_cm[0]), float(robot_cm[1])
    best = min(math.hypot(rx - dx, ry - dy) for dx, dy in docks)
    return best <= float(within_cm), best


def resolve_room_refs(
    rooms: Sequence[Any],
    names: Sequence[str] | None,
) -> tuple[list[Any], list[str]]:
    """Resolve room names/labels (casefold). Returns (found, missing).

    Name match wins over label when both would match different rooms.
    Floor-wide spoken aliases are HA Assist scripts, not this helper.
    """
    if not names:
        return list(rooms), []
    by_name = {str(getattr(r, "name", "")).casefold(): r for r in rooms}
    by_label: dict[str, Any] = {}
    for r in rooms:
        label = str(getattr(r, "label", "") or "").casefold()
        if label and label not in by_label:
            by_label[label] = r
    found: list[Any] = []
    missing: list[str] = []
    seen: set[str] = set()
    for raw in names:
        key = str(raw).casefold().strip()
        if not key:
            missing.append(str(raw))
            continue
        room = by_name.get(key) or by_label.get(key)
        if room is None:
            missing.append(str(raw))
            continue
        rid = str(getattr(room, "name", key))
        if rid in seen:
            continue
        seen.add(rid)
        found.append(room)
    return found, missing


def rooms_from_mission_work(
    work: Sequence[dict[str, Any]] | None,
    *,
    label_by_id: dict[str, str] | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """Split mission work rows into (done, open, failed) display labels."""
    labels = label_by_id or {}
    done: list[str] = []
    open_: list[str] = []
    failed: list[str] = []
    for row in work or ():
        if not isinstance(row, dict):
            continue
        rid = str(row.get("room_id") or row.get("name") or "").strip()
        if not rid:
            continue
        display = labels.get(rid) or rid
        state = str(row.get("state") or "").lower()
        if state == "done":
            done.append(display)
        elif state == "blocked":
            failed.append(display)
        elif state in {"pending", "in_progress", "deferred"}:
            open_.append(display)
    return done, open_, failed


def format_voice_status_sentence(
    *,
    floor_hint: str = DEFAULT_FLOOR_HINT,
    robot_state: str = "",
    mission_name: str | None = None,
    mission_status: str | None = None,
    rooms_done: Sequence[str] | None = None,
    rooms_open: Sequence[str] | None = None,
    rooms_failed: Sequence[str] | None = None,
    last_error: str | None = None,
) -> str:
    """German spoken one-liner for Assist / TTS."""
    floor = (floor_hint or DEFAULT_FLOOR_HINT).strip() or DEFAULT_FLOOR_HINT
    state_key = (robot_state or "").strip().lower()
    err = (last_error or "").strip()
    if err:
        head = f"Staubsauger {floor}: Fehler — {err}."
        return head
    verb = _ROBOT_STATE_PHRASE.get(state_key, "ist aktiv" if state_key else "meldet Status")
    if mission_name:
        head = f"Staubsauger {floor}: {verb} Mission {mission_name}."
    else:
        head = f"Staubsauger {floor}: {verb}."
    parts: list[str] = [head]
    done = [x for x in (rooms_done or ()) if x]
    open_ = [x for x in (rooms_open or ()) if x]
    failed = [x for x in (rooms_failed or ()) if x]
    if done:
        parts.append(f"Fertig: {', '.join(done)}.")
    if open_:
        parts.append(f"Offen: {', '.join(open_)}.")
    if failed:
        parts.append(f"Fehlgeschlagen: {', '.join(failed)}.")
    # mission_status stays machine-readable in attributes; keep the spoken line short.
    _ = mission_status
    return " ".join(parts)


def build_voice_status(
    *,
    floor_hint: str = DEFAULT_FLOOR_HINT,
    robot_state: str = "",
    session_phase: str = "",
    session_label: str = "",
    mission_name: str | None = None,
    mission_status: str | None = None,
    rooms_done: Sequence[str] | None = None,
    rooms_open: Sequence[str] | None = None,
    rooms_failed: Sequence[str] | None = None,
    battery_percent: int | float | None = None,
    last_error: str | None = None,
) -> dict[str, Any]:
    """Payload for coordinator snapshot + sensor attributes (F38)."""
    done = [str(x) for x in (rooms_done or ()) if x]
    open_ = [str(x) for x in (rooms_open or ()) if x]
    failed = [str(x) for x in (rooms_failed or ()) if x]
    batt: int | None
    if battery_percent is None:
        batt = None
    else:
        try:
            batt = int(round(float(battery_percent)))
        except (TypeError, ValueError):
            batt = None
    err = (last_error or "").strip() or None
    sentence = format_voice_status_sentence(
        floor_hint=floor_hint,
        robot_state=robot_state,
        mission_name=mission_name,
        mission_status=mission_status,
        rooms_done=done,
        rooms_open=open_,
        rooms_failed=failed,
        last_error=err,
    )
    return {
        "voice_status": sentence,
        "robot_state": (robot_state or "").strip().lower() or None,
        "session_phase": session_phase or None,
        "session_label": session_label or None,
        "mission_name": mission_name or None,
        "mission_status": mission_status or None,
        "rooms_done": done,
        "rooms_open": open_,
        "rooms_failed": failed,
        "rooms_done_csv": ", ".join(done),
        "rooms_open_csv": ", ".join(open_),
        "rooms_failed_csv": ", ".join(failed),
        "battery_percent": batt,
        "floor_hint": floor_hint or DEFAULT_FLOOR_HINT,
        "last_error": err,
    }
