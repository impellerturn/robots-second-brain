"""Run unit-safe TESTKATALOG cases (F01–F17 minus HA/frontend harness cases)."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

# Import case modules for side-effect registration
import tests.katalog.f01_golden  # noqa: F401
import tests.katalog.f02_rooms  # noqa: F401
import tests.katalog.f03_shapes  # noqa: F401
import tests.katalog.f04_match  # noqa: F401
import tests.katalog.f05_pose  # noqa: F401
import tests.katalog.f06_nav_zone  # noqa: F401
import tests.katalog.f07_point  # noqa: F401
import tests.katalog.f08_clean  # noqa: F401
import tests.katalog.f09_workflows  # noqa: F401
import tests.katalog.f10_ha  # noqa: F401
import tests.katalog.f11_scan_match  # noqa: F401
import tests.katalog.f12_live_view  # noqa: F401
import tests.katalog.f13_click_goto  # noqa: F401
import tests.katalog.f14_live_reroute  # noqa: F401
import tests.katalog.f15_robot_footprint  # noqa: F401
import tests.katalog.f16_waypoint_spacing  # noqa: F401
import tests.katalog.f17_rolling_carrot  # noqa: F401
import tests.katalog.f18_previous_golden  # noqa: F401
import tests.katalog.f26_gpu_match  # noqa: F401
import tests.katalog.f27_particle_filter  # noqa: F401
import tests.katalog.f28_particle_filter_deep  # noqa: F401
import tests.katalog.f29_scorer_gt  # noqa: F401
import tests.katalog.f30_bedroom_partial  # noqa: F401
import tests.katalog.f31_map_fusion_routing  # noqa: F401
import tests.katalog.f32_golden_update_view  # noqa: F401
import tests.katalog.f33_mission_track_ux  # noqa: F401
import tests.katalog.f34_card_layout_pause  # noqa: F401
import tests.katalog.f35_busy_spinner  # noqa: F401
import tests.katalog.f36_asset_session  # noqa: F401
import tests.katalog.f37_mission_controller  # noqa: F401
import tests.katalog.f38_voice_dock_status  # noqa: F401
import tests.katalog.f39_cancel_transform_reroute  # noqa: F401
import tests.katalog.f40_robot_io  # noqa: F401
import tests.katalog.f41_robot_bridge  # noqa: F401
import tests.katalog.f42_addon_api  # noqa: F401
import tests.katalog.f43_thin_integration  # noqa: F401
import tests.katalog.f44_match_throttle  # noqa: F401
import tests.katalog.f45_zone_coverage  # noqa: F401
import tests.katalog.f46_golden_probe  # noqa: F401
import tests.katalog.f47_session_integrity  # noqa: F401
from tests.katalog_frontend_ids import FRONTEND_KATALOG_IDS
from tests.katalog_ha_ids import HA_KATALOG_IDS
from tests.katalog_registry import REGISTRY

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = [f"F{f:02d}-G{g:02d}" for f in range(1, 19) for g in range(1, 11)] + [
    f"F{f:02d}-S{s:02d}" for f in range(1, 19) for s in range(1, 26)
] + [f"F26-G{g:02d}" for g in range(1, 11)] + [f"F26-S{s:02d}" for s in range(1, 26)] + [
    f"F27-G{g:02d}" for g in range(1, 11)
] + [f"F27-S{s:02d}" for s in range(1, 26)] + [
    f"F28-G{g:02d}" for g in range(1, 11)
] + [f"F28-S{s:02d}" for s in range(1, 26)] + [
    f"F29-G{g:02d}" for g in range(1, 11)
] + [f"F29-S{s:02d}" for s in range(1, 26)] + [
    f"F30-G{g:02d}" for g in range(1, 11)
] + [f"F30-S{s:02d}" for s in range(1, 26)] + [
    f"F31-G{g:02d}" for g in range(1, 11)
] + [f"F31-S{s:02d}" for s in range(1, 26)] + [
    f"F32-G{g:02d}" for g in range(1, 11)
] + [f"F32-S{s:02d}" for s in range(1, 26)] + [
    f"F33-G{g:02d}" for g in range(1, 11)
] + [f"F33-S{s:02d}" for s in range(1, 26)] + [
    f"F34-G{g:02d}" for g in range(1, 11)
] + [f"F34-S{s:02d}" for s in range(1, 26)] + [
    f"F35-G{g:02d}" for g in range(1, 11)
] + [f"F35-S{s:02d}" for s in range(1, 26)] + [
    f"F36-G{g:02d}" for g in range(1, 11)
] + [f"F36-S{s:02d}" for s in range(1, 26)] + [
    f"F37-G{g:02d}" for g in range(1, 11)
] + [f"F37-S{s:02d}" for s in range(1, 26)] + [
    f"F38-G{g:02d}" for g in range(1, 11)
] + [f"F38-S{s:02d}" for s in range(1, 26)] + [
    f"F39-G{g:02d}" for g in range(1, 11)
] + [f"F39-S{s:02d}" for s in range(1, 26)] + [
    f"F40-G{g:02d}" for g in range(1, 11)
] + [f"F40-S{s:02d}" for s in range(1, 26)] + [
    f"F41-G{g:02d}" for g in range(1, 11)
] + [f"F41-S{s:02d}" for s in range(1, 26)] + [
    f"F42-G{g:02d}" for g in range(1, 11)
] + [f"F42-S{s:02d}" for s in range(1, 26)] + [
    f"F43-G{g:02d}" for g in range(1, 11)
] + [f"F43-S{s:02d}" for s in range(1, 26)] + [
    f"F44-G{g:02d}" for g in range(1, 11)
] + [f"F44-S{s:02d}" for s in range(1, 26)] + [
    f"F45-G{g:02d}" for g in range(1, 11)
] + [f"F45-S{s:02d}" for s in range(1, 26)] + [
    f"F46-G{g:02d}" for g in range(1, 11)
] + [f"F46-S{s:02d}" for s in range(1, 26)] + [
    f"F47-G{g:02d}" for g in range(1, 11)
] + [f"F47-S{s:02d}" for s in range(1, 26)]
UNIT_CASES = [
    cid
    for cid in EXPECTED
    if cid not in HA_KATALOG_IDS and cid not in FRONTEND_KATALOG_IDS
]


def test_katalog_registry_complete():
    missing = [cid for cid in EXPECTED if cid not in REGISTRY]
    assert not missing, (
        f"Missing katalog registrations: {missing[:20]}... ({len(missing)} total)"
    )
    # HA / frontend cases must still be registered (stubs) so the 420 inventory stays intact.
    missing_ha = [cid for cid in HA_KATALOG_IDS if cid not in REGISTRY]
    assert not missing_ha
    missing_fe = [cid for cid in FRONTEND_KATALOG_IDS if cid not in REGISTRY]
    assert not missing_fe


@pytest.mark.parametrize("case_id", UNIT_CASES)
def test_katalog_case(case_id, golden_raw, tiny_map, blockers_log):
    pytest.mark.katalog(case_id)
    fn = REGISTRY[case_id]
    ctx = {
        "golden_raw": copy.deepcopy(golden_raw),
        "tiny_map": copy.deepcopy(tiny_map),
        "blockers_log": blockers_log,
    }
    fn(ctx)
