"""Katalog case IDs that require the Home Assistant harness (tests/ha).

With ``--skip-ha`` these IDs are omitted from the unit katalog run (explicit flag).
Without that flag they must run under ``.venv-ha`` via ``tests/ha/test_katalog_ha.py``.
"""

from __future__ import annotations

# Cases previously blocked solely for missing HA harness — now wired in tests/ha.
HA_KATALOG_IDS: frozenset[str] = frozenset(
    {
        # F01
        "F01-S11",
        "F01-S12",
        "F01-S19",
        "F01-S20",
        "F01-S21",
        "F01-S23",
        "F01-S24",
        # F02
        "F02-S13",
        "F02-S14",
        "F02-S23",
        # F04
        "F04-S14",
        "F04-S15",
        "F04-S16",
        "F04-S17",
        "F04-S18",
        "F04-S23",
        "F04-S24",
        "F04-S25",
        # F05
        "F05-S13",
        "F05-S14",
        # F06
        "F06-S15",
        "F06-S16",
        "F06-S17",
        "F06-S18",
        # F07
        "F07-S13",
        "F07-S25",
        # F08
        "F08-S08",
        "F08-S09",
        "F08-S12",
        "F08-S13",
        "F08-S18",
        "F08-S21",
        "F08-S22",
        "F08-S25",
        # F09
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
        # F10 (all remaining G/S that were harness-only)
        "F10-G01",
        "F10-G02",
        "F10-G04",
        "F10-G05",
        "F10-G06",
        "F10-G07",
        "F10-G09",
        *[f"F10-S{i:02d}" for i in range(1, 26)],
        # F11
        "F11-G09",
        "F11-S10",
        "F11-S16",
        "F11-S21",
        "F11-S22",
        # F18 previous golden / revert
        "F18-S11",
        "F18-S18",
        "F18-S19",
        "F18-S20",
        # F26 GPU match (HA client / network fallback / scan wiring)
        "F26-G06",
        "F26-G07",
        "F26-S03",
        "F26-S10",
        "F26-S11",
        "F26-S24",
    }
)
