"""Mission planning, static partition, scheduling, and run history."""

from __future__ import annotations

import asyncio
import logging
import math
import uuid
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import datetime, time
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    DEFAULT_ROBOT_RADIUS_CM,
    DEFAULT_ROOM_CENTER_ARRIVAL_CM,
    DOMAIN,
    MISSION_HISTORY_LIMIT,
    MISSION_STORAGE_KEY,
    MISSION_STORAGE_VERSION,
    WEEKDAYS,
)
from .fleet import asset_coordinators, asset_summaries
from .map_io import (
    extract_path_live_cm,
    merge_path_cm,
    parse_map,
    path_since_baseline,
)
from .mission_fsm import MissionRunController, MissionTransitionError
from .navigation import NoPathError
from .shapes import rect_golden_to_live, transform_polygon
from .valetudo_api import ValetudoApiError

_LOGGER = logging.getLogger(__name__)

MissionStatus = str  # idle | scheduled | running | failed | done
RunStatus = str  # completed | failed | cancelled | partial | running


@dataclass
class Mission:
    id: str
    name: str
    room_ids: list[str]
    primary_entry_id: str
    suction_level: str | None = None
    schedule: dict[str, str | None] | None = None
    skip_holidays: bool = False
    holiday_calendar_entity: str | None = None
    status: MissionStatus = "idle"
    assignment: list[dict[str, Any]] | None = None
    last_run_id: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    # Internal only. Each entry is one room with its sampled zones.
    # The card and the public mission list never receive this field.
    room_details: list[dict[str, Any]] | None = None

    def to_storage(self) -> dict[str, Any]:
        return asdict(self)

    def to_public(self) -> dict[str, Any]:
        """Mission as the user sees it: rooms, never the zones under them."""
        data = asdict(self)
        data.pop("room_details", None)
        return data

    @classmethod
    def from_storage(cls, data: dict[str, Any]) -> "Mission":
        schedule = data.get("schedule")
        if schedule is not None and not isinstance(schedule, dict):
            raise ValueError("schedule must be an object or null")
        room_ids = [str(r) for r in (data.get("room_ids") or [])]
        if not room_ids:
            raise ValueError("room_ids must be a non-empty list")
        mid = str(data.get("id") or "").strip()
        name = str(data.get("name") or "").strip()
        if not mid or not name:
            raise ValueError("mission id and name are required")
        return cls(
            id=mid,
            name=name,
            room_ids=room_ids,
            primary_entry_id=str(data.get("primary_entry_id") or ""),
            suction_level=data.get("suction_level"),
            schedule=schedule,
            skip_holidays=bool(data.get("skip_holidays", False)),
            holiday_calendar_entity=data.get("holiday_calendar_entity"),
            status=str(data.get("status") or "idle"),
            assignment=data.get("assignment"),
            last_run_id=data.get("last_run_id"),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
            room_details=data.get("room_details"),
        )


