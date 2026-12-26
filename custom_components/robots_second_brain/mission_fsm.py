"""Mission-run finite state machine (F37).

Owns the work-set (pending / in_progress / done / blocked / deferred), reacts to
asset events (blocked, unavailable), replans or waits for capacity, and
finalizes the run status atomically.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

_TERMINAL_RUN = frozenset({"completed", "partial", "failed", "cancelled"})


def terminal_run_status(
    *,
    fsm_phase: str | None,
    cleaned: bool,
    failed: bool,
    blocked: bool,
) -> str:
    """Final run status. A failed room keeps the run off ``completed``."""
    if fsm_phase == "cancelled":
        return "cancelled"
    if failed:
        return "partial" if cleaned else "failed"
    if fsm_phase in _TERMINAL_RUN:
        return fsm_phase
    if blocked and cleaned:
        return "partial"
    if blocked:
        return "failed"
    return "completed"


MISSION_PHASES = (
    "idle",
    "planning",
    "dispatching",
    "running",
    "replanning",
    "waiting_capacity",
    "finalizing",
    "completed",
    "partial",
    "failed",
    "cancelled",
)

WORK_STATES = ("pending", "in_progress", "done", "blocked", "deferred")

_TERMINAL = frozenset({"completed", "partial", "failed", "cancelled", "idle"})

_HEADLINES = {
    "idle": "Keine Mission",
    "planning": "Mission wird geplant…",
    "dispatching": "Arbeit wird verteilt…",
    "running": "Mission running…",
    "replanning": "Mission wird umgeplant…",
    "waiting_capacity": "Warte auf freies/geladenes Asset…",
    "finalizing": "Mission wird abgeschlossen…",
    "completed": "Mission abgeschlossen",
    "partial": "Mission teilweise erledigt",
    "failed": "Mission fehlgeschlagen",
    "cancelled": "Mission abgebrochen",
}


class MissionTransitionError(ValueError):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass
class WorkItem:
    room_id: str
    state: str = "pending"
    asset_id: str | None = None
    blocked_reason: str | None = None
    blocked_assets: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WorkItem:
        return cls(
            room_id=str(data["room_id"]),
            state=str(data.get("state") or "pending"),
            asset_id=data.get("asset_id"),
            blocked_reason=data.get("blocked_reason"),
            blocked_assets=[str(a) for a in (data.get("blocked_assets") or [])],
        )


@dataclass
class MissionRunController:
    """Fleet/run orchestrator FSM (F37)."""

    run_id: str
    mission_name: str = ""
    phase: str = "idle"
    work: list[WorkItem] = field(default_factory=list)
    asset_ids: list[str] = field(default_factory=list)
    unavailable_assets: set[str] = field(default_factory=set)
    last_error: str | None = None
    _dispatch_cursor: int = 0

    def __post_init__(self) -> None:
        if not str(self.run_id or "").strip():
            raise ValueError("run_id is required")
        if self.phase not in MISSION_PHASES:
            self.phase = "idle"
        self.unavailable_assets = set(self.unavailable_assets)

    # --- lifecycle ----------------------------------------------------------

    def start(self, room_ids: Iterable[str], asset_ids: Iterable[str]) -> str:
        if self.phase not in {"idle", "completed", "partial", "failed", "cancelled"}:
            raise MissionTransitionError("mission already active")
        rooms = [str(r).strip() for r in room_ids if str(r).strip()]
        assets = [str(a).strip() for a in asset_ids if str(a).strip()]
        if not rooms:
            raise MissionTransitionError("no rooms to plan")
        if not assets:
            raise MissionTransitionError("no assets available")
        self.phase = "planning"
        self.asset_ids = list(assets)
        self.unavailable_assets.clear()
        self.work = [WorkItem(room_id=r) for r in rooms]
        self.last_error = None
        self._dispatch_cursor = 0
        self._assign_initial()
        self.phase = "dispatching"
        return self._enter_running_or_wait()

    def apply_asset_event(self, asset_id: str, event: str, **payload: Any) -> str:
        if self.phase in _TERMINAL:
            raise MissionTransitionError(f"terminal phase {self.phase}")
        aid = str(asset_id or "").strip()
        if not aid:
            raise MissionTransitionError("asset_id required")
        if aid not in self.asset_ids:
            raise MissionTransitionError(f"unknown asset {aid}")
        event_l = str(event or "").strip()
        if event_l == "slice_finished":
            return self._on_slice_finished(aid, payload)
        if event_l == "room_blocked":
            return self._on_room_blocked(aid, payload)
        if event_l == "asset_unavailable":
            return self._on_unavailable(aid, payload)
        if event_l == "asset_available_again":
            return self._on_available_again(aid, payload)
        if event_l == "slice_failed":
            return self._on_slice_failed(aid, payload)
        raise MissionTransitionError(f"unknown mission event: {event_l}")

    def cancel(self) -> str:
        if self.phase in _TERMINAL and self.phase != "idle":
            return self.phase
        self.phase = "cancelled"
        for item in self.work:
            if item.state == "in_progress":
                item.state = "deferred"
                item.asset_id = None
        return self.phase

    def tick_dispatch(self) -> list[dict[str, Any]]:
        """Return intents the mission wants assets to run now."""
        if self.phase not in {"dispatching", "running", "replanning"}:
            return []
        intents: list[dict[str, Any]] = []
        capable = self._capable_assets()
        if not capable:
            self.phase = "waiting_capacity"
            return []
        for item in self.work:
            if item.state != "pending":
                continue
            # Prefer asset not in blocked_assets
            chosen = None
            for aid in capable:
                if aid not in item.blocked_assets:
                    chosen = aid
                    break
            if chosen is None:
                continue
            item.state = "in_progress"
            item.asset_id = chosen
            intents.append(
                {
                    "type": "ensure_and_clean_room",
                    "asset_id": chosen,
                    "room_id": item.room_id,
                }
            )
        if intents:
            self.phase = "running"
        elif self._all_terminal_work():
            return []  # caller should finalize
        elif any(i.state in {"pending", "deferred"} for i in self.work):
            if not capable:
                self.phase = "waiting_capacity"
            else:
                # pending but every capable asset is blocked for those rooms
                self._mark_unreachable_pending()
                if self._all_terminal_work():
                    pass
                else:
                    self.phase = "waiting_capacity"
        return intents

    def finalize_if_done(self) -> str | None:
        """If no open work remains, set terminal status and return it."""
        if self.phase in _TERMINAL:
            return self.phase
        # Promote deferred→pending when capacity exists
        if self._capable_assets():
            for item in self.work:
                if item.state == "deferred":
                    item.state = "pending"
                    item.asset_id = None
        if any(i.state in {"pending", "in_progress", "deferred"} for i in self.work):
            if not self._capable_assets() and any(
                i.state in {"pending", "deferred"} for i in self.work
            ):
                self.phase = "waiting_capacity"
            return None
        self.phase = "finalizing"
        done = sum(1 for i in self.work if i.state == "done")
        blocked = sum(1 for i in self.work if i.state == "blocked")
        if done and blocked:
            self.phase = "partial"
        elif done and not blocked:
            self.phase = "completed"
        elif blocked and not done:
            self.phase = "failed"
        else:
            self.phase = "failed"
            self.last_error = "no work completed"
        for item in self.work:
            if item.state == "in_progress":
                item.state = "deferred"
                item.asset_id = None
        return self.phase

    # --- views / snapshot ---------------------------------------------------

    def mission_view(self) -> dict[str, Any]:
        counts = {s: 0 for s in WORK_STATES}
        for item in self.work:
            counts[item.state] = counts.get(item.state, 0) + 1
        busy = self.phase not in _TERMINAL and self.phase != "idle"
        return {
            "run_id": self.run_id,
            "mission_name": self.mission_name,
            "phase": self.phase,
            "headline": _HEADLINES.get(self.phase, self.phase),
            "detail": self._detail(counts),
            "busy": busy,
            "counts": counts,
            "unavailable_assets": sorted(self.unavailable_assets),
            "work": [w.to_dict() for w in self.work],
            "last_error": self.last_error,
            "allowed_actions": {
                "cancel": busy,
                "start": self.phase in _TERMINAL or self.phase == "idle",
            },
        }

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "mission_name": self.mission_name,
            "phase": self.phase,
            "work": [w.to_dict() for w in self.work],
            "asset_ids": list(self.asset_ids),
            "unavailable_assets": sorted(self.unavailable_assets),
            "last_error": self.last_error,
            "dispatch_cursor": self._dispatch_cursor,
        }

    @classmethod
    def from_snapshot(cls, data: dict[str, Any] | None) -> MissionRunController:
        if not data:
            raise ValueError("empty snapshot")
        run_id = str(data.get("run_id") or "").strip()
        if not run_id:
            raise ValueError("run_id required")
        phase = str(data.get("phase") or "idle")
        if phase not in MISSION_PHASES:
            phase = "idle"
        work_raw = data.get("work") or []
        work: list[WorkItem] = []
        for row in work_raw:
            try:
                work.append(WorkItem.from_dict(row))
            except Exception:
                continue
        ctrl = cls(
            run_id=run_id,
            mission_name=str(data.get("mission_name") or ""),
            phase=phase,
            work=work,
            asset_ids=[str(a) for a in (data.get("asset_ids") or [])],
            unavailable_assets=set(str(a) for a in (data.get("unavailable_assets") or [])),
            last_error=data.get("last_error"),
        )
        ctrl._dispatch_cursor = int(data.get("dispatch_cursor") or 0)
        return ctrl

    # --- internals ----------------------------------------------------------

    def _assign_initial(self) -> None:
        """Round-robin preferred asset onto pending items (soft hint)."""
        if not self.asset_ids:
            return
        for idx, item in enumerate(self.work):
            item.asset_id = None  # assigned only when in_progress
            # keep preferred order via cursor only
            _ = idx

    def _capable_assets(self) -> list[str]:
        return [a for a in self.asset_ids if a not in self.unavailable_assets]

    def _enter_running_or_wait(self) -> str:
        intents = self.tick_dispatch()
        if intents:
            self.phase = "running"
            return self.phase
        terminal = self.finalize_if_done()
        if terminal:
            return terminal
        if not self._capable_assets():
            self.phase = "waiting_capacity"
        else:
            self.phase = "running"
        return self.phase

    def _find_in_progress(self, asset_id: str, room_id: str | None) -> WorkItem | None:
        for item in self.work:
            if item.state != "in_progress" or item.asset_id != asset_id:
                continue
            if room_id is None or item.room_id == room_id:
                return item
        return None

    def _on_slice_finished(self, asset_id: str, payload: dict[str, Any]) -> str:
        room_id = str(payload.get("room_id") or "").strip()
        if not room_id:
            raise MissionTransitionError("room_id required")
        item = self._find_in_progress(asset_id, room_id)
        if item is None:
            raise MissionTransitionError("slice_finished for non in_progress room")
        item.state = "done"
        item.asset_id = asset_id
        self.phase = "dispatching"
        self.tick_dispatch()
        done = self.finalize_if_done()
        return done or self.phase

    def _on_room_blocked(self, asset_id: str, payload: dict[str, Any]) -> str:
        room_id = str(payload.get("room_id") or "").strip()
        if not room_id:
            raise MissionTransitionError("room_id required")
        item = self._find_in_progress(asset_id, room_id)
        if item is None:
            # also allow pending match
            item = next((w for w in self.work if w.room_id == room_id), None)
        if item is None:
            raise MissionTransitionError("unknown room for room_blocked")
        reason = str(payload.get("reason") or "blocked")
        if asset_id not in item.blocked_assets:
            item.blocked_assets.append(asset_id)
        item.blocked_reason = reason
        item.asset_id = None
        # Other capable asset?
        alt = [
            a
            for a in self._capable_assets()
            if a != asset_id and a not in item.blocked_assets
        ]
        self.phase = "replanning"
        if alt:
            item.state = "pending"
        else:
            # No other asset can take it → blocked permanently
            item.state = "blocked"
        self.tick_dispatch()
        done = self.finalize_if_done()
        return done or self.phase

    def _on_unavailable(self, asset_id: str, _payload: dict[str, Any]) -> str:
        self.unavailable_assets.add(asset_id)
        for item in self.work:
            if item.state == "in_progress" and item.asset_id == asset_id:
                item.state = "deferred"
                item.asset_id = None
        self.phase = "replanning"
        self.tick_dispatch()
        if any(i.state in {"pending", "deferred"} for i in self.work):
            if not self._capable_assets():
                self.phase = "waiting_capacity"
        done = self.finalize_if_done()
        return done or self.phase

    def _on_available_again(self, asset_id: str, _payload: dict[str, Any]) -> str:
        self.unavailable_assets.discard(asset_id)
        for item in self.work:
            if item.state == "deferred":
                item.state = "pending"
        if self.phase in {"waiting_capacity", "replanning", "running", "dispatching"}:
            self.phase = "replanning"
            self.tick_dispatch()
        done = self.finalize_if_done()
        return done or self.phase

    def _on_slice_failed(self, asset_id: str, payload: dict[str, Any]) -> str:
        return self._on_room_blocked(asset_id, payload)

    def _mark_unreachable_pending(self) -> None:
        capable = self._capable_assets()
        for item in self.work:
            if item.state != "pending":
                continue
            if capable and all(a in item.blocked_assets for a in capable):
                item.state = "blocked"
                item.blocked_reason = item.blocked_reason or "unreachable_all_assets"

    def _all_terminal_work(self) -> bool:
        return all(i.state in {"done", "blocked"} for i in self.work)

    def _detail(self, counts: dict[str, int]) -> str:
        if self.last_error:
            return self.last_error
        if self.phase == "waiting_capacity":
            return "No capable free asset — work deferred"
        parts = [
            f"{counts.get('done', 0)} fertig",
            f"{counts.get('pending', 0) + counts.get('deferred', 0)} offen",
            f"{counts.get('blocked', 0)} blockiert",
        ]
        return ", ".join(parts)
