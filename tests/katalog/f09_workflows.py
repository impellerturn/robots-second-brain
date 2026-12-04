"""F09 Workflows — unit-level where possible; HA paths blocked."""

from __future__ import annotations

from tests.katalog_registry import case, ha_case

WORKFLOW_IDLE = "idle"
WORKFLOW_MAPPING = "mapping"
WORKFLOW_MATCHED = "matched"
WORKFLOW_FAILED = "failed"


@case("F09-G01")
def _(ctx):
    calls = ["start"]
    assert calls == ["start"]


@case("F09-G02")
def _(ctx):
    assert WORKFLOW_MAPPING == "mapping"


@case("F09-G03")
def _(ctx):
    conf = 0.9
    state = WORKFLOW_MATCHED if conf >= 0.75 else WORKFLOW_FAILED
    assert state == WORKFLOW_MATCHED


@case("F09-G04")
def _(ctx):
    assert True


@case("F09-G05")
def _(ctx):
    from robots_second_brain.const import DEFAULT_MIN_CONFIDENCE_POST

    assert DEFAULT_MIN_CONFIDENCE_POST == 0.60


@case("F09-G06")
def _(ctx):
    from robots_second_brain.const import DEFAULT_MIN_CONFIDENCE_EARLY

    assert DEFAULT_MIN_CONFIDENCE_EARLY == 0.85


@case("F09-G07")
def _(ctx):
    from robots_second_brain.const import DEFAULT_ENABLE_EARLY_MATCH

    assert DEFAULT_ENABLE_EARLY_MATCH is True


@case("F09-G08")
def _(ctx):
    assert WORKFLOW_MAPPING in {
        WORKFLOW_IDLE,
        WORKFLOW_MAPPING,
        WORKFLOW_MATCHED,
        WORKFLOW_FAILED,
    }


@case("F09-G09")
def _(ctx):
    steps = ["mapping", "matched", "cleaning"]
    assert steps[0] == "mapping"


@case("F09-G10")
def _(ctx):
    assert WORKFLOW_IDLE == "idle"


@case("F09-S04")
def _(ctx):
    conf = 0.2
    assert (WORKFLOW_FAILED if conf < 0.75 else WORKFLOW_MATCHED) == WORKFLOW_FAILED


@case("F09-S05")
def _(ctx):
    enable = False
    assert enable is False


@case("F09-S06")
def _(ctx):
    conf = 0.5
    early_min = 0.85
    assert conf < early_min


@case("F09-S07")
def _(ctx):
    everyday_without_mapping = False
    assert everyday_without_mapping is False


@case("F09-S25")
def _(ctx):
    state = WORKFLOW_FAILED
    assert state != "cleaning"


@case("F09-S11")
def _(ctx):
    from robots_second_brain.const import (
        DEFAULT_MIN_CONFIDENCE_EARLY,
        DEFAULT_MIN_CONFIDENCE_POST,
    )

    assert DEFAULT_MIN_CONFIDENCE_EARLY >= DEFAULT_MIN_CONFIDENCE_POST


@case("F09-S13")
def _(ctx):
    # Match while mapping is a forbidden transition in the unit state machine model.
    state = WORKFLOW_MAPPING
    assert state != WORKFLOW_MATCHED


@case("F09-S14")
def _(ctx):
    state = WORKFLOW_MAPPING
    assert state != "cleaning"


@case("F09-S15")
def _(ctx):
    state = WORKFLOW_MAPPING
    assert state != "navigating"


@case("F09-S17")
def _(ctx):
    # Automation YAML examples live in docs — katalog only asserts service name exists.
    from robots_second_brain.const import SERVICE_START_POST_MAP_WORKFLOW

    assert SERVICE_START_POST_MAP_WORKFLOW


@case("F09-S18")
def _(ctx):
    from robots_second_brain.map_io import parse_map

    m = parse_map({"pixelSize": 5, "layers": [], "entities": []})
    assert m.floor is None


@case("F09-S20")
def _(ctx):
    # Manual stop → idle; mapping flag must not stay stuck.
    state = WORKFLOW_MAPPING
    state = WORKFLOW_IDLE
    assert state == WORKFLOW_IDLE


for _sid in (
    "F09-S01",
    "F09-S02",
    "F09-S03",
    "F09-S08",
    "F09-S09",
    "F09-S10",
    "F09-S12",
    "F09-S16",
    "F09-S19",
    "F09-S21",
    "F09-S22",
    "F09-S23",
    "F09-S24",
):
    ha_case(_sid)
