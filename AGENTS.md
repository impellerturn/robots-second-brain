# Agent guidance for RobotsSecondBrain

## Design rule: the brain computes; HA only talks to Valetudo and the card

Feature logic lives in `rsb_core/` and the **Docker brain** (`deploy/brain/`). Matching cores live in `gpu_match_service/` and load **inside the brain process**. The integration owns Valetudo HTTP, entities, the Lovelace card, the bridge, and the **HA Store** (the only durable persistence).

| Where to work | What belongs there |
|-------------|-------------------|
| `rsb_core/` + `deploy/brain/` | Routing, session FSM, match orchestration, compute API, TLS entrypoint. Default `match_backend=embedded`. The brain does not store golden maps, rooms, or missions on disk. |
| `gpu_match_service/` | Scan matching, scoring, CUDA, particles, grid — as a **library** in the brain, not a separate production deployment |
| `custom_components/robots_second_brain/` | Valetudo HTTP, entities, card, services/WebSocket bridge, store, install wizard |
| `addon_robots_second_brain/` | **Deprecated** — not a product path; do not extend |

### Binding consequences for agents

1. Put navigation, match throttle, missions, and FSM feature logic in `rsb_core` or the brain entrypoint. Do not grow `coordinator.py` for that.
2. Tune the matcher in `gpu_match_service/`. Then restart the brain container/process and test match/scan. Do not `ha core restart` when only the matcher changed.
3. Change HA only for entities, card, Valetudo client, bridge, store, or config flow.
4. No Valetudo secrets in the brain. The integration remains the only Valetudo access point.
5. There is no `brain_mode` and no Supervisor addon support path. The integration does not start without a reachable brain (`https://` + token). Algorithms stay in `rsb_core` / `gpu_match_service`. Do not keep second copies of `pathfinding.py`, `matcher.py`, … under `custom_components/`.
6. Catalog: brain and bridge F40–F43. Match throttle F44. Zone coverage F45. Matcher F26/F27.
7. Algorithm tests import `rsb_core` and the same `run_compute` function the HTTP handler uses.
8. No home-network / VLAN / host documentation in public files. Public docs: Valetudo → HA integration → Docker brain (TLS) → CUDA in the brain.
9. Matching product tone: **GPU is the normal case.** Call the CPU fallback slow on purpose. Do not present CPU as an equal production path.
10. Do not commit personal maps. Public: `testdata/synthetic/`. Private: `testdata/private/` (gitignored).
11. HA no longer calls a separate match HTTP service. Brain URL only.
12. Persistence: HA Store only. Do not reintroduce brain disk writes for domain data.

This rule applies to every agent and session.

## Test catalog requirement (binding)

Every feature needs at least **10 good cases** and **25 bad cases** in `custom_components/robots_second_brain/tests/TESTKATALOG.md`.

### Rules

1. Before implementing or extending: sharpen the catalog (`Fnn-G01…G10` / `Fnn-S01…S25`).
2. New features: new feature ID with its own 10+25 block.
3. Link automated tests to catalog IDs.
4. One test may cover several IDs; one ID may need several tests.
5. Every case describes concrete behavior (atomicity, abort, migration).
6. Keep catalog and code in sync when behavior changes.

### Coverage note (example)

```text
F01-G03 ← tests/test_golden_update.py::test_plan_rollover_translates_rooms_with_shifted_map
F01-S07 ← tests/test_golden_update.py::test_plan_rollover_aborts_on_low_confidence
```

### Non-negotiable

Without a completed 10/25 catalog block, a feature is not ready for test planning acceptance.

## Developing match (without an HA restart)

Matching lives as a library under `gpu_match_service/`, executed **in the brain**. Heavy tests may still use `RSB_MATCH_URL` when an HTTP matcher is reachable for benches; if the env is missing → `pytest.skip`. Prefer a CUDA brain or in-process library tests.

Change the algorithm → restart the brain → match/scan. No core restart only for matcher changes.

Live rematch is driven by the **brain** (X/Y/Z throttle); helpers/UI stay in HA. Catalog: **F26**, **F27**, **F30**, **F31**, **F44**. Default mode `particle`.

Production defaults: likelihood **σ=1.0**, **N≈800**. Bench: `scripts/bench_bedroom_partial.py`.

## TDD

1. Create/sharpen the 10+25 catalog.
2. Tests first (red), then implementation (green).
3. Every fix = regression test + catalog ID.
4. Heavy match tests → env or brain with CUDA.

## Parallel agents: exactly one HA writer

Several agents may work in parallel on catalog, `rsb_core`, brain contracts, and docs. **At any moment only one agent may mutate Home Assistant** (config, deploy integration, `ha core restart`, Lovelace, live robot services). Others only read or test locally. Brain deploy may run in parallel with code work, not in parallel with a second HA writer.
