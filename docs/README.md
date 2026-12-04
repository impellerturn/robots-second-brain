# RobotsSecondBrain documentation

Welcome. This folder explains **what the project does**, **how the pieces fit
together**, and **how data moves** between Home Assistant, the required Addon,
Valetudo, and the GPU matcher.

If you only want to install the integration, start with the root
[README](../README.md). If you want to understand or extend the system, stay
here.

## Reading map

| Doc | What you get |
| --- | --- |
| [Concepts](concepts.md) | Golden map, live map, transform, wall-align angles |
| [Architecture](architecture.md) | Components, trust boundaries, where code lives |
| [Data flow](data-flow.md) | How map pixels and transforms move through the stack |
| [Sequences](sequences.md) | Mermaid sequence diagrams for match, scan, clean |
| [Home Assistant](home-assistant.md) | Integration, coordinator, card, services |
| [GPU match service](gpu-match-service.md) | HTTP API, grid match, particle filter on CUDA |
| [Deployment](deployment.md) | HA install, GPU VM, ports, tuning without restarts |

```mermaid
flowchart LR
  A[Concepts] --> B[Architecture]
  B --> C[Data flow]
  B --> D[Sequences]
  B --> E[Home Assistant]
  B --> F[GPU match service]
  E --> G[Deployment]
  F --> G
```

## One-sentence pitch

**RobotsSecondBrain** lets Home Assistant keep a stable “golden” floor plan for
Valetudo robots that forget their map (classic Xiaomi V1 style), then re-find
the live session map after each mapping run so your rooms and zones still land
in the right place.

## Status

- Integration domain: `robots_second_brain` (**hands only**: Valetudo, entities, UI)
- Brain: `rsb_core/` + `addon_robots_second_brain/` (only copy of the algorithms)
- Matcher: `gpu_match_service/` on a CUDA host (`:8090` prod, `:8091` dev)
- Binding agent rule: [`AGENTS.md`](../AGENTS.md) — Addon required, no HA copy of the brain; heavy tests → GPU `:8091`
- Test planning: feature catalogue in
  [`custom_components/robots_second_brain/tests/TESTKATALOG.md`](../custom_components/robots_second_brain/tests/TESTKATALOG.md)
