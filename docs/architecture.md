# Architecture

[Concepts](concepts.md) · [Docs home](README.md) · [Data flow](data-flow.md) · [Security](../SECURITY.md)

Valetudo is the firmware on the vacuum. It publishes the live map over HTTP. Home Assistant talks to Valetudo through the **HACS integration**. The integration talks to the **Docker brain** over **HTTPS** with a Bearer token. The brain runs `rsb_core/` and does matching in-process (NVIDIA CUDA when available; otherwise a slow CPU path).

There is **no Supervisor addon** in the supported product path. There is **no separate match HTTP service** for production: `gpu_match_service/` is library code loaded inside the brain.

Durable golden maps, rooms, missions, and transforms live only in the **Home Assistant Store**. The brain is stateless on disk.

Map matching expects a GPU. The CPU fallback is intentional and slow. Match words (particle, grid) are in [Concepts](concepts.md).

The integration does not load when the brain is unreachable.

```mermaid
flowchart LR
  valetudoHa["Valetudo_plus_HA"] --> integration["RSB_Integration_HACS"]
  integration -->|"HTTPS_Bearer"| brain["Docker_Brain"]
  brain -->|"CUDA_or_slow_CPU"| matchLib["gpu_match_service_library"]
  integration --> store["HA_Store"]
```

```mermaid
flowchart LR
  Card[Lovelace_Card] --> Intg[Integration_RobotBridge]
  Intg -->|"user_commands"| Brain[Docker_Brain]
  Brain -->|"robot_ops get_map goto stop zones"| Intg
  Intg -->|Valetudo_HTTP| Val[Valetudo]
  Brain -->|"state_editor_feed"| Intg
  Brain -->|"embedded_match"| Match[CUDA_or_slow_CPU]
```

## Who owns what

| Piece | Owns | Does not own |
| --- | --- | --- |
| Docker brain + `rsb_core/` | Routing, zone plans, coverage, golden rollover math, match orchestration, embedded match (CUDA preferred), live-rematch throttle (RAM only) | Valetudo credentials; durable floor-plan storage |
| `gpu_match_service/` (library) | Particle and grid scoring kernels | HA state; when to rematch |
| HA integration | Valetudo HTTP, entities, card, Store persistence, waits on the robot; calls `POST /v1/compute` | A second copy of brain algorithms |
| Lovelace card | Drawing rooms, overlay, WebSocket calls | Match math, rematch decisions |
| Valetudo | Live map bytes, drive-to-point, rectangle clean | Your golden rooms |

## Code map

```text
rsb_core/                                # brain algorithms (stateless HTTP API)
  brain/                                 # pathfinding, zones, golden math, CPU matcher fallback
  compute.py                             # POST /v1/compute/{op}
  addon_api.py                           # brain app contracts (name historic)
deploy/brain/                            # container entrypoint (TLS + tokens)
deploy/docker-compose.yml                # supported brain ship path
custom_components/robots_second_brain/   # HACS integration
  www/robots-second-brain-card.js
  addon_client.py                        # HTTPS client to the brain
  navigation.py / missions.py
gpu_match_service/                       # match library used in-process by the brain
addon_robots_second_brain/               # DEPRECATED — not a product path
```

## Trust boundaries

- Valetudo user and password stay in the Home Assistant config entry. The brain never receives them.
- Brain API: HTTPS + `RSB_AUTH_TOKEN` (Bearer) + `RSB_BRIDGE_TOKEN`. See [Security](../SECURITY.md).
- Do not expose the brain on the public internet.

## When a match runs

```mermaid
flowchart TD
  M[Explicit_match_or_ingest] --> B{Brain_reachable}
  B -->|no| X[Integration_not_ready]
  B -->|yes| C["POST /v1/compute/match or ingest_live"]
  C --> E{CUDA_available}
  E -->|yes| Fast[Fast_GPU_match]
  E -->|no| Slow[Slow_CPU_fallback]
  Fast --> T[HA_stores_transform]
  Slow --> T
  T --> U[UI_nav_clean]
```

Home Assistant does not call a separate GPU URL. Live matching: the card poll feeds `ingest_live`; the brain decides whether a rematch is worth it. Explicit Match, scan, and mission start still request a match.
