"""Shared fixtures for RobotsSecondBrain katalog tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from tests.fixture_paths import fixture_dir

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_PATH = fixture_dir("full_map") / "golden_map.json"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--skip-ha",
        action="store_true",
        default=False,
        help=(
            "Skip tests marked 'ha'. Default is to abort the whole run if HA "
            "tests are collected and pytest-homeassistant is not installed."
        ),
    )


def pytest_configure(config: pytest.Config) -> None:
    # Katalog tests drive the same addon entry the container serves.
    # There is no second copy inside the integration.
    from robots_second_brain.navigation import NavigationController
    from rsb_core.compute import run_compute

    original = NavigationController.__init__

    def _with_addon(self, *args, **kwargs):
        original(self, *args, **kwargs)
        if self._brain is None:
            self._brain = run_compute

    NavigationController.__init__ = _with_addon  # type: ignore[method-assign]
    config.addinivalue_line("markers", "katalog(id): maps to TESTKATALOG.md case id")
    config.addinivalue_line(
        "markers",
        "ha: needs repo-local .venv-ha (pytest-homeassistant); "
        "abort if missing unless --skip-ha",
    )


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """With --skip-ha, do not collect tests/ha at all (no soft skip of individual cases)."""
    if not config.getoption("--skip-ha", default=False):
        return None
    try:
        path = collection_path.resolve()
    except OSError:
        return None
    ha_root = (ROOT / "tests" / "ha").resolve()
    if path == ha_root or ha_root in path.parents or path.parent == ha_root:
        return True
    return None


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Default: HA tests present ⇒ pytest-homeassistant required, else abort."""
    if config.getoption("--skip-ha"):
        return
    ha_items = [item for item in items if item.get_closest_marker("ha")]
    if not ha_items:
        return
    try:
        import pytest_homeassistant  # noqa: F401
    except ImportError:
        pytest.exit(
            "HA tests are collected but pytest-homeassistant is not installed.\n"
            "Bootstrap the repo-local env:\n"
            "  ./scripts/bootstrap_ha_test_venv.sh\n"
            "  ./scripts/run_ha_tests.sh\n"
            "Or pass --skip-ha to omit HA tests explicitly "
            "(e.g. ./scripts/run_unit_tests.sh).",
            returncode=2,
        )


@pytest.fixture(scope="session")
def golden_raw() -> dict:
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def golden_map(golden_raw):
    from robots_second_brain.map_io import parse_map

    return parse_map(copy.deepcopy(golden_raw))


def shift_map(raw: dict, dx_px: int = 0, dy_px: int = 0) -> dict:
    """Shift layer pixels and entity cm points.

    Synthetic fixtures store ``pixels`` (x,y pairs). Older samples use
    ``compressedPixels`` (x, y, run). Both must move, or the charger shifts
    while the walls stay put and match tests chase a false pose.
    """
    data = copy.deepcopy(raw)
    ps = int(data.get("pixelSize") or 5)
    for layer in data.get("layers") or []:
        cp = layer.get("compressedPixels")
        if cp:
            out = []
            for i in range(0, len(cp), 3):
                out.extend([cp[i] + dx_px, cp[i + 1] + dy_px, cp[i + 2]])
            layer["compressedPixels"] = out
        pix = layer.get("pixels")
        if pix:
            out = []
            for i in range(0, len(pix), 2):
                out.extend([int(pix[i]) + dx_px, int(pix[i + 1]) + dy_px])
            layer["pixels"] = out
    for entity in data.get("entities") or []:
        pts = entity.get("points") or []
        if len(pts) >= 2:
            entity["points"] = [pts[0] + dx_px * ps, pts[1] + dy_px * ps, *pts[2:]]
    return data


@pytest.fixture
def shifted_golden(golden_raw):
    return shift_map(golden_raw, dx_px=4, dy_px=0)


@pytest.fixture
def tiny_map() -> dict:
    return {
        "__class": "ValetudoMap",
        "metaData": {},
        "size": {"x": 5120, "y": 5120},
        "pixelSize": 5,
        "layers": [
            {
                "type": "floor",
                "compressedPixels": [10, 10, 2],
                "dimensions": {"pixelCount": 2},
                "metaData": {"area": 50},
            }
        ],
        "entities": [],
    }


@pytest.fixture
def sample_room():
    from robots_second_brain.zones import Room

    return Room(
        name="buero",
        label="Office",
        polygon_cm=[[1800, 2100], [2100, 2100], [2100, 2400], [1800, 2400]],
    )


@pytest.fixture
def identity_transform():
    from robots_second_brain.transform import MapTransform

    return MapTransform(0.0, 0.0, 0.0, 1.0)


@pytest.fixture
def fake_store():
    from tests.fakes import FakeStore

    return FakeStore()


@pytest.fixture
def fake_api(golden_raw):
    from tests.fakes import FakeValetudoApi

    api = FakeValetudoApi(copy.deepcopy(golden_raw))
    # robot near charger on golden sample
    api.robot_cm = (2547.0, 2563.0)
    return api


@pytest.fixture
def blockers_log(tmp_path_factory):
    """Append-only blocker log path used by skip helpers."""
    path = ROOT / "tests" / "BLOCKERS.md"
    return path


def record_blocker(blockers_log: Path, case_id: str, reason: str) -> None:
    line = f"- `{case_id}`: {reason}\n"
    if blockers_log.exists():
        text = blockers_log.read_text(encoding="utf-8")
        if case_id in text:
            return
    else:
        text = (
            "# Testkatalog Blockers\n\n"
            "Hard blockers found while implementing katalog automation. "
            "Cases below are skipped until unblocked.\n\n"
        )
    blockers_log.write_text(text + line, encoding="utf-8")


def katalog_skip(blockers_log: Path, case_id: str, reason: str):
    record_blocker(blockers_log, case_id, reason)
    pytest.skip(f"BLOCKER {case_id}: {reason}")
