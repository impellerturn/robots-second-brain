# Robots Second Brain addon

RobotsSecondBrain keeps a reference floor plan for a Valetudo vacuum that forgets its map. This addon runs the match, the route, the golden map, the rooms, and the missions. The Home Assistant integration talks to Valetudo.

**Attach a GPU.** Matching expects NVIDIA CUDA (`match_backend=remote` to the GPU service, or CUDA visible to an embedded brain). The CPU fallback is slow. Use it only when the GPU is briefly unavailable, not as the normal install.

## Options

| Option | Meaning |
| --- | --- |
| `match_backend` | `remote` calls the GPU HTTP service (preferred). `embedded` runs the matcher in the addon; without CUDA that path is the slow CPU fallback. |
| `match_url` | Match HTTP base URL when `match_backend` is `remote`. You set it. Point it at a host where `cuda_ok` is true. |
| `match_mode` | `particle` or `grid`. |
| `bridge_token` | Shared secret between Home Assistant and the addon. Required. |
| `auth_token` | Bearer token for addon HTTP. Required when `bind_host` is `0.0.0.0` or `::`. |
| `bind_host` | Default `127.0.0.1`. |
| `log_level` | `debug`, `info`, `warning`, or `error`. |

Local start without Supervisor is in [Deployment](../docs/deployment.md).
