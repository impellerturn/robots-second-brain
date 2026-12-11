# Match library (`gpu_match_service/`)

[Architecture](architecture.md) · [Deployment](deployment.md) · [Concepts](concepts.md)

This folder is the **in-process match engine** for the Docker brain. It scores live walls against a golden map (particle or grid). Production installs do **not** run a separate match HTTP daemon.

The brain loads these modules when `match_backend=embedded` (default). NVIDIA CUDA is the normal path. Without CUDA the same code falls back to CPU — that path is **slow** and only a fallback. Wire a GPU before Live matching or scans.

Particle and grid modes are defined in [Concepts](concepts.md).

```mermaid
flowchart LR
  ha[HA_Integration] -->|HTTPS| brain[Docker_Brain]
  brain -->|in_process| lib[gpu_match_service]
  lib -->|CUDA_or_slow_CPU| result[Transform]
```

## What it sees

The library does not store Home Assistant state. It does not see Valetudo credentials. It sees pixel lists and match parameters.

## Library entry

From the repo (also how the brain calls it):

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path("gpu_match_service").resolve()))
from server import run_match
result = run_match({
    "pixel_size": 5,
    "golden_walls": [[0, 0], [1, 0]],
    "live_walls": [[0, 0], [1, 0]],
    "mode": "particle",
    "force_cpu": False,
})
```

`force_cpu` is for smoke tests only. It is not a substitute for attaching a GPU.

## Optional local HTTP (dev / benches only)

`python3 gpu_match_service/server.py` can still expose HTTP for benches and katalog runs that set `RSB_MATCH_URL`. That is **not** the supported home deploy. Supported deploy: matching inside the brain container ([Deployment](deployment.md)).

Default bench port when you run the server yourself: `8090` (`MAPMATCH_PORT`).

## Health (HTTP smoke only)

When the optional server is running, `GET /health` reports `cuda_ok`. If `cuda_ok` is false, you are on the slow CPU path.

See [Security](../SECURITY.md).
