"""Constants for RobotsSecondBrain."""

from __future__ import annotations

DOMAIN = "robots_second_brain"
DEFAULT_NAME = "RobotsSecondBrain"

CONF_VACUUM_ENTITY = "vacuum_entity"
CONF_VALETUDO_HOST = "valetudo_host"
CONF_VALETUDO_USERNAME = "valetudo_username"
CONF_VALETUDO_PASSWORD = "valetudo_password"
CONF_MIN_CONFIDENCE_POST = "min_confidence_post"
CONF_MIN_CONFIDENCE_EARLY = "min_confidence_early"
CONF_ENABLE_EARLY_MATCH = "enable_early_match"
CONF_GPU_MATCH_URL = "gpu_match_url"  # deprecated; matching runs in the brain
CONF_GPU_MATCH_MODE = "gpu_match_mode"
# Brain container is mandatory (Docker). HA does not embed the matcher.
CONF_ADDON_URL = "addon_url"  # brain base URL (https://…)
CONF_ADDON_TOKEN = "addon_token"
CONF_BRIDGE_TOKEN = "bridge_token"
CONF_BRAIN_VERIFY_SSL = "brain_verify_ssl"
DEFAULT_ADDON_URL = "https://127.0.0.1:8443"
DEFAULT_BRAIN_VERIFY_SSL = True

DEFAULT_USERNAME = "valetudo"
# Gate for overlay / approach / clean / ensure_match (user: 60% is enough).
DEFAULT_MIN_CONFIDENCE_POST = 0.60
DEFAULT_MIN_CONFIDENCE_EARLY = 0.85
DEFAULT_ENABLE_EARLY_MATCH = True
# Deprecated: HA no longer calls a separate GPU match URL.
DEFAULT_GPU_MATCH_URL = ""
# "particle" = F27 filter (φ piled on 0/90/180/270); "grid" = F26 cardinal+fine sweep.
DEFAULT_GPU_MATCH_MODE = "particle"
# Prod particle defaults (synthetic partial + full map: σ=1.0, N=800 → ~3 s).
DEFAULT_PARTICLE_N_PARTICLES = 800
DEFAULT_PARTICLE_N_MIN = 50
DEFAULT_PARTICLE_MAX_ROUNDS = 25
DEFAULT_LF_SIGMA_PX = 1.0
DEFAULT_PARTICLE_SCORE_MODE = "likelihood"
# Live map must be "big enough" before live→golden confidence may unlock Overlay.
MIN_LIVE_EXTENT_CM = 500.0  # 5 m × 5 m bounding box
MIN_LIVE_WALL_LENGTH_CM = 1200.0  # ≥ 12 m of wall pixels
# Wait for an in-flight match before starting another; then give up (no infinite wait).
MATCH_LOCK_WAIT_S = 20.0
# Per-job GPU HTTP budget (expected ~4–5 s; headroom for load / refine).
GPU_PARTICLE_TIMEOUT_S = 30.0
GPU_EDITOR_LIGHT_TIMEOUT_S = 25.0
GPU_GRID_TIMEOUT_S = 60.0
# Dashboard helper that enables editor auto-rematch on live-map nonce change.
# Default off when the helper is missing — same pattern as Zonen-Debug.
DEFAULT_LIVE_MATCH_ENTITY = "input_boolean.robotssecondbrain_live_matching"
# Legacy hard default when the helper entity does not exist yet.
EDITOR_AUTO_REMATCH = False

STORAGE_VERSION = 2
STORAGE_KEY = DOMAIN

# Fleet / missions (singleton store under hass.data)
DATA_MISSIONS = f"{DOMAIN}_missions"
MISSION_STORAGE_VERSION = 1
MISSION_STORAGE_KEY = f"{DOMAIN}.missions"
MISSION_HISTORY_LIMIT = 100
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

SERVICE_UPSERT_MISSION = "upsert_mission"
SERVICE_DELETE_MISSION = "delete_mission"
SERVICE_START_MISSION = "start_mission"
SERVICE_CANCEL_MISSION = "cancel_mission"

SUCTION_LEVELS = ("min", "low", "medium", "high", "max")

ATTR_CONFIDENCE = "confidence"
ATTR_DX_CM = "dx_cm"
ATTR_DY_CM = "dy_cm"
ATTR_THETA_DEG = "theta_deg"
ATTR_HAS_GOLDEN = "has_golden_map"
ATTR_HAS_PREVIOUS_GOLDEN = "has_previous_golden"
ATTR_PREVIOUS_GOLDEN_STASHED_AT = "previous_golden_stashed_at"
ATTR_GOLDEN_UPDATED_AT = "golden_updated_at"
ATTR_ZONE_COUNT = "zone_count"
ATTR_ROOM_COUNT = "room_count"
ATTR_SESSION_PHASE = "session_phase"

