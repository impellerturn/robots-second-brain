# Deployment

← [GPU match service](gpu-match-service.md) · [Docs home](README.md) · [Architecture](architecture.md) →

Public docs describe **interfaces**, not a specific home network layout.

Logical chain:

**Valetudo + Home Assistant** ↔ **RSB integration** ↔ **RSB addon** ↔ **GPU matching service**

## Home Assistant integration

### HACS / manual

1. Install `custom_components/robots_second_brain` (HACS custom repo or copy).
2. Restart Home Assistant Core.
3. Add integration **RobotsSecondBrain** — Valetudo host, user, password, vacuum
   entity.
4. Add Lovelace card `custom:robots-second-brain-card`.

### Addon brain (required)

Repo folder `addon_robots_second_brain/` — Supervisor addon. Shared domain code:
`rsb_core/`. Valetudo secrets stay in the integration; the addon needs
`match_backend` / `match_url` / `match_mode` / bridge+auth tokens. There is
**no** `brain_mode` and no HA in-process brain.

Local smoke (no Supervisor):

```bash
export RSB_STORAGE=/tmp/rsb-data RSB_BIND_HOST=127.0.0.1 RSB_PORT=8099
export RSB_BRIDGE_TOKEN=replace-me RSB_AUTH_TOKEN=replace-me
# optional remote matcher:
# export RSB_MATCH_URL=http://127.0.0.1:8090
python3 addon_robots_second_brain/run.py
```

Integration options (required for Addon):

| Option | Meaning |
| --- | --- |
| `addon_url` | e.g. `http://127.0.0.1:8099` (required) |
| `addon_token` / `bridge_token` | Auth between HA and addon (set explicitly) |

### Options worth setting

| Option | Meaning |
| --- | --- |
| Addon `match_url` | Base URL of your GPU matcher when `match_backend=remote` |
| Addon `match_mode` | `particle` (default) or `grid` |
| Confidence thresholds | Post-map / early-match gates (Addon) |

### Dashboard helpers (recommended)

Create two `input_boolean`s and place tiles next to each other:

- Zone debug → wire as `zone_debug_entity` on the card
- Live matching → entity id
  `input_boolean.robotssecondbrain_live_matching` (coordinator default)

## GPU matcher

Requirements: NVIDIA driver + CUDA toolkit matching the card, Python with
`numpy` + `pycuda`, a free TCP port for the HTTP API (commonly **8090**).

Run `gpu_match_service/server.py` (or your own process manager) so the Addon /
integration can reach `match_url` / `gpu_match_url`. Author-specific deploy
helpers are not shipped in the public tree.

### Health check

```bash
curl -sS "$RSB_MATCH_URL/health"
# expect cuda_ok true when CUDA is available
```

### Smoke particle match

```bash
curl -sS -X POST "$RSB_MATCH_URL/v1/particle_match" \
  -H 'Content-Type: application/json' \
  -d '{"pixel_size":5,"golden_walls":[[0,0],[1,0]],"live_walls":[[0,0],[1,0]],"mode":"particle","n_particles":200,"n_min":50,"max_rounds":5,"force_cpu":false}'
```

Keep the matcher off the public internet. There is no built-in auth.

## Develop / tune loop

```mermaid
flowchart LR
  E[Edit particle.py / engine.py] --> R[Restart match service]
  R --> T[Trigger Match or scan in HA]
  T --> O[Inspect overlay / confidence]
  O --> E
```

No HA core restart for matcher-only changes. Documented also in
[AGENTS.md](../AGENTS.md) for automated contributors.

## Tests (repo)

```bash
python3 scripts/generate_synthetic_fixtures.py
./scripts/run_unit_tests.sh          # katalog + unit; algorithm tests call rsb_core
./scripts/run_ha_tests.sh            # needs .venv-ha
./scripts/run_frontend_unit_tests.sh
# Heavy match cases F26–F30 need a reachable matcher:
# export RSB_MATCH_URL=http://127.0.0.1:8091
```

Fixtures resolve via `tests/fixture_paths.py`: `testdata/private/<name>` if
present, else `testdata/synthetic/<name>`.

Feature catalogue:  
[`custom_components/robots_second_brain/tests/TESTKATALOG.md`](../custom_components/robots_second_brain/tests/TESTKATALOG.md)

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Match never uses the GPU | `gpu_match_url` / Addon `match_url`, routing to the service, `/health`; Addon still answers `/v1/compute/match` |
| Integration will not load | Addon health at `addon_url`; there is no HA-only mode |
| `cuda_ok: false` | Driver, `LD_LIBRARY_PATH`, PyCUDA on the GPU host |
| Card lag with Live-Matching on | Turn helper off while developing; particle runs are heavier than a no-op poll |
| Overlay still wrong after matcher restart | Hard-reload Lovelace; confirm job `mode` and `backend` in logs |
