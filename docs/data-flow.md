# Data flow

← [Architecture](architecture.md) · [Docs home](README.md) · [Sequences](sequences.md) →

## Commands and robot-ops (Addon path)

```mermaid
sequenceDiagram
  participant Card
  participant Intg as Integration
  participant Addon
  participant Val as Valetudo
  Card->>Intg: service / WS command
  Intg->>Addon: user command
  Addon->>Intg: robot op get_map/goto/...
  Intg->>Val: Valetudo HTTP
  Val-->>Intg: result
  Intg-->>Addon: op result
  Addon-->>Intg: state / editor feed
  Intg-->>Card: entities / get_editor
```

The Addon is required. User-facing waits (mission steps, GoTo polls, scan)
still sit in the integration because they talk to Valetudo. Every search,
zone plan, coverage decision and golden rollover is
`POST /v1/compute/{op}` on the Addon. The integration has no second copy of
those algorithms.

## Map bytes → structures

Valetudo returns JSON maps (`layers` with `compressedPixels`, `entities` for
charger / robot). The integration fetches them for the bridge; the Addon brain
parses / matches / routes. Structures remain `ValetudoMap`-shaped (walls, floor,
poses in centimetres).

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

Only **wall pixels** (plus optional chargers, floor and search knobs) are sent
to the GPU matcher. Floor for routing and coverage is parsed inside the Addon
from the raw map JSON the integration forwards.

## Match payload (HA → GPU)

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
    MODE["mode: particle | grid"]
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

## Scoring idea (both matchers)

For a candidate \((d_x, d_y, \theta)\):

1. Take sampled golden wall points in centimetres.
2. Apply \(R(\theta)\) and translation.
3. Ask: do they land on live wall occupancy?
4. Score live walls on the cached golden likelihood field (and golden on a
   once-built live field); confidence = **min** of both directions.

```mermaid
flowchart LR
  GP[Golden wall samples] -->|Rθ + t| LP[Predicted live pixels]
  LP --> OCC{On live occupancy?}
  OCC -->|hit rate| S[Score]
```

Grid match enumerates a structured set of candidates (cardinals + fine window).
Particle match maintains thousands of hypotheses and evolves them — see
[GPU match service](gpu-match-service.md).

## Transform consumers

Once a transform is stored, later steps reuse it without rematching:

```mermaid
flowchart TB
  T[MapTransform in coordinator]
  T --> O[Overlay / robot-on-golden]
  T --> Z[Room polygon → live rectangles]
  T --> N[Navigate: plan on live, show on golden]
  T --> M[Missions / zone samples]
```

A new Valetudo map **nonce** means the live session changed. With Live-Matching
on, the integration sends the fingerprint to the Addon, and the Addon decides
the rematch. Otherwise you rematch explicitly or via scan.

## Particle filter loop (GPU host)

```mermaid
flowchart TD
  I[Init N≈800 near 0/90/180/270° + dock anchors + lattice] --> SC[Score new particles on GPU]
  SC --> BEST[Emit best transform this round]
  BEST --> EL[Keep top 25%]
  EL --> MG[Merge Δxy&lt;5cm and Δφ&lt;0.3°]
  MG --> NT[Compute N_target → floor 50]
  NT --> RS[Resample losers near winners]
  RS --> SC
```

## Persistence

| Data | Where |
| --- | --- |
| Golden raw map, rooms, transform, workflow | HA Store |
| Previous golden (one-slot revert) | HA Store |
| Missions | Separate missions store under `hass.data` |
| Live map | Ephemeral (fetched from Valetudo) |
| Particle population | Ephemeral on GPU host per request |

Nothing golden is written back to the robot.
