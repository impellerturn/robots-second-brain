# Architecture

← [Concepts](concepts.md) · [Docs home](README.md) · [Data flow](data-flow.md) →

## Big picture

RobotsSecondBrain splits into **HA hands** (thin integration + Lovelace card) and
an **Addon brain** (`addon_robots_second_brain/` + shared `rsb_core/`). Valetudo
HTTP stays only in the integration. Scan-matching stays on the optional GPU HTTP
service (`gpu_match_service/`) or can run embedded in the addon
(`match_backend=remote|embedded`).

Hard cutover: the Addon is mandatory. Setup does not load the integration when
the Addon is unreachable. There is no `brain_mode`. Pathfinding, the CPU
matcher, the zone planner, golden rollover, the editor model and zone coverage
exist only in `rsb_core` (the Addon image) or in `gpu_match_service/`. The
integration calls `POST /v1/compute/{op}` and does not keep a second copy.
Catalogue F40–F45.

```mermaid
flowchart LR
  valetudoHa["Valetudo_plus_HA"] --> integration["RSB_Integration"]
  integration --> addon["RSB_Addon"]
  addon --> gpu["GPU_matching_service"]
```

```mermaid
flowchart LR
  Card[Lovelace_Card] --> Intg[Integration_RobotBridge]
  Intg -->|"user_commands"| Addon[RSB_Addon_Brain]
  Addon -->|"robot_ops get_map goto stop zones"| Intg
  Intg -->|Valetudo_HTTP| Val[Valetudo]
  Addon -->|"state_editor_feed"| Intg
  Addon -->|"match_backend=remote"| GPU[Match_HTTP]
  Addon -->|"match_backend=embedded"| LocalMatch[Match_in_Addon]
```

## Responsibilities (binding design rule)

**Brain work lives in Addon/`rsb_core` or the GPU matcher. The HA integration is
hands only: Valetudo I/O, HA entities, and UI/bridge.** Agents must not grow new
orchestration inside the integration.

| Piece | Owns | Does **not** own |
| --- | --- | --- |
| Addon + `rsb_core/` | Routing, zone plans, coverage, golden rollover, CPU match, live-rematch throttle | Valetudo credentials; CUDA kernels |
| GPU service | Likelihood / particle / grid match HTTP API | Persisting HA or Addon state; rematch policy |
| HA integration | Valetudo HTTP, entities, card, and the waits that talk to the robot. Each search is `POST /v1/compute` | A second copy of those algorithms; match throttle |
| Lovelace card | Drawing rooms, overlay, calling WS | Matching math or rematch decisions |
| Valetudo | Live map bytes, GoTo, zone clean | Your golden rooms |

## Code map

```text
rsb_core/                                # only copy of the brain algorithms
  brain/                                 # pathfinding, CPU matcher, zones, golden, editor
  compute.py                             # POST /v1/compute/{op} handlers
  zone_coverage.py                       # fusion-map coverage (F45)
addon_robots_second_brain/               # Supervisor Addon; image runs rsb_core
custom_components/robots_second_brain/   # HA hands (no pathfinding/matcher/zones copy)
  www/robots-second-brain-card.js        # Lovelace UI
  valetudo_api.py / robot_ops_executor.py
  addon_client.py                        # health + compute + commands (required)
  navigation.py / missions.py            # wait on Valetudo; math is an Addon call
gpu_match_service/                       # optional match HTTP API
  engine.py / particle.py / server.py
docs/                                    # you are here
```

## Trust boundaries

- HA talks to Valetudo with credentials from the config entry.
- The GPU service has **no built-in auth** by default — only trusted callers
  should be able to reach it. Do not expose it publicly.
- The GPU service never receives Valetudo passwords; only wall pixel lists and
  match parameters.
- See [`../SECURITY.md`](../SECURITY.md).

## Failure modes (by design)

```mermaid
flowchart TD
  M[Explicit match] --> G{GPU URL set and job OK?}
  G -->|yes| T[Store transform]
  G -->|no / timeout| A{Addon reachable?}
  A -->|yes| C["Addon POST /v1/compute/match"]
  A -->|no| X[Integration does not run]
  C --> T
  T --> U[UI / clean / nav]
```

The CPU matcher that answers `/v1/compute/match` runs inside the Addon
container. Home Assistant does not import it. An editor-light rematch that
fails on the GPU stops there; it does not start a heavy Addon match.

Card polling never starts a particle run by itself. With **Live-Matching**
armed, a changed live map is handed to the Addon (`ingest_live`); the Addon
decides whether a rematch is worth it (F44). Explicit Match, scan and mission
start still request a match.