@dataclass
class MissionRun:
    run_id: str
    mission_name: str
    started_at: str
    scheduled_room_ids: list[str]
    assignment: list[dict[str, Any]]
    status: RunStatus = "running"
    ended_at: str | None = None
    schedule_mission_id: str | None = None
    cleaned_room_ids: list[str] = field(default_factory=list)
    blocked_room_ids: list[str] = field(default_factory=list)
    failed_room_ids: list[str] = field(default_factory=list)
    swept_paths: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    def to_storage(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_storage(cls, data: dict[str, Any]) -> "MissionRun":
        return cls(
            run_id=str(data["run_id"]),
            mission_name=str(data.get("mission_name") or ""),
            started_at=str(data.get("started_at") or ""),
            ended_at=data.get("ended_at"),
            status=str(data.get("status") or "completed"),
            schedule_mission_id=data.get("schedule_mission_id"),
            scheduled_room_ids=[str(r) for r in (data.get("scheduled_room_ids") or [])],
            cleaned_room_ids=[str(r) for r in (data.get("cleaned_room_ids") or [])],
            blocked_room_ids=[str(r) for r in (data.get("blocked_room_ids") or [])],
            failed_room_ids=[str(r) for r in (data.get("failed_room_ids") or [])],
            assignment=list(data.get("assignment") or []),
            swept_paths=list(data.get("swept_paths") or []),
            error=data.get("error"),
        )


def partition_rooms(
    room_ids: list[str],
    asset_entry_ids: list[str],
    *,
    room_areas: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Static partition: assign rooms across assets (area-greedy, then round-robin).

    With one asset every room goes to that asset. Empty asset list raises.
    """
    if not room_ids:
        raise ValueError("no rooms to partition")
    if not asset_entry_ids:
        raise ValueError("no assets available")
    assets = list(asset_entry_ids)
    loads = {aid: 0.0 for aid in assets}
    assignment_map: dict[str, list[str]] = {aid: [] for aid in assets}
    areas = room_areas or {}

    ordered = sorted(
        room_ids,
        key=lambda rid: (-float(areas.get(rid, 1.0)), rid),
    )
    for rid in ordered:
        # Prefer the currently least-loaded asset (by cumulative area).
        target = min(assets, key=lambda aid: (loads[aid], aid))
        assignment_map[target].append(rid)
        loads[target] += float(areas.get(rid, 1.0))

    return [
        {"asset_entry_id": aid, "room_ids": assignment_map[aid]}
        for aid in assets
        if assignment_map[aid]
    ]


def _parse_hhmm(value: str) -> time:
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"invalid time {value!r}")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"invalid time {value!r}")
    return time(hour=hour, minute=minute)


def normalize_schedule(
    schedule: dict[str, Any] | None,
) -> dict[str, str | None] | None:
    if schedule is None:
        return None
    if not isinstance(schedule, dict):
        raise ValueError("schedule must be an object or null")
    out: dict[str, str | None] = {day: None for day in WEEKDAYS}
    for key, raw in schedule.items():
        day = str(key).lower()[:3]
        if day not in out:
            # Accept full names mon/monday
            for wd in WEEKDAYS:
                if day.startswith(wd) or str(key).lower().startswith(wd):
                    day = wd
                    break
            else:
                raise ValueError(f"unknown weekday {key!r}")
        if raw is None or raw == "":
            out[day] = None
        else:
            text = str(raw).strip()
            _parse_hhmm(text)  # validate
            out[day] = text
    if not any(out.values()):
        raise ValueError("schedule has no active weekdays")
    return out


def mission_is_due(
    mission: Mission,
    now: datetime,
    *,
    is_holiday: bool,
    last_fire_key: str | None,
) -> bool:
    """Return True if a scheduled mission should start at ``now`` (minute resolution)."""
    if mission.schedule is None:
        return False
    if mission.status == "running":
        return False
    if mission.skip_holidays and is_holiday:
        return False
    weekday = WEEKDAYS[now.weekday()]
    hhmm = (mission.schedule or {}).get(weekday)
    if not hhmm:
        return False
    try:
        target = _parse_hhmm(hhmm)
    except ValueError:
        return False
    if now.hour != target.hour or now.minute != target.minute:
        return False
    fire_key = f"{mission.id}:{now.date().isoformat()}:{weekday}:{hhmm}"
    return fire_key != last_fire_key


def resolve_room_ids(coord: Any, room_ids: list[str]) -> list[str]:
    """Map dashboard labels or technical names to stable ``room.name`` ids.

    Lovelace scripts often pass the friendly label (``Room B``); the
    card/WS path uses the internal name (``room_b``). Accept both.
    """
    by_name = {str(room.name): room for room in coord.rooms}
    by_label: dict[str, Any] = {}
    by_label_ci: dict[str, Any] = {}
    for room in coord.rooms:
        label = str(getattr(room, "label", None) or "").strip()
        if not label:
            continue
        by_label.setdefault(label, room)
        by_label_ci.setdefault(label.casefold(), room)

    resolved: list[str] = []
    missing: list[str] = []
    for raw in room_ids:
        key = str(raw).strip()
        if not key:
            continue
        room = by_name.get(key)
        if room is None:
            room = by_label.get(key)
        if room is None:
            room = by_label_ci.get(key.casefold())
        if room is None:
            missing.append(key)
            continue
        resolved.append(str(room.name))
    if missing:
        raise ValueError(f"unknown rooms on primary asset: {', '.join(missing)}")
    if not resolved:
        raise ValueError("room_ids must be a non-empty list")
    return resolved


def build_room_details(coord: Any, room_ids: list[str]) -> list[dict[str, Any]]:
    """Hang room shells under the mission; live zones are sampled at run time."""
    by_name = {room.name: room for room in coord.rooms}
    details: list[dict[str, Any]] = []
    for room_id in room_ids:
        room = by_name.get(room_id)
        if room is None or getattr(room, "forbidden", False):
            continue
        details.append({"room_id": room_id, "zones": [], "frame": "live"})
    return details


async def sample_room_live_zones(
    polygon_golden_cm: Any,
    transform: Any,
    *,
    asset_entry_id: str | None = None,
    room_id: str | None = None,
    rooms: list[Any] | None = None,
    peer_room_ids: set[str] | None = None,
    client: Any = None,
    completed: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Ask the addon for live-frame zones. Neighbours are resolved there."""
    if client is None:
        raise ValetudoApiError(
            "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
        )
    stored_rooms = []
    for room in rooms or []:
        if hasattr(room, "to_storage"):
            stored_rooms.append(room.to_storage())
        else:
            stored_rooms.append(
                {
                    "name": getattr(room, "name", None) or getattr(room, "room_id", ""),
                    "polygon_cm": getattr(room, "polygon_cm", None) or [],
                    "forbidden": bool(getattr(room, "forbidden", False)),
                }
            )
    body: dict[str, Any] = {
        "polygon_golden_cm": polygon_golden_cm,
        "transform": {
            "dx_cm": transform.dx_cm,
            "dy_cm": transform.dy_cm,
            "theta_rad": transform.theta_rad,
            "confidence": transform.confidence,
        },
        "rooms": stored_rooms,
        "room_id": room_id,
        "peer_room_ids": list(peer_room_ids or []),
        "asset_entry_id": asset_entry_id,
    }
    if completed is not None:
        body["completed"] = completed
    data = await client.compute("zones", body)
    if data.get("ok") is False:
        raise ValetudoApiError(str(data.get("error") or "addon zones failed"))
    data.pop("ok", None)
    return data


@dataclass
class _CoverageWorld:
    """Plain copy of the addon fusion snapshot. The maths stays in the addon."""

    cell_cm: float
    walkable: set[tuple[int, int]]
    start: tuple[int, int]
    rooms: list[dict[str, Any]]
    forbidden_polygons: list[Any]

    def as_payload(self) -> dict[str, Any]:
        return {
            "cell_cm": self.cell_cm,
            "walkable": [list(cell) for cell in self.walkable],
            "start": [self.start[0], self.start[1]],
            "rooms": self.rooms,
            "forbidden_polygons": self.forbidden_polygons,
        }


class MissionManager:
    """Owns mission definitions, history, and the scheduler tick."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store = Store(hass, MISSION_STORAGE_VERSION, MISSION_STORAGE_KEY)
        self.missions: dict[str, Mission] = {}
        self.history: list[MissionRun] = []
        self._last_fire: dict[str, str] = {}
        self._unsub = None
        # Active run FSM (F37); parallel to legacy MissionRun history rows.
        self.active_run_fsm: MissionRunController | None = None
        self._run_tasks: dict[str, asyncio.Task] = {}
        # Live-cm Valetudo path snapshot at slice start (F33-G06): capture and
        # live mission_track only keep the suffix after this baseline.
        self._path_baselines: dict[str, list[list[float]]] = {}

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.missions = {}
        for item in data.get("missions") or []:
            try:
                mission = Mission.from_storage(item)
                self.missions[mission.id] = mission
            except ValueError as err:
                _LOGGER.warning("Skipping corrupt mission: %s", err)
        self.history = []
        for item in data.get("history") or []:
            try:
                self.history.append(MissionRun.from_storage(item))
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Skipping corrupt mission run: %s", err)
        self._last_fire = {
            str(k): str(v) for k, v in (data.get("last_fire") or {}).items()
        }
        raw_fsm = data.get("active_run_fsm")
        self.active_run_fsm = None
        if isinstance(raw_fsm, dict) and raw_fsm.get("run_id"):
            try:
                self.active_run_fsm = MissionRunController.from_snapshot(raw_fsm)
                # Restart: no live asset tasks → calm sticky running phases.
                if self.active_run_fsm.phase not in {
                    "completed",
                    "partial",
                    "failed",
                    "cancelled",
                    "idle",
                }:
                    for item in self.active_run_fsm.work:
                        if item.state == "in_progress":
                            item.state = "deferred"
                            item.asset_id = None
                    if any(
                        i.state in {"pending", "deferred"}
                        for i in self.active_run_fsm.work
                    ):
                        self.active_run_fsm.phase = "waiting_capacity"
                    else:
                        self.active_run_fsm.finalize_if_done()
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Ignoring corrupt active_run_fsm: %s", err)
                self.active_run_fsm = None

    async def async_save(self) -> None:
        payload = {
            "missions": [m.to_storage() for m in self.missions.values()],
            "history": [r.to_storage() for r in self.history[:MISSION_HISTORY_LIMIT]],
            "last_fire": self._last_fire,
            "active_run_fsm": (
                self.active_run_fsm.to_snapshot() if self.active_run_fsm else None
            ),
        }
        await self._store.async_save(payload)

    def start_scheduler(self) -> None:
        if self._unsub is not None:
            return
        from datetime import timedelta

        self._unsub = async_track_time_interval(
            self.hass, self._async_tick, timedelta(seconds=30)
        )

    def stop_scheduler(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    def list_missions(self) -> list[dict[str, Any]]:
        return [
            m.to_public()
            for m in sorted(self.missions.values(), key=lambda m: m.name)
        ]

    def list_history(self, *, limit: int = 50) -> list[dict[str, Any]]:
        return [r.to_storage() for r in self.history[: max(1, min(limit, 200))]]

    def mission_view(self) -> dict[str, Any] | None:
        """UI payload for the active run FSM (F37), if any."""
        if self.active_run_fsm is None:
            return None
        return self.active_run_fsm.mission_view()

    def _fsm_asset_event(self, entry_id: str, event: str, **payload: Any) -> None:
        """Forward asset outcomes into the active mission FSM (best-effort)."""
        fsm = self.active_run_fsm
        if fsm is None:
            return
        try:
            # Ensure work item is in_progress for this room so slice_finished applies.
            room_id = str(payload.get("room_id") or "")
            if room_id and event in {"slice_finished", "room_blocked"}:
                for item in fsm.work:
                    if item.room_id == room_id and item.state in {
                        "pending",
                        "deferred",
                    }:
                        item.state = "in_progress"
                        item.asset_id = entry_id
                        break
            fsm.apply_asset_event(entry_id, event, **payload)
            fsm.finalize_if_done()
        except MissionTransitionError as err:
            _LOGGER.debug("Mission FSM ignored %s: %s", event, err.reason)

    def get_run(self, run_id: str) -> MissionRun | None:
        for run in self.history:
            if run.run_id == run_id:
                return run
        return None

    async def async_upsert_mission(self, data: dict[str, Any]) -> Mission:
        now = dt_util.utcnow().isoformat()
        mission_id = str(data.get("id") or uuid.uuid4().hex[:12])
        existing = self.missions.get(mission_id)
        schedule = normalize_schedule(data.get("schedule"))
        room_ids_raw = [str(r) for r in (data.get("room_ids") or [])]
        if not room_ids_raw:
            raise ValueError("room_ids must be a non-empty list")
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("name is required")
        primary = str(
            data.get("primary_entry_id")
            or (existing.primary_entry_id if existing else "")
            or _default_primary_entry(self.hass)
        )
        if not primary:
            raise ValueError("primary_entry_id is required")
        assets = asset_coordinators(self.hass)
        if primary not in assets:
            raise ValueError(f"unknown primary asset {primary}")
        room_ids = resolve_room_ids(assets[primary], room_ids_raw)

        mission = Mission(
            id=mission_id,
            name=name,
            room_ids=room_ids,
            primary_entry_id=primary,
            suction_level=data.get("suction_level"),
            schedule=schedule,
            skip_holidays=bool(data.get("skip_holidays", False)),
            holiday_calendar_entity=data.get("holiday_calendar_entity")
            or (existing.holiday_calendar_entity if existing else None),
            status="scheduled" if schedule else "idle",
            assignment=None,
            last_run_id=existing.last_run_id if existing else None,
            created_at=existing.created_at if existing else now,
            updated_at=now,
            room_details=build_room_details(assets[primary], room_ids),
        )
        self.missions[mission.id] = mission
        await self.async_save()

        # One-shot: start immediately after save.
        if schedule is None and data.get("start_now", True):
            await self.async_start_mission(mission.id)
        return self.missions[mission.id]

    async def async_delete_mission(self, mission_id: str) -> None:
        if mission_id not in self.missions:
            raise ValueError(f"unknown mission {mission_id}")
        mission = self.missions[mission_id]
        if mission.status == "running":
            raise ValueError("cannot delete a running mission; cancel it first")
        del self.missions[mission_id]
        await self.async_save()

    def settle_cancelled_mission(self, mission: Mission) -> None:
        """Mark a running mission cancelled and stop its runner.

        Does not talk to the robot. The caller stops motion, otherwise this
        and ``async_cancel_navigation`` would call each other.
        """
        task = self._run_tasks.get(mission.id)
        current = asyncio.current_task()
        if task and not task.done() and task is not current:
            task.cancel()
        if mission.last_run_id:
            run = self.get_run(mission.last_run_id)
            if run and run.status == "running":
                run.status = "cancelled"
                run.ended_at = dt_util.utcnow().isoformat()
        if self.active_run_fsm and self.active_run_fsm.run_id == (
            mission.last_run_id or self.active_run_fsm.run_id
        ):
            try:
                self.active_run_fsm.cancel()
            except MissionTransitionError:
                pass
            self.active_run_fsm = None
        self._clear_path_baselines()
        mission.assignment = None
        if mission.schedule:
            mission.status = "scheduled"
        else:
            mission.status = "idle"
            self.missions.pop(mission.id, None)

    async def async_cancel_mission(self, mission_id: str) -> Mission:
        mission = self.missions.get(mission_id)
        if not mission:
            raise ValueError(f"unknown mission {mission_id}")
        pairs = _assignment_pairs(mission.assignment)
        if not pairs and mission.primary_entry_id:
            pairs = [(mission.primary_entry_id, [])]
        self.settle_cancelled_mission(mission)
        for entry_id, _rooms in pairs:
            coord = asset_coordinators(self.hass).get(entry_id)
            if coord:
                await coord.async_cancel_navigation(from_mission=True)
        await self.async_save()
        return mission

    def _clear_path_baselines(self) -> None:
        self._path_baselines.clear()

    def live_mission_track_golden_cm(
        self,
        entry_id: str,
        live_raw: dict[str, Any] | None,
        transform: Any,
    ) -> list[list[float]]:
        """Current-mission trail for the map card (F33-G03 / S25).

        Without an armed baseline the live mission track stays empty so a stale
        Valetudo path is not painted as „this mission“.
        """
        baseline = self._path_baselines.get(entry_id)
        if baseline is None:
            return []
        if transform is None or not live_raw:
            return []
        live_pts = extract_path_live_cm(live_raw)
        delta_live = path_since_baseline(live_pts, baseline)
        out: list[list[float]] = []
        for lx, ly in delta_live:
            gx, gy = transform.invert_cm(float(lx), float(ly))
            out.append([gx, gy])
        return out

    async def _async_arm_path_baseline(self, coord: Any, entry_id: str) -> None:
        """Snapshot Valetudo path + clear GoTo paint at mission slice start."""
        try:
            live_raw = await coord._api.get_map()  # noqa: SLF001
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Path baseline map fetch failed for %s: %s", entry_id, err)
            live_raw = None
        self._path_baselines[entry_id] = extract_path_live_cm(live_raw)
        clear = getattr(coord, "_clear_nav_paths", None)
        if callable(clear):
            clear()
        publish = getattr(coord, "_publish", None)
        if callable(publish):
            publish()

    async def async_start_mission(self, mission_id: str) -> MissionRun:
        mission = self.missions.get(mission_id)
        if not mission:
            raise ValueError(f"unknown mission {mission_id}")
        if mission.status == "running":
            raise ValueError("mission already running")
        assets = asset_coordinators(self.hass)
        if mission.primary_entry_id not in assets:
            raise ValueError("primary asset missing")

        # Available assets: all loaded robots (v1). Primary rooms define the floor.
        asset_ids = list(assets.keys())
        room_areas = _room_areas(assets[mission.primary_entry_id], mission.room_ids)
        assignment = partition_rooms(mission.room_ids, asset_ids, room_areas=room_areas)
        mission.assignment = assignment
        mission.status = "running"
        mission.room_details = build_room_details(
            assets[mission.primary_entry_id], mission.room_ids
        )

        run = MissionRun(
            run_id=uuid.uuid4().hex[:12],
            mission_name=mission.name,
            started_at=dt_util.utcnow().isoformat(),
            schedule_mission_id=mission.id if mission.schedule else None,
            scheduled_room_ids=list(mission.room_ids),
            assignment=deepcopy(assignment),
            status="running",
        )
        self.history.insert(0, run)
        self.history = self.history[:MISSION_HISTORY_LIMIT]
        mission.last_run_id = run.run_id
        # Mission-run FSM is the controller for work-set / replan / mission_view.
        # Align in_progress assets with partition_rooms so replan matches reality.
        try:
            fsm = MissionRunController(
                run_id=run.run_id, mission_name=mission.name
            )
            fsm.start(mission.room_ids, list(assets.keys()))
            by_room = {w.room_id: w for w in fsm.work}
            for item in fsm.work:
                item.state = "pending"
                item.asset_id = None
            for entry_id, room_ids in _assignment_pairs(assignment):
                for rid in room_ids:
                    item = by_room.get(rid)
                    if item is None:
                        continue
                    item.state = "in_progress"
                    item.asset_id = entry_id
            fsm.phase = "running"
            self.active_run_fsm = fsm
        except MissionTransitionError as err:
            _LOGGER.warning("Mission FSM start failed: %s", err)
            self.active_run_fsm = None
        await self.async_save()

        for coord in assets.values():
            # A new mission is a new user command. Drop a previous cancel/pause
            # so this run may drive; a later cancel sets the latch again.
            if hasattr(coord, "_user_stop"):
                coord._user_stop = False
            if hasattr(coord, "_action_paused"):
                coord._action_paused = False
            nav = getattr(coord, "navigation", None)
            release = getattr(nav, "release_motion", None)
            if callable(release):
                release()

        task = self.hass.async_create_task(
            self._async_execute_run(mission.id, run.run_id),
            name=f"rsb_mission_{mission.id}",
        )
        self._run_tasks[mission.id] = task
        return run

    async def _async_execute_run(self, mission_id: str, run_id: str) -> None:
        mission = self.missions.get(mission_id)
        run = self.get_run(run_id)
        if not mission or not run:
            return
        assets = asset_coordinators(self.hass)
        try:
            workers = [
                self._async_run_asset_slice(
                    mission,
                    run,
                    entry_id,
                    room_ids,
                    suction_level=mission.suction_level,
                )
                for entry_id, room_ids in _assignment_pairs(mission.assignment)
                if room_ids
            ]
            if workers:
                await asyncio.gather(*workers)

            # F37 adaptive replan: rooms blocked on one asset may still be
            # pending for another capable vacuum — run those intents once.
            await self._async_replan_pass(mission, run, assets)

            fsm = self.active_run_fsm
            if fsm is not None and fsm.run_id == run.run_id:
                fsm.finalize_if_done()
                if fsm.phase in {"completed", "partial", "failed", "cancelled"}:
                    run.status = fsm.phase
                elif run.blocked_room_ids and run.cleaned_room_ids:
                    run.status = "partial"
                elif run.blocked_room_ids or (
                    run.failed_room_ids and not run.cleaned_room_ids
                ):
                    run.status = "failed"
                elif run.failed_room_ids:
                    run.status = "partial"
                else:
                    run.status = "completed"
            elif run.blocked_room_ids and run.cleaned_room_ids:
                run.status = "partial"
            elif run.blocked_room_ids and not run.cleaned_room_ids:
                run.status = "failed"
            elif run.failed_room_ids and not run.cleaned_room_ids:
                run.status = "failed"
            elif run.failed_room_ids:
                run.status = "partial"
            else:
                run.status = "completed"
        except asyncio.CancelledError:
            run.status = "cancelled"
            raise
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("Mission %s failed: %s", mission_id, err)
            run.status = "failed"
            run.error = str(err)
        finally:
            self._clear_path_baselines()
            run.ended_at = dt_util.utcnow().isoformat()
            if self.active_run_fsm and self.active_run_fsm.run_id == run_id:
                # Mirror legacy run status onto FSM terminal phase when still open.
                if self.active_run_fsm.phase not in {
                    "completed",
                    "partial",
                    "failed",
                    "cancelled",
                }:
                    if run.status == "cancelled":
                        self.active_run_fsm.cancel()
                    elif run.status == "completed":
                        for item in self.active_run_fsm.work:
                            if item.state != "blocked":
                                item.state = "done"
                        self.active_run_fsm.finalize_if_done()
                    elif run.status == "partial":
                        self.active_run_fsm.phase = "partial"
                    elif run.status == "failed":
                        self.active_run_fsm.phase = "failed"
                self.active_run_fsm = None
            one_shot = mission.schedule is None
            if one_shot:
                # Definition deleted; history kept (schedule_mission_id already null).
                self.missions.pop(mission_id, None)
            else:
                mission.status = "scheduled"
                mission.assignment = None
                mission.updated_at = dt_util.utcnow().isoformat()
            self._run_tasks.pop(mission_id, None)
            await self.async_save()

    async def _async_replan_pass(
        self,
        mission: Mission,
        run: MissionRun,
        assets: dict[str, Any],
    ) -> None:
        """Dispatch FSM pending rooms onto alternate assets after blocks (F37)."""
        fsm = self.active_run_fsm
        if fsm is None or fsm.run_id != run.run_id:
            return
        # Rooms already decided on the legacy run must not be cleaned twice.
        settled = set(run.cleaned_room_ids) | set(run.blocked_room_ids) | set(
            run.failed_room_ids
        )
        for item in fsm.work:
            if item.room_id in settled and item.state in {"pending", "deferred"}:
                item.state = (
                    "done"
                    if item.room_id in run.cleaned_room_ids
                    else "blocked"
                )
                item.asset_id = None
        # Promote deferred→pending when capacity exists, then tick.
        terminal = {"completed", "partial", "failed", "cancelled"}
        for _ in range(8):  # hard cap — avoid endless replan loops
            if fsm.phase in terminal:
                return
            intents = fsm.tick_dispatch()
            if not intents:
                fsm.finalize_if_done()
                return
            # Drop rooms already settled; undo their in_progress mark.
            todo: dict[str, list[str]] = {}
            for intent in intents:
                rid = str(intent.get("room_id") or "")
                aid = str(intent.get("asset_id") or "")
                if not rid or not aid or rid in settled:
                    for item in fsm.work:
                        if item.room_id == rid and item.state == "in_progress":
                            item.state = "blocked" if rid in settled else "pending"
                            item.asset_id = None
                    continue
                if aid not in assets:
                    continue
                todo.setdefault(aid, []).append(rid)
            if not todo:
                fsm.finalize_if_done()
                return
            workers = [
                self._async_run_asset_slice(
                    mission,
                    run,
                    entry_id,
                    room_ids,
                    suction_level=mission.suction_level,
                )
                for entry_id, room_ids in todo.items()
                if room_ids
            ]
            if workers:
                await asyncio.gather(*workers)
            settled = set(run.cleaned_room_ids) | set(run.blocked_room_ids) | set(
                run.failed_room_ids
            )
            for item in fsm.work:
                if item.room_id in settled and item.state in {
                    "pending",
                    "deferred",
                    "in_progress",
                }:
                    item.state = (
                        "done"
                        if item.room_id in run.cleaned_room_ids
                        else "blocked"
                    )
                    item.asset_id = None
            if fsm.finalize_if_done():
                return

    async def async_start_room_clean(
        self,
        *,
        entry_id: str,
        room_ids: list[str],
        name: str | None = None,
    ) -> Mission:
        """Ad-hoc clean: one mission, zones under each room, then the normal runner."""
        assets = asset_coordinators(self.hass)
        coord = assets.get(entry_id)
        if coord is None:
            raise ValueError(f"unknown asset {entry_id}")
        resolved = resolve_room_ids(coord, list(room_ids))
        by_name = {room.name: room for room in coord.rooms}
        labels = [
            (by_name[rid].label or rid) if rid in by_name else rid for rid in resolved
        ]
        title = (name or "").strip() or (
            labels[0] if len(labels) == 1 else "Putzen: " + ", ".join(labels)
        )
        return await self.async_upsert_mission(
            {
                "name": title,
                "room_ids": resolved,
                "primary_entry_id": entry_id,
                "schedule": None,
                "start_now": True,
            }
        )

    async def _async_run_asset_slice(
        self,
        mission: Mission,
        run: MissionRun,
        entry_id: str,
        room_ids: list[str],
        *,
        suction_level: str | None,
    ) -> None:
        coord = asset_coordinators(self.hass).get(entry_id)
        if not coord:
            run.failed_room_ids.extend(room_ids)
            return

        # Mission critical section: Nav→Zone keeps going. Live-Matching may
        # update coord.transform to the latest match in the background; we
        # re-read it between phases. Rematch must not abort the robot (F08).
        coord.push_ops_hold()
        try:
            await self._async_run_asset_slice_inner(
                mission,
                run,
                coord,
                entry_id,
                room_ids,
                suction_level=suction_level,
            )
        finally:
            coord.pop_ops_hold()

    async def _async_sample_zones(
        self,
        coord: Any,
        polygon_golden_cm: Any,
        transform: Any,
        *,
        asset_entry_id: str | None,
        room_id: str,
        rooms: list[Any],
        peer_room_ids: set[str],
        coverage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Rectangle cover for one room. The raster runs in the addon."""
        completed = None
        if coverage is not None:
            completed = {
                "cell_cm": coverage.get("cell_cm"),
                "cells": list(coverage.get("cells") or []),
            }
        return await sample_room_live_zones(
            polygon_golden_cm,
            transform,
            asset_entry_id=asset_entry_id,
            room_id=room_id,
            rooms=rooms,
            peer_room_ids=peer_room_ids,
            client=getattr(coord, "addon_client", None),
            completed=completed,
        )

    async def _async_coverage_world(
        self,
        coord: Any,
        transform: Any,
        room_ids: list[str],
    ) -> Any | None:
        """Current fusion floor in golden pixel indices, or None if maps are missing.

        Fusion and the footprint erosion run in the addon.
        """
        if transform is None or not getattr(coord, "golden_raw", None):
            return None
        client = getattr(coord, "addon_client", None)
        if client is None or not getattr(coord, "addon_ready", False):
            raise ValetudoApiError(
                "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
            )
        live_raw = await coord._api.get_map()  # noqa: SLF001
        robot = None
        try:
            robot = parse_map(live_raw).robot_cm
        except Exception:  # noqa: BLE001
            robot = None
        data = await client.compute(
            "coverage_world",
            {
                "golden": coord.golden_raw,
                "live": live_raw,
                "transform": {
                    "dx_cm": transform.dx_cm,
                    "dy_cm": transform.dy_cm,
                    "theta_rad": transform.theta_rad,
                    "confidence": transform.confidence,
                },
                "robot_cm": list(robot) if robot else None,
                "robot_radius_cm": DEFAULT_ROBOT_RADIUS_CM,
                "mission_room_ids": list(room_ids),
                "rooms": [
                    {
                        "room_id": str(getattr(room, "name", "")),
                        "polygon_cm": getattr(room, "polygon_cm", None) or [],
                        "forbidden": bool(getattr(room, "forbidden", False)),
                    }
                    for room in (getattr(coord, "rooms", None) or [])
                ],
            },
        )
        if not data.get("ok", False):
            return None
        return _CoverageWorld(
            cell_cm=float(data["cell_cm"]),
            walkable={(int(c[0]), int(c[1])) for c in data.get("walkable") or []},
            start=(int(data["start"][0]), int(data["start"][1])),
            rooms=list(data.get("rooms") or []),
            forbidden_polygons=list(data.get("forbidden_polygons") or []),
        )

    async def _coverage_act(
        self,
        coord: Any,
        state: dict[str, Any],
        action: str,
        **extra: Any,
    ) -> dict[str, Any]:
        client = getattr(coord, "addon_client", None)
        if client is None or not getattr(coord, "addon_ready", False):
            raise ValetudoApiError(
                "Addon erforderlich — ohne Addon startet RobotsSecondBrain nicht."
            )
        data = await client.compute(
            "coverage",
            {"action": action, "run": dict(state), **extra},
        )
        if data.get("run"):
            state.clear()
            state.update(data["run"])
        return data

    @staticmethod
    def _mark_coverage_partial(run: MissionRun, decision: Any) -> None:
        run.error = str(getattr(decision, "label", "") or decision)
        for rid in decision.room_ids:
            if rid not in run.failed_room_ids:
                run.failed_room_ids.append(rid)
        if decision.open_count and not decision.room_ids:
            if "__coverage__" not in run.failed_room_ids:
                run.failed_room_ids.append("__coverage__")

    async def _async_run_asset_slice_inner(
        self,
        mission: Mission,
        run: MissionRun,
        coord: Any,
        entry_id: str,
        room_ids: list[str],
        *,
        suction_level: str | None,
    ) -> None:
        # Phase 1 — match once (weak → F11 scan). No rematch later in this slice.
        try:
            await coord._ensure_match(scan_if_needed=True)  # noqa: SLF001
        except Exception as err:  # noqa: BLE001 — any match/scan failure blocks this asset
            run.failed_room_ids.extend(room_ids)
            run.error = str(err)
            _LOGGER.warning(
                "Mission scan/match failed for %s: %s", entry_id, err
            )
            return

        # Best-effort suction; ignore if Valetudo API lacks the endpoint.
        if suction_level:
            try:
                await coord._api._request_json(  # noqa: SLF001 — optional capability
                    "PUT",
                    "/api/v2/robot/capabilities/FanSpeedControlCapability/preset",
                    json={"name": suction_level},
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("FanSpeed preset %s unsupported on %s", suction_level, entry_id)

        details = {
            str(item.get("room_id")): item for item in (mission.room_details or [])
        }
        transform = coord.transform
        if transform is None:
            run.failed_room_ids.extend(room_ids)
            run.error = "No transform after ensure_match"
            return

        # Fresh mission trail: ignore Valetudo's pre-mission path (F33-G06).
        await self._async_arm_path_baseline(coord, entry_id)

        world = await self._async_coverage_world(coord, transform, room_ids)
        coverage: dict[str, Any] | None = None
        if world is not None:
            coverage = {
                "cell_cm": world.cell_cm,
                "cells": [],
                "rounds": 0,
                "last_open": None,
                "inflight": None,
            }

        async def _follow_if_last(last: bool) -> None:
            nonlocal world
            if coverage is None or world is None or not last:
                return
            fresh = await self._async_coverage_world(coord, transform, room_ids)
            if fresh is not None and fresh.cell_cm == coverage.get("cell_cm"):
                world = fresh
            raw = await self._coverage_act(
                coord, coverage, "follow_up", world=world.as_payload()
            )
            decision = type(
                "Decision",
                (),
                {
                    "needs_more": bool(raw.get("needs_more")),
                    "reason": str(raw.get("reason") or ""),
                    "room_ids": list(raw.get("room_ids") or []),
                    "open_count": int(raw.get("open_count") or 0),
                    "label": str(raw.get("label") or ""),
                },
            )()
            if decision.needs_more and decision.room_ids:
                queue.extend(list(decision.room_ids))
                return
            if decision.open_count and decision.reason != "covered":
                self._mark_coverage_partial(run, decision)

        queue: list[str] = list(room_ids)
        idx = 0
        while idx < len(queue):
            # Pause holds the whole mission, not only the current GoTo.
            # Cancel ends the run instead of stepping to the next room.
            wait_paused = getattr(coord, "async_wait_if_user_paused", None)
            if callable(wait_paused):
                await wait_paused()
            if getattr(coord, "_user_stop", False):
                raise asyncio.CancelledError
            room_id = queue[idx]
            is_last = idx == len(queue) - 1
            idx += 1
            room_obj = next((r for r in coord.rooms if r.name == room_id), None)
            if room_obj is not None and getattr(room_obj, "forbidden", False):
                continue
            room_plan = details.get(room_id)
            if room_plan is None:
                room_plan = {"room_id": room_id, "zones": []}
                mission.room_details = list(mission.room_details or []) + [room_plan]
                details[room_id] = room_plan

            # Prefer the latest Live-Matching transform; never block on rematch.
            transform = coord.transform or transform
            if transform is None:
                run.failed_room_ids.append(room_id)
                run.error = f"Lost transform before room {room_id}"
                continue

            # Phase 2 — with coverage, replan every room against the mask.
            # Without a fusion snapshot, keep the old "sample once" behaviour.
            if (
                coverage is not None
                and room_obj is not None
                and not getattr(room_obj, "forbidden", False)
            ):
                sampled = await self._async_sample_zones(
                    coord,
                    room_obj.polygon_cm,
                    transform,
                    asset_entry_id=entry_id,
                    room_id=room_id,
                    rooms=list(coord.rooms),
                    peer_room_ids=set(room_ids),
                    coverage=coverage,
                )
                room_plan.update(sampled)
            elif (
                room_obj is not None
                and not getattr(room_obj, "forbidden", False)
                and not room_plan.get("zones")
            ):
                sampled = await self._async_sample_zones(
                    coord,
                    room_obj.polygon_cm,
                    transform,
                    asset_entry_id=entry_id,
                    room_id=room_id,
                    rooms=list(coord.rooms),
                    peer_room_ids=set(room_ids),
                )
                room_plan.update(sampled)

            iterations = int(room_obj.iterations) if room_obj is not None else 1
            frame = str(room_plan.get("frame") or "golden")
            zones = list(room_plan.get("zones") or [])
            zones_done = 0
            if not zones:
                if room_plan.get("coverage_skip"):
                    if (
                        room_plan.get("coverage_skip") == "covered"
                        and room_id not in run.cleaned_room_ids
                    ):
                        run.cleaned_room_ids.append(room_id)
                        self._fsm_asset_event(
                            entry_id, "slice_finished", room_id=room_id
                        )
                    await _follow_if_last(is_last)
                    continue
                run.failed_room_ids.append(room_id)
                run.error = f"No cleaning zones for room {room_id}"
                _LOGGER.warning("Mission room %s has no zones after sampling", room_id)
                continue

            def _zone_rect_live(zone: dict[str, Any]) -> list[float] | None:
                rect = zone.get("rect_cm") or []
                if len(rect) != 4:
                    return None
                if frame == "live":
                    return [float(v) for v in rect]
                return [float(v) for v in rect_golden_to_live(rect, transform)]

            # Phase 3 — Anfahren zur geometrischen/begehbaren Raummitte; Ankunft
            # bei ≤1,5 m. Danach ZoneCleaning (Annahme: von der Mitte erreichbar).
            live_now = parse_map(await coord._api.get_map())  # noqa: SLF001
            robot_now = live_now.robot_cm
            room_goal: tuple[float, float] | None = None
            if room_obj is not None and room_obj.polygon_cm:
                live_poly = transform_polygon(room_obj.polygon_cm, transform)
                goal_data = await coord.addon_client.compute(
                    "room_goal",
                    {
                        "live": live_now.raw,
                        "polygon": live_poly,
                        "mode": "mission",
                    },
                )
                goal_point = goal_data.get("point") or [0.0, 0.0]
                room_goal = (float(goal_point[0]), float(goal_point[1]))

            already_near_room = False
            if robot_now is not None and room_goal is not None:
                already_near_room = (
                    math.hypot(
                        float(robot_now[0]) - room_goal[0],
                        float(robot_now[1]) - room_goal[1],
                    )
                    <= DEFAULT_ROOM_CENTER_ARRIVAL_CM
                )

            if already_near_room:
                _LOGGER.info(
                    "Mission room %s: skip Anfahren — within %.0f cm of room centre",
                    room_id,
                    DEFAULT_ROOM_CENTER_ARRIVAL_CM,
                )
            elif room_goal is not None:
                if callable(wait_paused):
                    await wait_paused()
                try:
                    await coord.async_navigate_to_room(
                        room_id,
                        goal_live_cm=room_goal,
                        ensure_match=False,
                        session_intent="mission_slice",
                        accept_near_points=[room_goal],
                        accept_near_cm=DEFAULT_ROOM_CENTER_ARRIVAL_CM,
                    )
                except NoPathError:
                    run.blocked_room_ids.append(room_id)
                    self._fsm_asset_event(
                        entry_id,
                        "room_blocked",
                        room_id=room_id,
                        reason="no_path",
                    )
                    _LOGGER.info(
                        "Mission room %s blocked (no path) on %s",
                        room_id,
                        entry_id,
                    )
                    continue
                except ValetudoApiError as err:
                    msg = str(err).lower()
                    if (
                        "no path" in msg
                        or "unreachable" in msg
                        or "blocked" in msg
                    ):
                        run.blocked_room_ids.append(room_id)
                        self._fsm_asset_event(
                            entry_id,
                            "room_blocked",
                            room_id=room_id,
                            reason=str(err),
                        )
                    else:
                        run.failed_room_ids.append(room_id)
                        run.error = str(err)
                        _LOGGER.warning(
                            "Mission room %s failed: %s", room_id, err
                        )
                    continue
                except Exception as err:  # noqa: BLE001
                    run.failed_room_ids.append(room_id)
                    run.error = str(err)
                    _LOGGER.warning("Mission room %s failed: %s", room_id, err)
                    continue

            transform = coord.transform or transform
            # More rooms, or a gap that would survive this zone, suppress dock
            # (F08-G07, F45). The zone itself is not stopped or re-cut.
            sent_transform = transform
            rooms_left_after = not is_last

            # Resolve all live rects, then one (or batched) ZoneCleaning call
            # so Valetudo does not dock between zones of the same room.
            live_rects: list[list[float]] = []
            for zone in zones:
                transform = coord.transform or transform
                if transform is None and frame != "live":
                    zone["state"] = "blocked"
                    continue
                try:
                    live_rect = _zone_rect_live(zone)
                    if live_rect is None or len(live_rect) != 4:
                        zone["state"] = "blocked"
                        continue
                    live_rects.append(live_rect)
                except Exception as err:  # noqa: BLE001
                    zone["state"] = "blocked"
                    _LOGGER.warning(
                        "Zone rect resolve failed in room %s (%s)",
                        room_id,
                        err,
                    )

            gap_remains = False
            if coverage is not None and is_last:
                fresh_world = await self._async_coverage_world(
                    coord, sent_transform, room_ids
                )
                if (
                    fresh_world is not None
                    and fresh_world.cell_cm == coverage.get("cell_cm")
                ):
                    world = fresh_world
            if (
                coverage is not None
                and world is not None
                and is_last
                and live_rects
            ):
                try:
                    gap_data = await self._coverage_act(
                        coord,
                        coverage,
                        "gap_if_stamped",
                        rects=live_rects,
                        transform={
                            "dx_cm": sent_transform.dx_cm,
                            "dy_cm": sent_transform.dy_cm,
                            "theta_rad": sent_transform.theta_rad,
                            "confidence": sent_transform.confidence,
                        },
                        world=world.as_payload(),
                    )
                    gap_remains = bool(gap_data.get("gap"))
                except Exception:  # noqa: BLE001
                    gap_remains = False
            dock_held = bool(rooms_left_after or gap_remains)

            if live_rects:
                if callable(wait_paused):
                    await wait_paused()
                if getattr(coord, "_user_stop", False):
                    raise asyncio.CancelledError
                if coverage is not None:
                    await self._coverage_act(
                        coord, coverage, "arm_zone", rects=live_rects
                    )
                try:
                    await coord.async_run_zone(
                        live_rects,
                        iterations=iterations,
                        more_work_pending=dock_held,
                    )
                    for zone in zones:
                        if zone.get("state") != "blocked":
                            zone["state"] = "done"
                            zones_done += 1
                except Exception as err:  # noqa: BLE001
                    for zone in zones:
                        if zone.get("state") != "blocked":
                            zone["state"] = "blocked"
                    if coverage is not None:
                        await self._coverage_act(coord, coverage, "abort_zone")
                    _LOGGER.warning(
                        "Zone batch in room %s failed (%s)",
                        room_id,
                        err,
                    )
            if zones_done == 0:
                if coverage is not None:
                    await self._coverage_act(coord, coverage, "abort_zone")
                run.failed_room_ids.append(room_id)
                run.error = f"Zone cleaning did not start/finish for {room_id}"
                self._fsm_asset_event(
                    entry_id,
                    "room_blocked",
                    room_id=room_id,
                    reason="zone_batch_failed",
                )
                _LOGGER.warning(
                    "Mission room %s: all %s zone(s) blocked — not counting as cleaned",
                    room_id,
                    len(zones),
                )
                continue
            # At least one zone cleaned; partial coverage still finishes the room.
            # Stamp with the transform that was current when the rects were sent.
            if coverage is not None and world is not None:
                await self._coverage_act(
                    coord,
                    coverage,
                    "commit_success",
                    rects=live_rects,
                    transform={
                        "dx_cm": sent_transform.dx_cm,
                        "dy_cm": sent_transform.dy_cm,
                        "theta_rad": sent_transform.theta_rad,
                        "confidence": sent_transform.confidence,
                    },
                    walkable=[list(cell) for cell in world.walkable],
                )
            run.cleaned_room_ids.append(room_id)
            self._fsm_asset_event(
                entry_id, "slice_finished", room_id=room_id
            )
            # Snapshot Valetudo's path after each room — the firmware often
            # keeps only the recent segment, so end-of-mission alone loses
            # earlier rooms (F33-G06).
            await self._async_capture_swept_path(
                run, coord, entry_id, merge=True, with_fusion=False
            )
            await _follow_if_last(is_last)

        # Final fusion snapshot for history preview (F33).
        await self._async_capture_swept_path(
            run, coord, entry_id, merge=True, with_fusion=True
        )

        await self.async_save()

    async def _async_capture_swept_path(
        self,
        run: MissionRun,
        coord: Any,
        entry_id: str,
        *,
        merge: bool = True,
        with_fusion: bool = False,
    ) -> None:
        """Append/merge post-baseline Valetudo path into ``run.swept_paths`` (F33-G06)."""
        try:
            live_raw = await coord._api.get_map()  # noqa: SLF001
            transform = coord.transform
            live_pts = extract_path_live_cm(live_raw)
            baseline = self._path_baselines.get(entry_id)
            delta_live = path_since_baseline(live_pts, baseline)
            segment: list[list[float]] = []
            if transform is not None:
                for lx, ly in delta_live:
                    gx, gy = transform.invert_cm(float(lx), float(ly))
                    segment.append([gx, gy])
            fusion_view = None
            if with_fusion:
                try:
                    if coord.golden_raw and transform is not None and live_raw:
                        view = await coord.addon_client.compute(
                            "fusion_view",
                            {
                                "golden": coord.golden_raw,
                                "live": live_raw,
                                "transform": {
                                    "dx_cm": transform.dx_cm,
                                    "dy_cm": transform.dy_cm,
                                    "theta_rad": transform.theta_rad,
                                    "confidence": transform.confidence,
                                },
                            },
                        )
                        fusion_view = view.get("fusion_view")
                except Exception as fuse_err:  # noqa: BLE001
                    _LOGGER.debug(
                        "Mission fusion snapshot failed for %s: %s",
                        entry_id,
                        fuse_err,
                    )

            existing: dict[str, Any] | None = None
            for item in run.swept_paths:
                if item.get("asset_entry_id") == entry_id:
                    existing = item
                    break

            if existing is None:
                run.swept_paths.append(
                    {
                        "asset_entry_id": entry_id,
                        "vacuum_entity": coord.vacuum_entity,
                        "transform_snapshot": (
                            transform.to_dict() if transform else None
                        ),
                        "path_golden_cm": list(segment),
                        "fusion_view": fusion_view,
                    }
                )
                return

            if merge and segment:
                prev = list(existing.get("path_golden_cm") or [])
                existing["path_golden_cm"] = merge_path_cm(prev, segment)
            elif segment and not merge:
                existing["path_golden_cm"] = list(segment)
            if transform is not None:
                existing["transform_snapshot"] = transform.to_dict()
            if with_fusion and fusion_view is not None:
                existing["fusion_view"] = fusion_view
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Swept path capture failed for %s: %s", entry_id, err)

    @callback
    def _async_tick(self, now: datetime) -> None:
        self.hass.async_create_task(self._async_check_due(now))

    async def _async_check_due(self, now: datetime) -> None:
        local = dt_util.as_local(now)
        for mission in list(self.missions.values()):
            if mission.schedule is None:
                continue
            is_holiday = False
            if mission.skip_holidays:
                is_holiday = await self._async_is_holiday(
                    mission.holiday_calendar_entity, local
                )
            fire_key = self._last_fire.get(mission.id)
            if mission_is_due(
                mission, local, is_holiday=is_holiday, last_fire_key=fire_key
            ):
                weekday = WEEKDAYS[local.weekday()]
                hhmm = (mission.schedule or {}).get(weekday) or ""
                self._last_fire[mission.id] = (
                    f"{mission.id}:{local.date().isoformat()}:{weekday}:{hhmm}"
                )
                try:
                    await self.async_start_mission(mission.id)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Scheduled start of %s failed: %s", mission.id, err)
                await self.async_save()

    async def _async_is_holiday(
        self, calendar_entity: str | None, local_now: datetime
    ) -> bool:
        if not calendar_entity:
            return False
        state = self.hass.states.get(calendar_entity)
        if state is None:
            return False
        # HA calendar entities often expose "on" when an event is active.
        if state.state == "on":
            return True
        # Also honour a message/summary containing "holiday" as a soft signal.
        summary = str(state.attributes.get("message") or "").lower()
        return "holiday" in summary or "feiertag" in summary

    def overview(self) -> dict[str, Any]:
        return {
            "assets": asset_summaries(self.hass),
            "missions": self.list_missions(),
            "history": self.list_history(limit=20),
            "mission_view": self.mission_view(),
        }


def _default_primary_entry(hass: HomeAssistant) -> str:
    assets = asset_coordinators(hass)
    if not assets:
        return ""
    # Prefer the asset that already has rooms.
    with_rooms = [eid for eid, c in assets.items() if c.rooms]
    if len(with_rooms) == 1:
        return with_rooms[0]
    if with_rooms:
        return sorted(with_rooms)[0]
    return sorted(assets.keys())[0]


def _assignment_pairs(
    assignment: list[dict[str, Any]] | None,
) -> list[tuple[str, list[str]]]:
    out: list[tuple[str, list[str]]] = []
    for item in assignment or []:
        out.append(
            (
                str(item.get("asset_entry_id") or ""),
                [str(r) for r in (item.get("room_ids") or [])],
            )
        )
    return out


def _room_areas(coord: Any, room_ids: list[str]) -> dict[str, float]:
    areas: dict[str, float] = {}
    by_name = {room.name: room for room in coord.rooms}
    for rid in room_ids:
        room = by_name.get(rid)
        if not room or not room.polygon_cm:
            areas[rid] = 1.0
            continue
        xs = [p[0] for p in room.polygon_cm]
        ys = [p[1] for p in room.polygon_cm]
        areas[rid] = max(1.0, (max(xs) - min(xs)) * (max(ys) - min(ys)))
    return areas
