# Sequence diagrams

[Data flow](data-flow.md) · [Docs home](README.md) · [Home Assistant](home-assistant.md)

These diagrams are time order. Payloads are in [Data flow](data-flow.md).

The card is the Lovelace card `robots-second-brain-card`. HA is the coordinator plus WebSocket and services. Valetudo is the firmware on the vacuum. **Brain** is the Docker brain over HTTPS. Matching runs **inside** the brain (CUDA preferred; CPU is slow).

A particle is one guessed shift and rotation. A particle run scores many of those guesses. Home Assistant must not block its event loop on that wait: it awaits the brain compute call asynchronously.

## Explicit match

```mermaid
sequenceDiagram
  autonumber
  actor User
  participant Card
  participant HA
  participant Valetudo
  participant Brain

  User->>Card: Tap Match
  Card->>HA: WS match
  HA->>Valetudo: GET live map
  Valetudo-->>HA: map JSON
  HA->>HA: Load golden from Store
  HA->>Brain: HTTPS POST /v1/compute/match
  Note over Brain: CUDA in-process or slow CPU
  Brain-->>HA: transform + confidence
  HA->>HA: Save transform in Store
  HA-->>Card: editor payload / sensors
  Card-->>User: Overlay + Match percent
```

If the brain has no CUDA, matching still returns, but slowly. Fix the GPU on the brain host. Do not plan around CPU matching. Details are in [Architecture](architecture.md).

## Live matching switch

The card polls `get_editor` about every `refresh_seconds`. The default is 5 seconds. A rematch on that poll runs only when the helper is on, the map `nonce` changed, and a scan is not running.

```mermaid
sequenceDiagram
  autonumber
  participant Card
  participant HA
  participant Helper as input_boolean.live_matching
  participant Brain

  loop Every refresh_seconds
    Card->>HA: WS get_editor fetch_live=true
    HA->>HA: Fetch live map + nonce
    alt Helper is on AND nonce changed AND not scanning
      HA->>Brain: POST /v1/ingest/live
      Brain->>Brain: rematch only if throttle says so
      Brain-->>HA: state / match
    else Helper off or same nonce
      HA-->>Card: maps + last transform
    end
  end
```

Leave the live-matching helper off until the brain reports usable CUDA performance.

## Scan until matchable

`scan_until_matchable` runs for at most 10 minutes. For the first 2 minutes it can start a normal clean. After 2 minutes the scan sends GoTo targets on free floor. It rematches through the brain until confidence reaches the threshold or the time runs out.

```mermaid
sequenceDiagram
  autonumber
  actor User
  participant HA
  participant Valetudo
  participant Brain

  User->>HA: scan_until_matchable
  HA->>HA: workflow = scanning
  loop Until confidence or timeout
    HA->>Valetudo: clean or GoTo
    HA->>Brain: rematch via compute or ingest
    Brain-->>HA: transform
  end
```

## Clean a room

Path planning and zone rectangles are brain compute calls. Valetudo motion stays in the integration.

```mermaid
sequenceDiagram
  autonumber
  participant HA
  participant Brain
  participant Valetudo

  HA->>Brain: POST /v1/compute route or zones
  Brain-->>HA: waypoints or rectangles
  loop Waypoints
    HA->>Valetudo: GoTo
    Valetudo-->>HA: arrived
  end
  HA->>Valetudo: zone clean
```
