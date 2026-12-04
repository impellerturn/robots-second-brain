# Data flow

[Architecture](architecture.md) · [Docs home](README.md) · [Sequences](sequences.md)

This page is what moves. Time order is in [Sequence diagrams](sequences.md). Who owns each step is in [Architecture](architecture.md).

## Map bytes

Valetudo returns JSON maps. Layers hold `compressedPixels`. Entities hold the charger and the robot.

The integration fetches the JSON for the bridge. The addon parses, matches, and routes. The structures stay `ValetudoMap` shaped. Walls, floor, and poses are in centimetres.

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

The GPU matcher receives wall pixels. It can also receive chargers, floor, and search knobs. Floor for routing and coverage is parsed in the addon from the raw map JSON the integration forwards.

## Match payload

```mermaid
flowchart TB
  subgraph HA
    G[Golden ValetudoMap]
    L[Live ValetudoMap]
    SER[gpu_match_client.walls_payload]
  end
  subgraph Body["JSON body"]
    PS[pixel_size]
    GW[golden_walls x,y]
    LW[live_walls x,y]
    CH[chargers cm]
    MODE["mode: particle or grid"]
  end
  G --> SER
  L --> SER
  SER --> PS
  SER --> GW
  SER --> LW
  SER --> CH
  SER --> MODE
  MODE --> HTTP["POST /v1/jobs"]
```

## Score

A candidate is one shift and one rotation. The shift is `dx` and `dy`, in centimetres. The rotation is `theta`. The formula is in [Concepts](concepts.md). The matcher does four things.

1. Take sampled golden wall points in centimetres.
2. Rotate them by `theta` and add the shift.
3. Test whether those points land on live wall pixels.
4. Score both directions on a likelihood field. That field is the blurred wall map from [Concepts](concepts.md). Confidence is the lower of the two directions.

```mermaid
flowchart LR
  GP[Golden wall samples] -->|R theta + t| LP[Predicted live pixels]
  LP --> OCC{On live occupancy?}
  OCC -->|hit rate| S[Score]
```

Grid mode tries the four wall angles, then a small window around the winner. Particle mode keeps thousands of particles and updates them. A particle is one guessed shift and rotation. The loop is in [Sequence diagrams](sequences.md).

## Who reads the transform

Later steps reuse a stored transform. They do not match again.

```mermaid
flowchart TB
  T[MapTransform in coordinator]
  T --> O[Overlay / robot-on-golden]
  T --> Z[Room polygon to live rectangles]
  T --> N[Navigate: plan on live, show on golden]
  T --> M[Missions / zone samples]
```

`nonce` is the id Valetudo writes on the current map. A new `nonce` means the live session changed. With Live matching on, the integration sends that fingerprint to the addon. The addon decides the rematch. Otherwise you call match yourself, or you run a scan.

## Where data lives

| Data | Where |
| --- | --- |
| Golden raw map, rooms, transform, workflow | HA store |
| Previous golden map, one slot for revert | HA store |
| Missions | Separate missions store under `hass.data` |
| Live map | Fetched from Valetudo, not stored as golden |
| Particle population | On the GPU host for that request |

The golden map is not written back to the robot.
