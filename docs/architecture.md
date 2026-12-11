# Architecture

[Concepts](concepts.md) · [Docs home](README.md) · [Data flow](data-flow.md)

Valetudo is the firmware on the vacuum. It publishes the live map over HTTP. Home Assistant and Valetudo talk to the integration. The integration talks to the addon. The addon talks to the GPU matcher when `match_backend` is `remote`. When `match_backend` is `embedded`, the addon runs the matcher in-process. That path is for CUDA on the brain host, or a slow CPU fallback when no GPU is available.

Map matching expects a GPU. The CPU fallback is intentional and slow, so installs wire NVIDIA before they depend on Live matching or scans. Match words, including particle and grid, are defined in [Concepts](concepts.md).

The integration does not load when the addon is down. There is no `brain_mode`.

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
  Addon -->|"match_backend=remote"| GPU[Match_HTTP_GPU]
  Addon -->|"match_backend=embedded"| LocalMatch[Match_in_Addon_CUDA_or_slow_CPU]
```

## Who owns what

| Piece | Owns | Does not own |
| --- | --- | --- |
| Addon and `rsb_core/` | Routing, zone plans, coverage, golden rollover, match orchestration, slow CPU fallback match, live-rematch throttle | Valetudo credentials |
| GPU service | Fast particle and grid match over HTTP (preferred) | HA or addon state, the decision to rematch |
| HA integration | Valetudo HTTP, entities, the card, and the waits that talk to the robot. Each search is `POST /v1/compute` | A second copy of those algorithms, match throttle |
| Lovelace card | Drawing rooms, the overlay, WebSocket calls | Match math, rematch decisions |
| Valetudo | Live map bytes, drive-to-point, rectangle clean | Your golden rooms |

## Code map

```text
rsb_core/                                # brain algorithms
  brain/                                 # pathfinding, match (CUDA preferred / slow CPU fallback), zones, golden, editor
  compute.py                             # POST /v1/compute/{op} handlers
  zone_coverage.py                       # coverage on the fused map
addon_robots_second_brain/               # Supervisor addon, runs rsb_core
custom_components/robots_second_brain/   # HA integration
  www/robots-second-brain-card.js        # Lovelace UI
  valetudo_api.py / robot_ops_executor.py
  addon_client.py                        # health, compute, commands
  navigation.py / missions.py            # wait on Valetudo, math is an addon call
gpu_match_service/                       # optional match HTTP API
  engine.py / particle.py / server.py
```

## Trust boundaries

Home Assistant uses the Valetudo user and password from the config entry.

The GPU service has no built-in auth. Only callers you trust should reach the port. Do not expose it on the public internet.

The GPU service never receives Valetudo passwords. It receives wall pixel lists and match parameters.

See [Security](../SECURITY.md).

## When a match fails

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

The in-addon matcher for `/v1/compute/match` runs in the brain container. Prefer CUDA there or via the GPU HTTP service. Without a GPU that path is the slow CPU fallback. Home Assistant does not import the matcher. A light editor rematch that fails on the GPU stops there. It does not start a heavy addon match.

The card poll does not start a particle run by itself. With Live matching on, a changed live map goes to the addon as `ingest_live`. The addon decides if a rematch is worth it. Explicit Match, scan, and mission start still request a match.
