# Sequence diagrams

← [Data flow](data-flow.md) · [Docs home](README.md) · [Home Assistant](home-assistant.md) →

These diagrams show **time-ordered** behaviour. Actors:

- **Card** — Lovelace `robots-second-brain-card`
- **HA** — coordinator + WebSocket/services
- **Valetudo** — robot HTTP API
- **GPU** — `map-matcher-gpu` on `:8090`

## Explicit match (happy path, GPU particle)

```mermaid
sequenceDiagram
  autonumber
  actor User
  participant Card
  participant HA
  participant Valetudo
  participant GPU

  User->>Card: Tap Match
  Card->>HA: WS …/match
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

If the GPU host is down, HA logs a warning and asks the Addon
(`POST /v1/compute/match`). That CPU matcher runs in the Addon container.
Home Assistant does not load `matcher.py`. An editor-light failure stops
without that heavier call.

## Live-Matching switch (card poll)

```mermaid
sequenceDiagram
  autonumber
  participant Card
  participant HA
  participant Helper as input_boolean.live_matching
  participant Addon
  participant GPU

  loop Every refresh_seconds ≈ 5s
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

Editor auto-rematch stays **off** unless the helper is on — that keeps the UI
snappy while you develop the matcher.

## Scan-until-matchable (F11)

```mermaid
sequenceDiagram
  autonumber
  actor User
  participant HA
  participant Valetudo
  participant GPU

  User->>HA: scan_until_matchable / Anfahren with weak match
  Note over HA,Valetudo: Phase 1 ≤2min: BasicControl start (clean)
  Note over HA,Valetudo: Phase 2: freepace GoTo if still weak
  HA->>HA: workflow = scanning
  loop Until confidence ≥ threshold or timeout ≤ 10 min
    HA->>Valetudo: GET live map
    HA->>GPU: rematch (await, non-blocking HTTP)
    GPU-->>HA: transform
    alt confidence OK
      HA->>Valetudo: stop clean if running
      HA-->>User: matched
    else within clean phase
      HA->>Valetudo: BasicControl start (once)
    else after 2 min still weak
      HA->>Valetudo: stop clean
      HA->>HA: pick freepace target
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
  HA->>HA: ensure_match (may scan)
  opt Match weak
    HA->>GPU: rematch / scan loop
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

## GPU job internals (particle)

```mermaid
sequenceDiagram
  autonumber
  participant HA
  participant API as server.py
  participant PF as particle.py
  participant CUDA as Kepler GPU

  HA->>API: POST /v1/jobs {mode:particle, walls…}
  API-->>HA: job_id
  API->>PF: match_walls_particle
  PF->>PF: Init N particles φ≈0/90/180/270
  loop Rounds until N≈50 or max_rounds
    PF->>CUDA: score all particles
    CUDA-->>PF: scores
    PF->>PF: elite 25% · merge · shrink · resample
  end
  PF->>PF: optional ICP refine
  PF-->>API: best transform + history
  HA->>API: GET job
  API-->>HA: done + result
```

## Why async jobs?

A full particle run can take around a second (or more) on a small Kepler card.
HA must not block the event loop on that. The client creates a job, polls, and
awaits `asyncio.sleep` between polls — see `gpu_match_client.py`.
