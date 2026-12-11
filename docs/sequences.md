# Sequence diagrams

[Data flow](data-flow.md) · [Docs home](README.md) · [Home Assistant](home-assistant.md)

These diagrams are time order. Payloads are in [Data flow](data-flow.md).

The card is the Lovelace card `robots-second-brain-card`. HA is the coordinator plus WebSocket and services. Valetudo is the firmware on the vacuum. In these diagrams it means that firmware's HTTP API. The GPU is the match service. The usual port is `8090`.

A particle is one guessed shift and rotation. A particle run scores many of those guesses. It can take about a second. Home Assistant must not block its event loop on that wait. The client creates a job, polls `GET /v1/jobs/{id}`, and sleeps between polls. See `gpu_match_client.py`.

## Explicit match

```mermaid
sequenceDiagram
  autonumber
  actor User
  participant Card
  participant HA
  participant Valetudo
  participant GPU

  User->>Card: Tap Match
  Card->>HA: WS match
  HA->>Valetudo: GET live map
  Valetudo-->>HA: map JSON
  HA->>HA: Load golden from store
  HA->>GPU: POST /v1/jobs mode=particle
  GPU-->>HA: 202 job_id
  loop Poll until done
    HA->>GPU: GET /v1/jobs/{id}
    GPU-->>HA: running / done
  end
  HA->>HA: Save transform + confidence
  HA-->>Card: editor payload / sensors
  Card-->>User: Overlay + Match %
```

If the GPU host is down, Home Assistant logs a warning and calls the addon at `POST /v1/compute/match`. That path is the slow CPU fallback unless the brain itself has CUDA. Fix the GPU; do not plan around CPU matching. Details are in [Architecture](architecture.md).

## Live matching switch

The card polls `get_editor` about every `refresh_seconds`. The default is 5 seconds. A rematch on that poll runs only when the helper is on, the map `nonce` changed, and a scan is not running.

```mermaid
sequenceDiagram
  autonumber
  participant Card
  participant HA
  participant Helper as input_boolean.live_matching
  participant Addon
  participant GPU

  loop Every refresh_seconds
    Card->>HA: WS get_editor fetch_live=true
    HA->>HA: Fetch live map + nonce
    alt Helper is on AND nonce changed AND not scanning
      HA->>Addon: POST /v1/ingest/live
      Addon->>GPU: rematch only if throttle says so
      GPU-->>Addon: transform
      Addon-->>HA: state
    else Helper off or same nonce
      HA-->>Card: maps + last transform
    end
  end
```

## Scan until matchable

`scan_until_matchable` runs for at most 10 minutes. For the first 2 minutes it can start a normal clean. BasicControl is Valetudo's command for that start. GoTo is Valetudo's command to drive to one point. After 2 minutes the scan sends GoTo targets on free floor. It rematches until confidence reaches the threshold or the time runs out.

```mermaid
sequenceDiagram
  autonumber
  actor User
  participant HA
  participant Valetudo
  participant GPU

  User->>HA: scan_until_matchable
  HA->>HA: workflow = scanning
  loop Until confidence reaches threshold or 10 min
    HA->>Valetudo: GET live map
    HA->>GPU: rematch
    GPU-->>HA: transform
    alt confidence OK
      HA->>Valetudo: stop clean if running
      HA-->>User: matched
    else within first 2 min
      HA->>Valetudo: BasicControl start once
    else after 2 min still weak
      HA->>Valetudo: stop clean
      HA->>HA: pick freespace target
      HA->>Valetudo: GoTo waypoints
    end
  end
```

## Room clean with navigation

```mermaid
sequenceDiagram
  autonumber
  actor User
  participant HA
  participant Addon
  participant Valetudo
  participant GPU

  User->>HA: clean_rooms navigate=true
  HA->>HA: ensure_match
  opt Match weak
    HA->>GPU: rematch or scan
    GPU-->>HA: else Addon compute/match
  end
  HA->>Addon: POST /v1/compute/zones
  Addon-->>HA: live rectangles
  HA->>Addon: POST /v1/compute/route
  Addon-->>HA: GoTo waypoints
  HA->>Valetudo: GoTo into room
  Valetudo-->>HA: at room
  HA->>Valetudo: Zone clean rectangles
  Valetudo-->>HA: cleaning
```

## Particle job

```mermaid
sequenceDiagram
  autonumber
  participant HA
  participant API as server.py
  participant PF as particle.py
  participant CUDA as GPU

  HA->>API: POST /v1/jobs mode=particle
  API-->>HA: job_id
  API->>PF: match_walls_particle
  PF->>PF: Init N particles near 0/90/180/270
  loop Rounds until N is about 50 or max_rounds
    PF->>CUDA: score all particles
    CUDA-->>PF: scores
    PF->>PF: elite 25 percent, merge, shrink, resample
  end
  PF->>PF: optional ICP refine
  PF-->>API: best transform + history
  HA->>API: GET job
  API-->>HA: done + result
```
