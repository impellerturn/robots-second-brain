"""Asset-session finite state machine (F36).

One controller per robot asset. Phases are the single source of truth for what
that vacuum is doing. Live-matching may update facts/transform hints during
nav/clean but must not flip the phase (F36-S03).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

ASSET_PHASES = (
    "idle",
    "matched",
    "match_weak",
    "ensuring_match",
    "mapping",
    "navigating",
    "cleaning",
    "suppressing_dock",
    "unavailable",
    "paused",
    "failed",
    "cancelling",
)

_BUSY_PHASES = frozenset(
    {
        "ensuring_match",
        "mapping",
        "navigating",
        "cleaning",
        "suppressing_dock",
        "cancelling",
    }
)

_HEADLINES = {
    "idle": "Bereit",
    "matched": "Abgeglichen",
    "match_weak": "Match schwach",
    "ensuring_match": "Abgleich wird sichergestellt…",
    "mapping": "Mapping in progress…",
    "navigating": "Unterwegs zum Ziel…",
    "cleaning": "Zone cleaning in progress…",
    "suppressing_dock": "Suppressing dock return…",
    "unavailable": "Asset nicht einsatzbereit",
    "paused": "Pausiert",
    "failed": "Fehler",
    "cancelling": "Wird abgebrochen…",
}


class SessionTransitionError(ValueError):
    """Illegal phase transition or bad event payload."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass
class CapabilityFacts:
    battery_level: float | None = None
    is_charging: bool = False
    must_charge: bool = False
    match_confidence: float | None = None
    last_block_reason: str | None = None
    transform_hint: dict[str, Any] | None = None

    @property
    def can_accept_work(self) -> bool:
        if self.must_charge or self.is_charging and (self.battery_level or 0) < 20:
            return False
        if self.battery_level is not None and self.battery_level < 5:
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["can_accept_work"] = self.can_accept_work
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CapabilityFacts:
        if not data:
            return cls()
        batt = data.get("battery_level")
        if batt is not None:
            batt = float(batt)
            if batt < 0 or batt > 100:
                raise SessionTransitionError("battery_level must be 0..100")
        return cls(
            battery_level=batt,
            is_charging=bool(data.get("is_charging", False)),
            must_charge=bool(data.get("must_charge", False)),
            match_confidence=(
                None
                if data.get("match_confidence") is None
                else float(data["match_confidence"])
            ),
            last_block_reason=data.get("last_block_reason"),
            transform_hint=data.get("transform_hint"),
        )


