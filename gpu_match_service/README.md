# GPU match service

HTTP API for Valetudo wall-map matching on a CUDA host.

## Run

```bash
# from repo root, on the GPU host
python3 gpu_match_service/server.py
# or set bind host/port via MAPMATCH_HOST / MAPMATCH_PORT env if supported
```

Health:

```bash
curl -sS "$RSB_MATCH_URL/health"
```

## Notes

- No built-in authentication — restrict who can reach the port.
- Does not receive Valetudo secrets; only map geometry and match parameters.
- Author-specific deploy helpers are not part of the public tree.

Acceptance fixtures: `testdata/synthetic/` (+ optional local `testdata/private/`).
Bench: `scripts/bench_bedroom_partial.py` with `RSB_MATCH_URL` set.