SERVICE_SAVE_GOLDEN_MAP = "save_golden_map"
SERVICE_REVERT_GOLDEN_MAP = "revert_golden_map"
SERVICE_MATCH = "match"
SERVICE_CLEAN_ZONES = "clean_zones"
SERVICE_CLEAN_ROOMS = "clean_rooms"
SERVICE_SET_ZONES = "set_zones"
SERVICE_SET_ROOMS = "set_rooms"
SERVICE_UPSERT_ROOM = "upsert_room"
SERVICE_RENAME_ROOM = "rename_room"
SERVICE_REMOVE_ROOM = "remove_room"
SERVICE_START_POST_MAP_WORKFLOW = "start_post_map_workflow"
SERVICE_NAVIGATE_TO_ROOM = "navigate_to_room"
SERVICE_NAVIGATE_TO_POINT = "navigate_to_point"
SERVICE_CANCEL_NAVIGATION = "cancel_navigation"
SERVICE_SCAN_UNTIL_MATCHABLE = "scan_until_matchable"
SERVICE_RETURN_TO_DOCK = "return_to_dock"
SERVICE_PAUSE_ACTION = "pause_action"
SERVICE_RESUME_ACTION = "resume_action"

ATTR_NAVIGATION = "navigation"
ATTR_SCAN = "scan"
ATTR_VOICE_STATUS = "voice_status"

# Session-FSM phases are the only workflow vocabulary (see session_fsm.ASSET_PHASES).
# Legacy WORKFLOW_* names removed — callers use session.phase / session_view.

# Target length between GoTo waypoints on a clear stretch (F16).
DEFAULT_GOTO_SPACING_CM = 120.0
# Never emit consecutive intermediate waypoints closer than this when floor allows.
DEFAULT_GOTO_MIN_SPACING_CM = 70.0
# Collapse near-collinear A* stairs if the straight chord stays on floor.
DEFAULT_PATH_SIMPLIFY_EPSILON_CM = 10.0
DEFAULT_GOTO_ARRIVAL_CM = 45.0
# Room approach: geometric/walkable room centre; arrived within this radius, then zones.
DEFAULT_ROOM_CENTER_ARRIVAL_CM = 150.0
# Back-compat alias (older katalog / callers).
DEFAULT_ZONE_CENTER_ARRIVAL_CM = DEFAULT_ROOM_CENTER_ARRIVAL_CM
# Valetudo ZoneCleaningCapability zoneCount.max on this fleet (Mi V1 / 2026.10).
DEFAULT_ZONE_CLEAN_BATCH_SIZE = 5
# F17 rolling carrot: prefer first/live target at least this far from the robot.
DEFAULT_ROLLING_MIN_LEAD_CM = 200.0
# When the robot is this close to the current carrot, push the next target
# (lookahead from the current carrot so Valetudo rarely idles on intermediates).
DEFAULT_ROLLING_ADVANCE_WITHIN_CM = 220.0
# Only issue a new GoTo if the carrot moved at least this far along the route.
DEFAULT_ROLLING_RETARGET_MIN_CM = 40.0
# Poll / settle for rolling GoTo (settle 0 = issue next carrot without pause).
DEFAULT_GOTO_POLL_SECONDS = 1.0
DEFAULT_GOTO_SETTLE_SECONDS = 0.0
# Half of a typical ~30 cm robovac diameter — planning keeps this clearance to walls.
DEFAULT_ROBOT_RADIUS_CM = 15.0
DEFAULT_NAVIGATE_BEFORE_CLEAN = True
# Minimum old→new golden match confidence required to commit a golden update.
DEFAULT_MIN_CONFIDENCE_GOLDEN_UPDATE = 0.75
# F11: GoTo freepace scan until live↔golden is good enough (hard cap 10 minutes).
DEFAULT_SCAN_MAX_SECONDS = 600.0
# F38: arrival radius when navigating to the charger as GoTo fallback.
DEFAULT_DOCK_ACCEPT_NEAR_CM = 100.0
# When the live map shows the dock and the robot is within this distance,
# hand off to Valetudo's native ``home`` (firmware docking) instead of more GoTo.
DEFAULT_DOCK_HANDOFF_CM = 200.0
# Search ring around the dock while waiting for Valetudo to see the charger.
DEFAULT_DOCK_SEARCH_OFFSET_CM = 40.0
DEFAULT_DOCK_SEARCH_SNAP_CM = 15.0
# Only snap a dock goal onto live floor if the snap moves it by at most this
# (otherwise a partial live map after reset would pull the dock to the frontier).
DEFAULT_DOCK_SNAP_MAX_CM = 40.0
# Spoken floor label for the voice_status sensor (Assist / TTS).
DEFAULT_FLOOR_HINT = "floor"
# F39: replan when live↔golden match drifts beyond these deltas.
# ~1 robot diameter in XY; ~4° is ~35 cm lateral error at 5 m corridor length.
DEFAULT_REROUTE_TRANSFORM_XY_CM = 30.0
DEFAULT_REROUTE_TRANSFORM_THETA_DEG = 4.0
# F46 golden-probe door: staging before live wall, push target past it.
DEFAULT_PROBE_APPROACH_STANDOFF_CM = 25.0
DEFAULT_PROBE_BEYOND_CM = 45.0
DEFAULT_PROBE_PUSH_MAX = 2
DEFAULT_PROBE_PUSH_TIMEOUT_S = 60.0
# After a push GoTo, wait at least this long before treating idle/paused as
# onboard "can't reach" (V1 often sits paused for a few seconds before moving).
DEFAULT_PROBE_ONBOARD_SETTLE_S = 15.0
# F47: session integrity after a manual relocate (carried while map stayed).
DEFAULT_SESSION_DOCKED_AWAY_CM = 80.0
DEFAULT_SESSION_DOCK_DISAGREE_CM = 150.0
