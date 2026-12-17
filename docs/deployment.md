# Deployment

[Docs home](README.md) · [Architecture](architecture.md) · [Security](../SECURITY.md)

Supported layout: **HACS integration** in Home Assistant + **Docker brain** on a GPU host. There is no Supervisor addon product path. Matching runs **inside** the brain (CUDA when available). CPU-only matching is slow — attach a GPU before Live matching.

Durable golden maps, rooms, and missions live in the Home Assistant Store. The brain is stateless on disk.

## GPU first

Map matching is meant to run on an NVIDIA GPU on the brain host (shared access is fine; do not use exclusive compute mode). Without CUDA the brain still answers on a slow CPU path.

## Start the brain (Compose)

From the repo:

```bash
cd deploy
cp env.example .env   # set RSB_AUTH_TOKEN and RSB_BRIDGE_TOKEN (≥16 chars each)
./scripts/gen-dev-certs.sh brain.example 192.0.2.10
docker compose build
docker compose up -d
curl -k -sS https://127.0.0.1:8443/health
```

TLS files are `deploy/certs/fullchain.pem` and `privkey.pem`, mounted into the container. Replace them with your own certificates when you leave lab self-signed mode. Pass your brain hostname and its LAN address to `gen-dev-certs.sh`. The values in the example (`brain.example`, `192.0.2.10`) are documentation placeholders. `192.0.2.10` belongs to the TEST-NET-1 range reserved for examples.

Compose file: [deploy/docker-compose.yml](../deploy/docker-compose.yml).

## Home Assistant

1. Install the integration from HACS (this repository, category Integration).
2. Add the integration. The wizard asks for the brain `https://…` URL, tokens, then Valetudo.
3. For a self-signed lab cert, disable “Verify TLS certificate” in the wizard/options, or trust your CA in HA.
4. Clear any old `gpu_match_url` — HA does not call a separate match service anymore.

| Option | Meaning |
| --- | --- |
| Brain URL | `https://gpu-host:8443` |
| Access token | Same as `RSB_AUTH_TOKEN` |
| Bridge token | Same as `RSB_BRIDGE_TOKEN` |

## Local smoke without Docker

```bash
export RSB_BRIDGE_TOKEN=dev-bridge-token-16
export RSB_AUTH_TOKEN=dev-access-token-16x
export RSB_ALLOW_INSECURE_HTTP=1
export RSB_BIND_HOST=127.0.0.1 RSB_PORT=8099
export RSB_MATCH_BACKEND=embedded
python3 deploy/brain/run.py
```

## Tests

```bash
python3 scripts/generate_synthetic_fixtures.py
./scripts/run_unit_tests.sh
./scripts/run_ha_tests.sh
./scripts/run_frontend_unit_tests.sh
```

Heavy match tests may still read `RSB_MATCH_URL` for library/HTTP benches against an embedded engine URL. If that variable is missing, those tests skip.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Integration will not load | Brain `/health` over HTTPS, tokens, TLS verify setting |
| Matches take many seconds | No CUDA in the brain container — fix GPU bind |
| `401` from brain | Access token mismatch |
| TLS errors in HA | Self-signed → disable verify or install CA |
