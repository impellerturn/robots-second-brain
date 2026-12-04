"""F44 — Live-Match-Throttle / Warm-Start (Addon brain)."""

from __future__ import annotations

from pathlib import Path

from rsb_core.match_throttle import (
    DEFAULT_EARLY_STOP_CONFIDENCE,
    DEFAULT_TRIGGER_FLOOR_CM2,
    DEFAULT_TRIGGER_PATH_CM,
    DEFAULT_TRIGGER_WALL_CM,
    DEFAULT_WARM_MAX_ROUNDS,
    DEFAULT_WARM_N_PARTICLES,
    MapFingerprint,
    MatchOrchestrator,
    RematchDecision,
    ThrottleThresholds,
    elites_from_match_result,
    fingerprint_from_map_stats,
    path_length_cm,
    should_rematch,
)
from tests.katalog_registry import REGISTRY, case

ROOT = Path(__file__).resolve().parents[2]


def _fp(
    *,
    vendor: str | None = "1",
    path: float = 0.0,
    wall: float = 1000.0,
    floor: float = 50000.0,
    robot: tuple[float, float] | None = (0.0, 0.0),
) -> MapFingerprint:
    return MapFingerprint(vendor, path, wall, floor, robot)


@case("F44-G01")
def _(ctx):
    assert path_length_cm([0, 0, 100, 0, 100, 50]) == 150.0


@case("F44-G02")
def _(ctx):
    fp = fingerprint_from_map_stats(
        vendor_map_id="9",
        wall_pixel_count=40,
        floor_pixel_count=100,
        pixel_size=5.0,
        path_points=[[0, 0], [30, 0]],
    )
    assert fp.wall_length_cm == 200.0
    assert fp.floor_area_cm2 == 2500.0
    assert fp.path_length_cm == 30.0


@case("F44-G03")
def _(ctx):
    prev = _fp(path=0.0)
    cur = _fp(path=DEFAULT_TRIGGER_PATH_CM)
    d = should_rematch(cur, prev, has_elites=True, last_confidence=0.8)
    assert d.should_rematch is True
    assert d.warm_start is True
    assert "path" in d.reason


@case("F44-G04")
def _(ctx):
    prev = _fp(wall=100.0)
    cur = _fp(wall=100.0 + DEFAULT_TRIGGER_WALL_CM)
    d = should_rematch(cur, prev)
    assert d.should_rematch and "walls" in d.reason


@case("F44-G05")
def _(ctx):
    prev = _fp(floor=1000.0)
    cur = _fp(floor=1000.0 + DEFAULT_TRIGGER_FLOOR_CM2)
    d = should_rematch(cur, prev)
    assert d.should_rematch and "floor" in d.reason


@case("F44-G06")
def _(ctx):
    orch = MatchOrchestrator()
    orch.elites = [{"dx_cm": 1.0, "dy_cm": 2.0, "theta_rad": 0.1, "score": 0.9}]
    orch.last_confidence = 0.85
    orch.last_fingerprint = _fp(path=0.0)
    dec = orch.decide(_fp(path=200.0))
    extra = orch.warm_payload_extras(dec)
    assert extra["warm_start"] is True
    assert extra["n_particles"] == DEFAULT_WARM_N_PARTICLES
    assert extra["max_rounds"] == DEFAULT_WARM_MAX_ROUNDS
    assert len(extra["init_poses"]) == 1


@case("F44-G07")
def _(ctx):
    elites = elites_from_match_result(
        {
            "elites": [
                {"dx_cm": 1, "dy_cm": 2, "theta_rad": 0.0, "score": 0.8},
                {"dx_cm": 3, "dy_cm": 4, "theta_rad": 1.0, "score": 0.7},
            ],
            "dx_cm": 9,
            "dy_cm": 9,
            "theta_rad": 0,
            "confidence": 0.5,
        }
    )
    assert len(elites) == 2
    assert elites[0]["dx_cm"] == 1.0


@case("F44-G08")
def _(ctx):
    orch = MatchOrchestrator()
    fp = _fp(path=10.0)
    orch.commit_success(
        fp,
        {
            "dx_cm": 5.0,
            "dy_cm": 6.0,
            "theta_rad": 0.2,
            "confidence": 0.77,
            "elites": [{"dx_cm": 5.0, "dy_cm": 6.0, "theta_rad": 0.2, "score": 0.9}],
        },
    )
    assert orch.last_fingerprint == fp
    assert orch.last_confidence == 0.77
    assert orch.elites[0]["dx_cm"] == 5.0


@case("F44-G09")
def _(ctx):
    assert DEFAULT_EARLY_STOP_CONFIDENCE == 0.75
    assert DEFAULT_TRIGGER_PATH_CM == 150.0
    assert DEFAULT_TRIGGER_WALL_CM == 200.0
    assert DEFAULT_TRIGGER_FLOOR_CM2 == 10000.0


@case("F44-G10")
def _(ctx):
    # Addon owns throttle; HA const must not reintroduce brain_mode.
    const = (ROOT / "custom_components/robots_second_brain/const.py").read_text(
        encoding="utf-8"
    )
    assert "CONF_BRAIN_MODE" not in const
    assert "brain_mode" not in const
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "Kein `brain_mode`" in agents or "kein `brain_mode`" in agents.lower() or "Kein `brain_mode`" in agents


@case("F44-S01")
def _(ctx):
    prev = _fp(path=0.0)
    cur = _fp(path=DEFAULT_TRIGGER_PATH_CM - 1.0)
    d = should_rematch(cur, prev)
    assert d.should_rematch is False
    assert d.reason == "below_thresholds"


