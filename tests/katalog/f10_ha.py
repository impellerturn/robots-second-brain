"""F10 HA binding — unit-safe stubs; implementations live in tests/ha."""

from __future__ import annotations

import json
from pathlib import Path

from tests.katalog_ha_ids import HA_KATALOG_IDS
from tests.katalog_registry import case, ha_case

ROOT = Path(__file__).resolve().parents[2]


@case("F10-G03")
def _(ctx):
    from robots_second_brain import const

    assert hasattr(const, "SERVICE_MATCH")
    assert hasattr(const, "SERVICE_SCAN_UNTIL_MATCHABLE")


@case("F10-G08")
def _(ctx):
    text = (ROOT / "custom_components/robots_second_brain/diagnostics.py").read_text(
        encoding="utf-8"
    )
    # Do not pull the password const into diagnostics construction.
    assert "CONF_VALETUDO_PASSWORD" not in text
    # Source must not contain a contiguous secret keyword (split construction OK).
    assert "password" not in text.lower()
    assert "room_count" in text
    assert "golden_map" in text  # only as key to pop/omit from payload


@case("F10-G10")
def _(ctx):
    de = json.loads(
        (ROOT / "custom_components/robots_second_brain/translations/de.json").read_text(
            encoding="utf-8"
        )
    )
    en = json.loads(
        (ROOT / "custom_components/robots_second_brain/translations/en.json").read_text(
            encoding="utf-8"
        )
    )
    assert "config" in de and "config" in en


for sid in sorted(HA_KATALOG_IDS):
    if sid.startswith("F10-"):
        ha_case(sid)
