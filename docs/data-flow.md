# Data flow

[Architecture](architecture.md) · [Docs home](README.md) · [Sequences](sequences.md)

This page is what moves. Time order is in [Sequence diagrams](sequences.md). Who owns each step is in [Architecture](architecture.md).

## Map bytes

Valetudo returns JSON maps. Layers hold `compressedPixels`. Entities hold the charger and the robot.

The integration fetches the JSON for the bridge. The brain parses, matches, and routes. The structures stay `ValetudoMap` shaped. Walls, floor, and poses are in centimetres.

```mermaid
flowchart LR
  V["Valetudo GET /api/v2/robot/state/map"]
  V --> RAW[Raw JSON]
  RAW --> PARSE[map_io.parse_map]
  PARSE --> VM[ValetudoMap]
  VM --> W[wall pixels]
  VM --> F[floor pixels]
  VM --> P[charger / robot cm]
```

The brain match path receives wall pixels (and can receive chargers, floor, and search knobs). Floor for routing and coverage is parsed in the brain from the raw map JSON the integration forwards.

## Match payload

Home Assistant does not POST to a standalone GPU job API. It asks the brain (`POST /v1/compute/match` or `ingest_live` with a wall payload). The brain runs the match library in-process.

```mermaid
flowchart TB
  subgraph HA
    G[Golden ValetudoMap]
    L[Live ValetudoMap]
    Store[HA Store]
  end
  subgraph Brain
    Comp["POST /v1/compute/match"]
    Lib[gpu_match_service run_match]
  end
  G --> Comp
  L --> Comp
  Comp --> Lib
  Lib --> T[transform + confidence]
  T --> Store
```

## Persistence

| Data | Where it lasts |
| --- | --- |
| Golden map, rooms, missions, transform | Home Assistant Store only |
| Live rematch throttle / elites | Brain RAM for the process lifetime (ephemeral) |
| Valetudo credentials | HA config entry |
| Brain access / bridge tokens | Compose env + HA entry |

## Editor and card

The card talks to Home Assistant over WebSocket. HA loads golden/rooms from the Store, may fetch live from Valetudo, and may ask the brain to rematch or compute. The brain never becomes the durable home for floor plans.
