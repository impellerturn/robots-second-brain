# GPU match service

← [Architecture](architecture.md) · [Docs home](README.md) · [Deployment](deployment.md) →

Optional HTTP service that scores live walls against a golden map. The Addon or
integration posts jobs; the service returns a rigid transform and confidence.

It is designed for CUDA hosts. CPU fallback (`force_cpu`) exists for smoke tests.

## Role in the stack

```mermaid
flowchart LR
  valetudoHa["Valetudo_plus_HA"] --> integration["RSB_Integration"]
  integration --> addon["RSB_Addon"]
  addon --> gpu["GPU_matching_service"]
```

The service never stores HA state and never sees Valetudo credentials — only
pixel lists and match parameters.

## API sketch

- `GET /health` — process up; `cuda_ok` when kernels load
- `POST /v1/jobs` — enqueue match; poll `GET /v1/jobs/{id}`
- `POST /v1/particle_match` / `POST /v1/match` — synchronous helpers for benches

Typical health payload:

```json
{
  "ok": true,
  "cuda_ok": true,
  "device": "CUDA device name"
}
```

## Configuration

Point Addon `match_url` / integration `gpu_match_url` at the service base URL.
There is **no built-in auth**; only trusted callers should reach the port.

Acceptance fixtures for benches live under `testdata/synthetic/` (or local
`testdata/private/`). Set `RSB_MATCH_URL` when running heavy katalog cases.

See also [`../gpu_match_service/README.md`](../gpu_match_service/README.md) and
[`../SECURITY.md`](../SECURITY.md).
