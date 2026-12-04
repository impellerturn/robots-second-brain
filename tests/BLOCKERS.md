# Testkatalog Blockers

Hard blockers after frontend harness + product gap closure.

**Count:** 0 of 385 katalog cases skipped via `katalog_skip`.
**HA-wired:** `tests/katalog_ha_ids.py` via `./scripts/run_ha_tests.sh`.
**Frontend-wired:** `tests/katalog_frontend_ids.py` via `./scripts/run_frontend_*_tests.sh`.
**Network:** `tests/network_fakes.py` + `tests/test_valetudo_network.py`.
**Races:** `tests/test_coordinator_races.py` + `tests/ha/test_coordinator_races.py`.

## Latest green runs

- **Unit** (`./scripts/run_unit_tests.sh`): 323 passed
- **HA** (`./scripts/run_ha_tests.sh`): 65 passed
- **Frontend unit** (`./scripts/run_frontend_unit_tests.sh`): 4 passed
- **Frontend e2e** (`./scripts/run_frontend_e2e_tests.sh`): 7 passed
- **Feature E2E** (`./scripts/run_feature_e2e.sh`): 12 HA journeys + 5 card feature tests (local fakes)

## Notes (not katalog skips)

- Playwright on Ubuntu 26.04 needs `PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64` (set by frontend scripts).
- A few F08/F09 HA cases use FakeApi surface assertions rather than full multi-minute robot scenarios; deepen later if real-device flakes appear.