@case("F44-S02")
def _(ctx):
    d = should_rematch(_fp(), None)
    assert d.should_rematch is True
    assert d.force_cold is True


@case("F44-S03")
def _(ctx):
    prev = _fp(vendor="a")
    cur = _fp(vendor="b", path=0.0)
    d = should_rematch(cur, prev)
    assert d.reason == "map_reset"
    assert d.force_cold is True


@case("F44-S04")
def _(ctx):
    d = should_rematch(_fp(path=999), _fp(), live_matching_armed=False)
    assert d.should_rematch is False
    assert d.reason == "live_matching_off"


@case("F44-S05")
def _(ctx):
    d = should_rematch(_fp(), _fp(), force=True)
    assert d.should_rematch and d.reason == "forced"


@case("F44-S06")
def _(ctx):
    prev = _fp(path=0)
    cur = _fp(path=200)
    d = should_rematch(cur, prev, has_elites=False, last_confidence=0.9)
    assert d.warm_start is False


@case("F44-S07")
def _(ctx):
    prev = _fp(path=0)
    cur = _fp(path=200)
    d = should_rematch(cur, prev, has_elites=True, last_confidence=0.2)
    assert d.warm_start is False


@case("F44-S08")
def _(ctx):
    assert path_length_cm([]) == 0.0
    assert path_length_cm([[1.0, 2.0]]) == 0.0


@case("F44-S09")
def _(ctx):
    thr = ThrottleThresholds(path_cm=10, wall_cm=10, floor_cm2=10)
    d = should_rematch(_fp(path=10), _fp(path=0), thresholds=thr)
    assert d.should_rematch is True


@case("F44-S10")
def _(ctx):
    elites = elites_from_match_result({"confidence": 0.5})
    assert elites == []


@case("F44-S11")
def _(ctx):
    elites = elites_from_match_result(
        {"dx_cm": 1.0, "dy_cm": 2.0, "theta_rad": 0.3, "confidence": 0.66}
    )
    assert len(elites) == 1


@case("F44-S12")
def _(ctx):
    orch = MatchOrchestrator()
    dec = RematchDecision(False, "below_thresholds", False, False, 0, 0, 0)
    assert orch.warm_payload_extras(dec) == {}


@case("F44-S13")
def _(ctx):
    prev = _fp(path=0, wall=0, floor=0)
    cur = _fp(path=200, wall=300, floor=20000)
    d = should_rematch(cur, prev, has_elites=True, last_confidence=0.9)
    assert set(d.reason.split("+")) == {"path", "walls", "floor"}


@case("F44-S14")
def _(ctx):
    fp = fingerprint_from_map_stats(
        vendor_map_id=None,
        wall_pixel_count=0,
        floor_pixel_count=0,
        pixel_size=5.0,
        path_length_override=12.5,
    )
    assert fp.path_length_cm == 12.5
    assert fp.wall_length_cm == 0.0


@case("F44-S15")
def _(ctx):
    # Particle module must advertise init_poses / elites (GPU warm API).
    particle = (ROOT / "gpu_match_service/particle.py").read_text(encoding="utf-8")
    assert "init_poses" in particle
    assert "elites" in particle
    assert "early_stop_confidence" in particle or "early_stopped" in particle


@case("F44-S16")
def _(ctx):
    ha_proxy = (ROOT / "rsb_core/ha_proxy.py").read_text(encoding="utf-8")
    assert "addon_url" in ha_proxy
    assert "brain_mode" not in ha_proxy


@case("F44-S17")
def _(ctx):
    prev = _fp(path=100)
    cur = _fp(path=100)  # no growth
    assert cur.delta_path_cm(prev) == 0.0


@case("F44-S18")
def _(ctx):
    orch = MatchOrchestrator(live_matching_armed=False)
    assert orch.decide(_fp(path=999)).should_rematch is False


@case("F44-S19")
def _(ctx):
    # Exact threshold boundary: path == 150 triggers.
    prev = _fp(path=0)
    cur = _fp(path=150.0)
    assert should_rematch(cur, prev).should_rematch is True


@case("F44-S20")
def _(ctx):
    prev = _fp(path=0)
    cur = _fp(path=149.9)
    assert should_rematch(cur, prev).should_rematch is False


@case("F44-S21")
def _(ctx):
    assert _fp(vendor="1").map_reset(_fp(vendor="1")) is False


@case("F44-S22")
def _(ctx):
    orch = MatchOrchestrator()
    orch.last_fingerprint = _fp(path=0, wall=0, floor=0)
    orch.elites = [{"dx_cm": 0, "dy_cm": 0, "theta_rad": 0, "score": 1}]
    orch.last_confidence = 0.9
    # Large wall delta → init_scores_valid false
    dec = orch.decide(_fp(path=0, wall=500, floor=0))
    extra = orch.warm_payload_extras(dec)
    assert extra.get("init_scores_valid") is False


@case("F44-S23")
def _(ctx):
    addon = (ROOT / "rsb_core/addon_api.py").read_text(encoding="utf-8")
    assert "MatchOrchestrator" in addon or "match_orchestrator" in addon or "ingest_live" in addon


@case("F44-S24")
def _(ctx):
    # Heavy match tests take the GPU URL from the environment only.
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "RSB_MATCH_URL" in agents


@case("F44-S25")
def _(ctx):
    for n in range(1, 11):
        assert f"F44-G{n:02d}" in REGISTRY
    for n in range(1, 26):
        assert f"F44-S{n:02d}" in REGISTRY
