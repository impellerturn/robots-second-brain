# Robots Second Brain — Addon

Hirn für RobotsSecondBrain. Die HA-Integration spricht Valetudo; dieses Addon
orchestriert Match, Routing, Golden/Räume/Missionen.

## Options

| Option | Meaning |
| --- | --- |
| `match_backend` | `remote` (GPU HTTP) oder `embedded` (CPU im Addon) |
| `match_url` | Match-HTTP-URL bei `remote` (vom Betreiber gesetzt) |
| `match_mode` | `particle` oder `grid` |
| `bridge_token` | Shared secret HA ↔ Addon (Pflicht) |
| `auth_token` | Bearer für Addon-HTTP; Pflicht bei Bind `0.0.0.0`/`::` |
| `bind_host` | Default `127.0.0.1` |
| `log_level` | `debug`…`error` |

## Local smoke

```bash
export RSB_STORAGE=/tmp/rsb-data RSB_BIND_HOST=127.0.0.1 RSB_PORT=8099
export RSB_BRIDGE_TOKEN=replace-me RSB_AUTH_TOKEN=replace-me
export RSB_MATCH_BACKEND=embedded
python3 addon_robots_second_brain/run.py
```

Katalog: **F42** (Addon-API), **F41** (Bridge), **F40** (RobotIO), **F43**
(HA-Hände), **F44** (Match-Throttle), **F45** (Zonenabdeckung). Schwere
Match-Tests brauchen `RSB_MATCH_URL` (sonst Skip).