@dataclass
class AssetSessionController:
    """Hard phase transitions for one vacuum asset (F36)."""

    asset_id: str
    phase: str = "idle"
    intent: str | None = None  # nav_only | clean | mission_slice | None
    context: dict[str, Any] = field(default_factory=dict)
    facts: CapabilityFacts = field(default_factory=CapabilityFacts)
    _paused_from: str | None = field(default=None, repr=False)
    last_error: str | None = None
    min_confidence_matched: float = 0.60

    def __post_init__(self) -> None:
        if not str(self.asset_id or "").strip():
            raise ValueError("asset_id is required")
        if self.phase not in ASSET_PHASES:
            self.phase = "idle"

    # --- public API ---------------------------------------------------------

    def update_facts(self, **kwargs: Any) -> None:
        """Update capability facts without changing phase (F36-S20)."""
        data = self.facts.to_dict()
        data.update(kwargs)
        data.pop("can_accept_work", None)
        self.facts = CapabilityFacts.from_dict(data)

    def apply(self, event: str, **payload: Any) -> str:
        """Apply an event; return new phase or raise SessionTransitionError."""
        event_l = str(event or "").strip()
        if not event_l:
            raise SessionTransitionError("empty event")

        handlers = {
            "match_ok": self._on_match_ok,
            "match_weak": self._on_match_weak,
            "start_ensure_match": self._on_start_ensure,
            "start_mapping": self._on_start_mapping,
            "start_navigate": self._on_start_navigate,
            "arrived": self._on_arrived,
            "start_clean": self._on_start_clean,
            "batch_done": self._on_batch_done,
            "dock_seen": self._on_dock_seen,
            "dock_cleared": self._on_dock_cleared,
            "pause": self._on_pause,
            "resume": self._on_resume,
            "battery_low": self._on_battery_low,
            "must_charge": self._on_must_charge,
            "asset_available_again": self._on_available_again,
            "room_blocked": self._on_room_blocked,
            "fail": self._on_fail,
            "clear_error": self._on_clear_error,
            "cancel": self._on_cancel,
            "cancelled_done": self._on_cancelled_done,
            "match_update": self._on_match_update,
        }
        handler = handlers.get(event_l)
        if handler is None:
            raise SessionTransitionError(f"unknown event: {event_l}")
        return handler(payload)

    def reconcile(
        self,
        *,
        robot_status: str,
        task_alive: bool,
        snapshot: dict[str, Any] | None = None,
    ) -> str:
        """Heal sticky busy phases after restart (F36-G09 / S11)."""
        if snapshot:
            restored = AssetSessionController.from_snapshot(snapshot)
            self.phase = restored.phase
            self.intent = restored.intent
            self.context = dict(restored.context)
            self.facts = restored.facts
            self.last_error = restored.last_error
            self._paused_from = restored._paused_from

        status = (robot_status or "").lower()
        if self.phase in _BUSY_PHASES and not task_alive:
            if status in {"idle", "docked", "error", ""}:
                # Sticky busy without a live task → calm down. Prefer matched
                # after ops so the UI does not look "never matched" (F36-G09).
                self.phase = (
                    "matched"
                    if (self.facts.match_confidence or 0) >= self.min_confidence_matched
                    or self.intent in {"clean", "mission_slice", "nav_only"}
                    else "idle"
                )
                self.intent = None
                self.context.pop("more_work", None)
                return self.phase
        if self.phase == "unavailable" and status in {"idle", "docked"}:
            # Stay unavailable until explicit available_again / facts say otherwise.
            pass
        return self.phase

    def session_view(self) -> dict[str, Any]:
        busy = self.phase in _BUSY_PHASES
        return {
            "asset_id": self.asset_id,
            "phase": self.phase,
            "intent": self.intent,
            "headline": _HEADLINES.get(self.phase, self.phase),
            "detail": self._detail(),
            "busy": busy,
            "allowed_actions": self._allowed_actions(),
            "facts": self.facts.to_dict(),
            "can_accept_work": self.facts.can_accept_work and self.phase
            not in {"unavailable", "failed", "cancelling"},
            "context": dict(self.context),
            "last_error": self.last_error,
        }

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "phase": self.phase,
            "intent": self.intent,
            "context": dict(self.context),
            "facts": self.facts.to_dict(),
            "last_error": self.last_error,
            "paused_from": self._paused_from,
            "min_confidence_matched": self.min_confidence_matched,
        }

    @classmethod
    def from_snapshot(cls, data: dict[str, Any] | None) -> AssetSessionController:
        if not data:
            raise ValueError("empty snapshot")
        asset_id = str(data.get("asset_id") or "").strip()
        if not asset_id:
            raise ValueError("asset_id is required")
        phase = str(data.get("phase") or "idle")
        if phase not in ASSET_PHASES:
            phase = "idle"
        facts_raw = dict(data.get("facts") or {})
        facts_raw.pop("can_accept_work", None)
        try:
            facts = CapabilityFacts.from_dict(facts_raw)
        except SessionTransitionError:
            facts = CapabilityFacts()
        ctrl = cls(
            asset_id=asset_id,
            phase=phase,
            intent=data.get("intent"),
            context=dict(data.get("context") or {}),
            facts=facts,
            last_error=data.get("last_error"),
            min_confidence_matched=float(
                data.get("min_confidence_matched") or 0.60
            ),
        )
        ctrl._paused_from = data.get("paused_from")
        return ctrl

    # --- handlers -----------------------------------------------------------

    def _set(self, phase: str) -> str:
        if phase not in ASSET_PHASES:
            raise SessionTransitionError(f"invalid phase {phase}")
        self.phase = phase
        return phase

    def _on_match_ok(self, payload: dict[str, Any]) -> str:
        conf = payload.get("confidence")
        if conf is not None:
            self.facts.match_confidence = float(conf)
        if self.phase in {
            "navigating",
            "cleaning",
            "suppressing_dock",
            "mapping",
            "failed",
        }:
            # Facts only (F36-S03). Keep ``failed`` until clear_error (F38 dock search).
            return self.phase
        if self.phase in {"idle", "match_weak", "ensuring_match", "matched"}:
            return self._set("matched")
        raise SessionTransitionError(f"match_ok not allowed from {self.phase}")

    def _on_match_weak(self, payload: dict[str, Any]) -> str:
        conf = payload.get("confidence")
        if conf is not None:
            self.facts.match_confidence = float(conf)
        if self.phase in {
            "navigating",
            "cleaning",
            "suppressing_dock",
            "mapping",
            "failed",
        }:
            return self.phase
        if self.phase in {"idle", "matched", "ensuring_match", "match_weak"}:
            return self._set("match_weak")
        raise SessionTransitionError(f"match_weak not allowed from {self.phase}")

    def _on_match_update(self, payload: dict[str, Any]) -> str:
        """Background rematch: facts only, never phase (F36-S03 / S20)."""
        if "confidence" in payload:
            self.facts.match_confidence = float(payload["confidence"])
        if "transform_hint" in payload:
            self.facts.transform_hint = payload.get("transform_hint")
        return self.phase

    def _on_start_ensure(self, _payload: dict[str, Any]) -> str:
        if self.phase not in {"idle", "matched", "match_weak", "failed"}:
            raise SessionTransitionError(
                f"start_ensure_match not allowed from {self.phase}"
            )
        return self._set("ensuring_match")

    def _on_start_mapping(self, _payload: dict[str, Any]) -> str:
        if self.phase not in {"idle", "matched", "match_weak", "failed"}:
            raise SessionTransitionError(
                f"start_mapping not allowed from {self.phase}"
            )
        self.intent = "mapping"
        return self._set("mapping")

    def _on_start_navigate(self, payload: dict[str, Any]) -> str:
        if self.phase == "navigating":
            raise SessionTransitionError("already navigating")
        # From ``failed`` a new user GoTo/Dock must be allowed: clear the old
        # probe/sticky error so the card shows navigating/probe instead of the
        # previous fail text (F46 door re-try after user opens or retries).
        if self.phase not in {
            "matched",
            "match_weak",
            "idle",
            "ensuring_match",
            "failed",
        }:
            raise SessionTransitionError(
                f"start_navigate not allowed from {self.phase}"
            )
        intent = str(payload.get("intent") or "nav_only")
        self.intent = intent
        self.last_error = None
        self.facts.last_block_reason = None
        self._paused_from = None
        if payload.get("room_id"):
            self.context["room_id"] = payload["room_id"]
        if payload.get("goal") is not None:
            self.context["goal"] = payload["goal"]
        return self._set("navigating")

    def _on_arrived(self, payload: dict[str, Any]) -> str:
        if self.phase != "navigating":
            raise SessionTransitionError("arrived only from navigating")
        if self.intent in {"clean", "mission_slice"}:
            return self._set("cleaning")
        self.intent = None
        return self._set("matched")

    def _on_start_clean(self, payload: dict[str, Any]) -> str:
        if self.phase not in {"matched", "match_weak", "navigating", "suppressing_dock"}:
            raise SessionTransitionError(f"start_clean not allowed from {self.phase}")
        self.intent = str(payload.get("intent") or self.intent or "clean")
        if "more_work" in payload:
            self.context["more_work"] = bool(payload["more_work"])
        return self._set("cleaning")

    def _on_batch_done(self, payload: dict[str, Any]) -> str:
        if self.phase != "cleaning":
            raise SessionTransitionError("batch_done only from cleaning")
        more = bool(payload.get("more_work", self.context.get("more_work", False)))
        self.context["more_work"] = more
        if more:
            return self._set("suppressing_dock")
        self.intent = None
        return self._set("matched")

    def _on_dock_seen(self, _payload: dict[str, Any]) -> str:
        if self.phase != "suppressing_dock":
            raise SessionTransitionError("dock_seen only from suppressing_dock")
        self.context["dock_seen"] = True
        return self.phase

    def _on_dock_cleared(self, _payload: dict[str, Any]) -> str:
        if self.phase != "suppressing_dock":
            raise SessionTransitionError("dock_cleared only from suppressing_dock")
        more = bool(self.context.get("more_work"))
        self.context.pop("dock_seen", None)
        if more and self.intent in {"clean", "mission_slice"}:
            # Ready for next nav/clean intent from mission layer.
            return self._set("matched")
        self.intent = None
        self.context.pop("more_work", None)
        return self._set("matched")

    def _on_pause(self, _payload: dict[str, Any]) -> str:
        if self.phase == "paused":
            return self.phase
        if self.phase in {"idle", "cancelling"}:
            raise SessionTransitionError(f"pause not allowed from {self.phase}")
        self._paused_from = self.phase
        return self._set("paused")

    def _on_resume(self, _payload: dict[str, Any]) -> str:
        if self.phase != "paused" or not self._paused_from:
            raise SessionTransitionError("resume without pause")
        prev = self._paused_from
        self._paused_from = None
        return self._set(prev)

    def _on_battery_low(self, payload: dict[str, Any]) -> str:
        level = payload.get("battery_level")
        if level is not None:
            self.update_facts(battery_level=float(level), must_charge=True)
        else:
            self.update_facts(must_charge=True)
        return self._set("unavailable")

    def _on_must_charge(self, payload: dict[str, Any]) -> str:
        self.update_facts(must_charge=True, is_charging=bool(payload.get("is_charging", True)))
        return self._set("unavailable")

    def _on_available_again(self, payload: dict[str, Any]) -> str:
        if self.phase != "unavailable":
            raise SessionTransitionError("asset_available_again only from unavailable")
        self.update_facts(
            must_charge=False,
            is_charging=False,
            battery_level=payload.get("battery_level", self.facts.battery_level),
        )
        return self._set("matched" if self.facts.match_confidence else "idle")

    def _on_room_blocked(self, payload: dict[str, Any]) -> str:
        if self.phase not in {"navigating", "cleaning", "ensuring_match"}:
            raise SessionTransitionError(
                f"room_blocked not allowed from {self.phase}"
            )
        reason = str(payload.get("reason") or "blocked")
        self.facts.last_block_reason = reason
        self.last_error = reason
        return self._set("failed")

    def _on_fail(self, payload: dict[str, Any]) -> str:
        self.last_error = str(payload.get("reason") or "failed")
        return self._set("failed")

    def _on_clear_error(self, _payload: dict[str, Any]) -> str:
        if self.phase != "failed":
            raise SessionTransitionError("clear_error only from failed")
        self.last_error = None
        self.facts.last_block_reason = None
        self.intent = None
        return self._set(
            "matched"
            if (self.facts.match_confidence or 0) >= self.min_confidence_matched
            else "idle"
        )

    def _on_cancel(self, _payload: dict[str, Any]) -> str:
        if self.phase in {"idle", "matched", "match_weak"}:
            self.intent = None
            return self.phase
        return self._set("cancelling")

    def _on_cancelled_done(self, _payload: dict[str, Any]) -> str:
        self.intent = None
        self.context.clear()
        self._paused_from = None
        if (self.facts.match_confidence or 0) >= self.min_confidence_matched:
            return self._set("matched")
        return self._set("idle")

    def _allowed_actions(self) -> dict[str, bool]:
        p = self.phase
        return {
            "start_navigate": p in {
                "matched",
                "match_weak",
                "idle",
                "ensuring_match",
                "failed",
            },
            "start_clean": p in {"matched", "match_weak", "suppressing_dock"},
            "start_mapping": p in {"idle", "matched", "match_weak", "failed"},
            "pause": p in _BUSY_PHASES or p in {"matched", "unavailable"},
            "resume": p == "paused",
            "cancel": p not in {"idle"},
            "clear_error": p == "failed",
        }

    def _detail(self) -> str | None:
        if self.last_error:
            return self.last_error
        room = self.context.get("room_id")
        if room:
            return f"Raum {room}"
        if self.phase == "unavailable":
            return "Akku/Laden oder Asset gesperrt"
        return None
