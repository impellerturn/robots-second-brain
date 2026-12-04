"""Addon command / state / editor API contracts (F42) — in-process for tests."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from rsb_core.bridge import BridgeError, FakeBridgePair
from rsb_core.match_throttle import (
    MapFingerprint,
    MatchOrchestrator,
    fingerprint_from_map_stats,
)
from rsb_core.robot_io import FakeRobotIO, RobotIO


class CommandError(Exception):
    def __init__(self, message: str, *, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class AddonConfig:
    match_backend: Literal["remote", "embedded"] = "embedded"
    match_url: str | None = None
    match_mode: Literal["particle", "grid"] = "particle"
    bridge_token: str = "test-token"
    storage_dir: str = field(default_factory=lambda: tempfile.mkdtemp(prefix="rsb-addon-"))
    bind_host: str = "127.0.0.1"
    auth_token: str | None = "cmd-token"
    refresh_interval_s: float = 1.0
    live_matching_armed: bool = True

    def validate(self) -> None:
        forbidden = ("valetudo_host", "valetudo_password", "valetudo_user", "password")
        for key in forbidden:
            if hasattr(self, key) and getattr(self, key):
                raise CommandError(f"Valetudo secret {key} not allowed in addon config", status=400)
        # Explicit: dataclass must not define those fields.
        for key in forbidden:
            if key in self.__dataclass_fields__:
                raise CommandError(f"config schema contains forbidden {key}", status=400)
        if self.refresh_interval_s < 0:
            raise CommandError("refresh_interval_s must be >= 0", status=400)
        if self.match_backend == "remote" and not self.match_url:
            raise CommandError("match_url required for remote backend", status=400)
        if self.bind_host in {"0.0.0.0", "::"} and not self.auth_token:
            raise CommandError("open bind requires auth_token", status=400)


@dataclass
class AddonApp:
    config: AddonConfig
    bridge: FakeBridgePair | None = None
    robot_io: RobotIO | None = None
    schema_version: int = 1
    session: dict[str, Any] = field(default_factory=lambda: {"phase": "idle"})
    navigation: dict[str, Any] = field(default_factory=dict)
    match: dict[str, Any] = field(default_factory=dict)
    voice: dict[str, Any] = field(default_factory=dict)
    last_error: str | None = None
    _golden: dict[str, Any] | None = None
    _active_nav: bool = False
    match_calls: list[dict[str, Any]] = field(default_factory=list)
    match_unreachable: bool = False
    match_orchestrator: MatchOrchestrator | None = None
    _rooms: list[dict[str, Any]] = field(default_factory=list)
    _missions: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.config.validate()
        Path(self.config.storage_dir).mkdir(parents=True, exist_ok=True)
        if self.bridge is None:
            self.bridge = FakeBridgePair(token=self.config.bridge_token)
        if self.robot_io is None:
            self.robot_io = FakeRobotIO()
        if self.match_orchestrator is None:
            self.match_orchestrator = MatchOrchestrator(
                live_matching_armed=bool(self.config.live_matching_armed)
            )
        self._load_persisted()

    def ready(self) -> dict[str, Any]:
        storage_ok = os.access(self.config.storage_dir, os.W_OK)
        connected = bool(self.bridge and self.bridge.hub.connected)
        ok = storage_ok and connected
        return {
            "ok": ok,
            "bridge_connected": connected,
            "storage_writable": storage_ok,
        }

    def _auth(self, headers: dict[str, str] | None) -> None:
        if not self.config.auth_token:
            return
        token = (headers or {}).get("Authorization", "").removeprefix("Bearer ").strip()
        if token != self.config.auth_token:
            raise CommandError("unauthorized", status=401)

    def handle(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        raw_body: bytes | None = None,
    ) -> dict[str, Any]:
        method_u = method.upper()
        if path.startswith("/v1/commands/") and method_u != "POST":
            raise CommandError("method not allowed", status=405)
        if path.startswith("/v1/commands/"):
            self._auth(headers)
            return self._command(path.rsplit("/", 1)[-1], body or {})
        if path == "/v1/state" and method_u == "GET":
            return self.get_state()
        if path == "/v1/editor" and method_u == "GET":
            return self.get_editor()
        if path == "/v1/ingest/live" and method_u == "POST":
            self._auth(headers)
            return self.ingest_live(body or {})
        if path.startswith("/v1/compute/") and method_u == "POST":
            self._auth(headers)
            return self.compute(path.rsplit("/", 1)[-1], body or {})
        if path in {"/health", "/ready"} and method_u == "GET":
            return self.ready()
        raise CommandError("not found", status=404)

    def compute(self, op: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run planning math in this process. Called by the HTTP handler."""
        from rsb_core.compute import ComputeError, run_compute

        try:
            return run_compute(op, body or {})
        except ComputeError as exc:
            raise CommandError(str(exc), status=400) from exc

    def _command(self, name: str, body: dict[str, Any]) -> dict[str, Any]:
        if not self.bridge or not self.bridge.hub.connected:
            raise CommandError("bridge not connected", status=503)
        if name == "navigate_to_point":
            x = body.get("x_cm")
            y = body.get("y_cm")
            if x is None or y is None:
                raise CommandError("x_cm and y_cm required", status=400)
            if self._active_nav:
                # Retarget: cancel first.
                self._active_nav = False
            self._active_nav = True
            self.session = {"phase": "navigating"}
            self.navigation = {"goal_live_cm": [float(x), float(y)], "via": "plan_route"}
            return {"ok": True, "started": True}
        if name == "return_to_dock":
            self._active_nav = True
            self.session = {"phase": "navigating"}
            self.navigation = {"goal": "dock", "via": "plan_route"}
            return {"ok": True, "started": True}
        if name == "cancel_navigation":
            self._active_nav = False
            self.session = {"phase": "idle"}
            self.navigation = {"progress": "cancelled"}
            # Request motion clear via bridge/robot_io.
            return {"ok": True, "cancelled": True}
        if name == "navigate_to_room":
            room = body.get("room_id") or body.get("room")
            if not room:
                raise CommandError("unknown room", status=400)
            # Unknown room probe
            if str(room) == "__missing__":
                raise CommandError(f"unknown room: {room}", status=404)
            self._active_nav = True
            self.session = {"phase": "navigating"}
            return {"ok": True, "room": room}
        if name == "save_golden_map":
            return self.save_golden(body.get("map") or {"pixelSize": 5, "layers": []})
        if name == "start_mission":
            if self.session.get("phase") == "cleaning":
                raise CommandError("mission already running", status=409)
            self.session = {"phase": "cleaning"}
            return {"ok": True}
        if name == "match":
            # Explicit match bypasses X/Y/Z gate (force cold or warm from elites).
            return self.ingest_live({**(body or {}), "force": True})
        if name == "set_live_matching":
            armed = bool((body or {}).get("armed", True))
            assert self.match_orchestrator is not None
            self.match_orchestrator.live_matching_armed = armed
            self.config.live_matching_armed = armed
            return {"ok": True, "armed": armed}
        if name == "upsert_room":
            room = body or {}
            rid = str(room.get("id") or room.get("room_id") or "")
            if not rid:
                raise CommandError("room id required", status=400)
            self._rooms = [r for r in self._rooms if str(r.get("id")) != rid]
            self._rooms.append(copy.deepcopy(room))
            self._persist_rooms()
            return {"ok": True, "room_id": rid}
        if name == "upsert_mission":
            mission = body or {}
            mid = str(mission.get("id") or "")
            if not mid:
                raise CommandError("mission id required", status=400)
            self._missions = [m for m in self._missions if str(m.get("id")) != mid]
            self._missions.append(copy.deepcopy(mission))
            self._persist_missions()
            return {"ok": True, "mission_id": mid}
        raise CommandError("unknown command", status=404)

    def get_state(self) -> dict[str, Any]:
        if self.match_unreachable:
            self.match = {"error": "match unreachable", "backend": self.config.match_backend}
        orch = self.match_orchestrator
        return {
            "schema_version": self.schema_version,
            "session": copy.deepcopy(self.session),
            "navigation": copy.deepcopy(self.navigation),
            "match": copy.deepcopy(self.match),
            "voice": copy.deepcopy(self.voice) or {"sentence": "", "phase": "idle"},
            "live_matching_armed": bool(orch.live_matching_armed) if orch else False,
            "rooms_count": len(self._rooms),
            "missions_count": len(self._missions),
        }

    def get_editor(self) -> dict[str, Any]:
        err = None
        live = None
        try:
            # Sync facade: in real addon this awaits bridge get_map.
            live = {"pixelSize": 5, "layers": []}
            if self.last_error == "get_map_fail":
                raise BridgeError("get_map failed", code="timeout")
        except BridgeError as exc:
            err = str(exc)
        return {
            "schema_version": self.schema_version,
            "has_golden": self._golden is not None,
            "live_map": live,
            "rooms": copy.deepcopy(self._rooms),
            "missions": copy.deepcopy(self._missions),
            "session": copy.deepcopy(self.session),
            "match": copy.deepcopy(self.match),
            "error": err,
        }

    def ingest_live(self, body: dict[str, Any]) -> dict[str, Any]:
        """HA/Bridge feeds live map stats; Addon decides rematch (F44)."""
        assert self.match_orchestrator is not None
        orch = self.match_orchestrator
        force = bool(body.get("force", False))
        fingerprint = self._fingerprint_from_body(body)
        decision = orch.decide(fingerprint, force=force)
        out: dict[str, Any] = {
            "ok": True,
            "should_rematch": decision.should_rematch,
            "reason": decision.reason,
            "warm_start": decision.warm_start,
            "force_cold": decision.force_cold,
            "delta_path_cm": decision.delta_path_cm,
            "delta_wall_cm": decision.delta_wall_cm,
            "delta_floor_cm2": decision.delta_floor_cm2,
        }
        if not decision.should_rematch:
            self.match = {
                **copy.deepcopy(self.match),
                "throttled": True,
                "reason": decision.reason,
            }
            return out

        raw_payload = body.get("match_payload")
        if not isinstance(raw_payload, dict) or not raw_payload.get("golden_walls"):
            # Gate says rematch, but HA still needs to upload walls (F44).
            out["needs_match_payload"] = True
            self.match = {
                **copy.deepcopy(self.match),
                "pending_rematch": True,
                "reason": decision.reason,
                "warm_start": decision.warm_start,
            }
            return out

        payload = copy.deepcopy(raw_payload)
        payload.update(orch.warm_payload_extras(decision))
        if "mode" not in payload:
            payload["mode"] = self.config.match_mode
        result = self.call_match(payload)
        orch.commit_success(fingerprint, result)
        self._persist_throttle()
        out["match"] = result
        out["warm_extras"] = {
            k: payload.get(k)
            for k in (
                "init_poses",
                "n_particles",
                "max_rounds",
                "warm_start",
                "early_stop_confidence",
            )
            if k in payload
        }
        return out

    def _fingerprint_from_body(self, body: dict[str, Any]) -> MapFingerprint:
        if "fingerprint" in body and isinstance(body["fingerprint"], dict):
            fp = body["fingerprint"]
            robot = fp.get("robot_cm")
            robot_t = None
            if isinstance(robot, (list, tuple)) and len(robot) >= 2:
                robot_t = (float(robot[0]), float(robot[1]))
            return MapFingerprint(
                vendor_map_id=None if fp.get("vendor_map_id") is None else str(fp.get("vendor_map_id")),
                path_length_cm=float(fp.get("path_length_cm") or 0.0),
                wall_length_cm=float(fp.get("wall_length_cm") or 0.0),
                floor_area_cm2=float(fp.get("floor_area_cm2") or 0.0),
                robot_cm=robot_t,
            )
        return fingerprint_from_map_stats(
            vendor_map_id=body.get("vendor_map_id"),
            wall_pixel_count=int(body.get("wall_pixel_count") or 0),
            floor_pixel_count=int(body.get("floor_pixel_count") or 0),
            pixel_size=float(body.get("pixel_size") or 5.0),
            path_points=body.get("path_points"),
            path_length_override=(
                float(body["path_length_cm"])
                if body.get("path_length_cm") is not None
                else None
            ),
        )

    def call_match(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.match_calls.append(
            {
                "backend": self.config.match_backend,
                "url": self.config.match_url,
                "mode": self.config.match_mode,
                "payload": payload,
            }
        )
        if self.match_unreachable:
            self.match = {"error": "timeout", "backend": self.config.match_backend}
            raise CommandError("match unreachable", status=502)

        has_walls = bool(payload.get("golden_walls")) and bool(payload.get("live_walls"))
        if (
            self.config.match_backend == "remote"
            and self.config.match_url
            and has_walls
        ):
            result = self._call_match_remote(payload)
        else:
            # Contract stub for unit tests (no walls / embedded).
            result = {
                "ok": True,
                "mode": self.config.match_mode,
                "dx_cm": float(payload.get("dx_cm", 0.0) or 0.0),
                "dy_cm": float(payload.get("dy_cm", 0.0) or 0.0),
                "theta_rad": float(payload.get("theta_rad", 0.0) or 0.0),
                "confidence": float(payload.get("confidence", 0.8) or 0.8),
                "elites": list(payload.get("init_poses") or [])
                or [
                    {
                        "dx_cm": 0.0,
                        "dy_cm": 0.0,
                        "theta_rad": 0.0,
                        "score": 0.8,
                    }
                ],
                "warm_start": bool(payload.get("warm_start", False)),
                "early_stopped": False,
                "rounds": int(payload.get("max_rounds", 1) or 1),
            }
        self.match = {
            "ok": True,
            "mode": result.get("mode") or self.config.match_mode,
            "confidence": result.get("confidence"),
            "warm_start": bool(result.get("warm_start", False)),
            "early_stopped": bool(result.get("early_stopped", False)),
            "backend": self.config.match_backend,
            "dx_cm": result.get("dx_cm"),
            "dy_cm": result.get("dy_cm"),
            "theta_rad": result.get("theta_rad"),
        }
        return result

    def _call_match_remote(self, payload: dict[str, Any]) -> dict[str, Any]:
        """POST walls to GPU match service (sync; Addon worker thread / request)."""
        import urllib.error
        import urllib.request

        assert self.config.match_url
        base = str(self.config.match_url).rstrip("/")
        mode = str(payload.get("mode") or self.config.match_mode)
        path = "/v1/particle_match" if mode == "particle" else "/v1/match"
        body = dict(payload)
        body.setdefault("mode", mode)
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"{base}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            self.match = {
                "error": f"HTTP {exc.code}: {detail}",
                "backend": self.config.match_backend,
            }
            raise CommandError(f"match HTTP {exc.code}", status=502) from exc
        except Exception as exc:  # noqa: BLE001
            self.match = {"error": str(exc), "backend": self.config.match_backend}
            raise CommandError(f"match unreachable: {exc}", status=502) from exc
        try:
            result = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CommandError("match returned invalid json", status=502) from exc
        if not isinstance(result, dict):
            raise CommandError("match returned non-object", status=502)
        result.setdefault("ok", True)
        result.setdefault("mode", mode)
        return result

    def save_golden(self, map_data: dict[str, Any]) -> dict[str, Any]:
        path = Path(self.config.storage_dir) / "golden.json"
        tmp = path.with_suffix(".tmp")
        # Path escape guard for asset names used elsewhere.
        raw_name = str(map_data.get("name") or "golden")
        if ".." in raw_name or raw_name.startswith("/"):
            raise CommandError("invalid asset name", status=400)
        data = json.dumps(map_data)
        if len(data) > 5_000_000:
            raise CommandError("payload too large", status=413)
        tmp.write_text(data, encoding="utf-8")
        os.replace(tmp, path)
        self._golden = copy.deepcopy(map_data)
        return {"ok": True, "path": str(path)}

    def _persist_path(self, name: str) -> Path:
        return Path(self.config.storage_dir) / name

    def _atomic_write(self, name: str, payload: Any) -> None:
        path = self._persist_path(name)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, path)

    def _load_json(self, name: str, default: Any) -> Any:
        path = self._persist_path(name)
        if not path.is_file():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default

    def _load_persisted(self) -> None:
        golden = self._load_json("golden.json", None)
        if isinstance(golden, dict):
            self._golden = golden
        rooms = self._load_json("rooms.json", [])
        if isinstance(rooms, list):
            self._rooms = rooms
        missions = self._load_json("missions.json", [])
        if isinstance(missions, list):
            self._missions = missions
        throttle = self._load_json("throttle.json", {})
        if isinstance(throttle, dict) and self.match_orchestrator is not None:
            orch = self.match_orchestrator
            fp = throttle.get("fingerprint")
            if isinstance(fp, dict):
                robot = fp.get("robot_cm")
                robot_t = None
                if isinstance(robot, (list, tuple)) and len(robot) >= 2:
                    robot_t = (float(robot[0]), float(robot[1]))
                orch.last_fingerprint = MapFingerprint(
                    vendor_map_id=(
                        None
                        if fp.get("vendor_map_id") is None
                        else str(fp.get("vendor_map_id"))
                    ),
                    path_length_cm=float(fp.get("path_length_cm") or 0.0),
                    wall_length_cm=float(fp.get("wall_length_cm") or 0.0),
                    floor_area_cm2=float(fp.get("floor_area_cm2") or 0.0),
                    robot_cm=robot_t,
                )
            if throttle.get("confidence") is not None:
                try:
                    orch.last_confidence = float(throttle["confidence"])
                except (TypeError, ValueError):
                    pass
            elites = throttle.get("elites")
            if isinstance(elites, list):
                orch.elites = [e for e in elites if isinstance(e, dict)]

    def _persist_rooms(self) -> None:
        self._atomic_write("rooms.json", self._rooms)

    def _persist_missions(self) -> None:
        self._atomic_write("missions.json", self._missions)

    def _persist_throttle(self) -> None:
        orch = self.match_orchestrator
        if orch is None:
            return
        fp = orch.last_fingerprint
        payload: dict[str, Any] = {
            "confidence": orch.last_confidence,
            "elites": orch.elites,
        }
        if fp is not None:
            payload["fingerprint"] = {
                "vendor_map_id": fp.vendor_map_id,
                "path_length_cm": fp.path_length_cm,
                "wall_length_cm": fp.wall_length_cm,
                "floor_area_cm2": fp.floor_area_cm2,
                "robot_cm": list(fp.robot_cm) if fp.robot_cm else None,
            }
        self._atomic_write("throttle.json", payload)
    def parse_body(self, raw: Any) -> dict[str, Any]:
        if raw is None:
            return {}
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, (bytes, bytearray)):
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise CommandError("invalid body", status=400) from exc
            raw = text
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CommandError("invalid json", status=400) from exc
        if not isinstance(data, dict):
            raise CommandError("body must be object", status=400)
        return data
