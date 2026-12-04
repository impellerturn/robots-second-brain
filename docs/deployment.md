# Deployment

[GPU match service](gpu-match-service.md) · [Docs home](README.md) · [Architecture](architecture.md)

These steps place the processes. They do not describe a home network.

Install the integration and the card from the [README](../README.md).

## Start the addon

The addon folder is `addon_robots_second_brain/`. It is a Supervisor addon. It runs `rsb_core/`.

Valetudo credentials stay in the integration. Addon options are in [DOCS.md](../addon_robots_second_brain/DOCS.md).

Local smoke, without Supervisor:

```bash
export RSB_STORAGE=/tmp/rsb-data RSB_BIND_HOST=127.0.0.1 RSB_PORT=8099
export RSB_BRIDGE_TOKEN=replace-me RSB_AUTH_TOKEN=replace-me
export RSB_MATCH_BACKEND=embedded
python3 addon_robots_second_brain/run.py
```

For a remote matcher, also set `RSB_MATCH_URL` to the GPU base URL, for example `http://127.0.0.1:8090`.

On the integration, set these options.

| Option | Meaning |
| --- | --- |
| `addon_url` | Addon base URL. Example: `http://127.0.0.1:8099`. Required. |
| `addon_token` and `bridge_token` | Auth between Home Assistant and the addon. Set both yourself. |

## Dashboard helpers

Create two `input_boolean` helpers. Put the tiles next to each other.

- Zone debug. Set it as `zone_debug_entity` on the card.
- Live matching. The default entity id is `input_boolean.robotssecondbrain_live_matching`.

## GPU matcher

You need an NVIDIA driver and a CUDA toolkit that match the card. You need Python with `numpy` and `pycuda`. The HTTP port is commonly `8090`.

Start and API are in the [GPU match service](gpu-match-service.md). Point addon `match_url` and integration `gpu_match_url` at that base URL.

Health check:

```bash
curl -sS "$RSB_MATCH_URL/health"
```

Expect `cuda_ok` true when CUDA loads.

Keep the matcher off the public internet. It has no built-in auth.

Matcher-only edits do not need a Home Assistant core restart. Restart the match service, run Match or a scan, and read the overlay. Agent rules for that loop are in [AGENTS.md](../AGENTS.md).

## Tests

```bash
python3 scripts/generate_synthetic_fixtures.py
./scripts/run_unit_tests.sh
./scripts/run_ha_tests.sh
./scripts/run_frontend_unit_tests.sh
```

`run_ha_tests.sh` needs the repo virtualenv `.venv-ha`. Heavy match tests read `RSB_MATCH_URL`. If that variable is missing, those tests skip.

```bash
export RSB_MATCH_URL=http://127.0.0.1:8091
```

`tests/fixture_paths.py` uses `testdata/private/<name>` when that golden map exists. Otherwise it uses `testdata/synthetic/<name>`.

Regenerate the README card pictures from the synthetic full map.

```bash
python3 scripts/build_card_showcase_payload.py
```

Then, in `frontend`, run:

```bash
RSB_SCREENSHOTS=1 npx playwright test --config=playwright.screenshots.config.js
```

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Match never uses the GPU | `gpu_match_url`, addon `match_url`, the route to the service, and `/health`. The addon still answers `/v1/compute/match`. |
| Integration will not load | Addon health at `addon_url`. There is no Home Assistant-only mode. |
| `cuda_ok` is false | Driver, `LD_LIBRARY_PATH`, and PyCUDA on the GPU host. |
| The card lags with Live matching on | Turn the helper off. A particle run costs more than an idle poll. |
| Overlay is still wrong after a matcher restart | Hard-reload Lovelace. Confirm job `mode` and `backend` in the logs. |
