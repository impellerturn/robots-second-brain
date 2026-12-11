# GPU match service

[Architecture](architecture.md) · [Docs home](README.md) · [Deployment](deployment.md)

This HTTP service scores live walls against a golden map. The addon posts a job. The service returns a rigid transform and a confidence. Particle mode and grid mode are defined in [Concepts](concepts.md).

This is the preferred match path. Plan to run it (or CUDA inside the brain) before you rely on Live matching. It runs on a host with an NVIDIA GPU. CUDA is NVIDIA's library for that GPU. `force_cpu` runs the same match on the CPU for a smoke test only. That CPU path is slow and is not a substitute for wiring a GPU.

The service does not store Home Assistant state. It does not see Valetudo credentials. It sees pixel lists and match parameters.

```mermaid
flowchart LR
  valetudoHa["Valetudo_plus_HA"] --> integration["RSB_Integration"]
  integration --> addon["RSB_Addon"]
  addon --> gpu["GPU_matching_service"]
```

## Run

On the GPU host, from the repo root:

```bash
python3 gpu_match_service/server.py
```

`MAPMATCH_HOST` sets the bind address. `MAPMATCH_PORT` sets the port. The default port is `8090`.

Health and the public-internet rule are in [Deployment](deployment.md).

## API

- `GET /health` reports that the process is up. `cuda_ok` is true when the kernels load. If `cuda_ok` is false, matches stay on the slow CPU path until you fix the GPU.
- `POST /v1/jobs` enqueues a match. Poll `GET /v1/jobs/{id}`.
- `POST /v1/particle_match` and `POST /v1/match` are synchronous helpers for benches.

A typical health body:

```json
{
  "ok": true,
  "cuda_ok": true,
  "device": "CUDA device name"
}
```

Smoke particle match:

```bash
curl -sS -X POST "$RSB_MATCH_URL/v1/particle_match" \
  -H 'Content-Type: application/json' \
  -d '{"pixel_size":5,"golden_walls":[[0,0],[1,0]],"live_walls":[[0,0],[1,0]],"mode":"particle","n_particles":200,"n_min":50,"max_rounds":5,"force_cpu":false}'
```

Point addon `match_url` and integration `gpu_match_url` at the service base URL.

Bench fixtures live in `testdata/synthetic/`. A local copy can live in `testdata/private/`. Heavy tests need `RSB_MATCH_URL`. The bench script is `scripts/bench_bedroom_partial.py`.

See [Security](../SECURITY.md).
