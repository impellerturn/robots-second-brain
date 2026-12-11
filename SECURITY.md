# Security

## Component trust

RobotsSecondBrain runs on your network. The chain is Valetudo and Home Assistant, then the HACS integration, then the **Docker brain** (TLS). Map matching runs inside the brain (NVIDIA CUDA when available).

You choose the hosts. Do not expose the brain API on the public internet.

## Secrets

The Valetudo username and password stay in the Home Assistant config entry. The brain must not receive them.

`RSB_AUTH_TOKEN` (Bearer access token) and `RSB_BRIDGE_TOKEN` are shared secrets between Home Assistant and the brain. Both are required and must be long random values (at least 16 characters). Put them in Compose env / secrets and in the integration wizard — never in git.

## TLS

The supported brain URL scheme is **https://**. TLS terminates **in the brain process** (`RSB_TLS_CERT` / `RSB_TLS_KEY`). Klartext `http://` is only for loopback smoke tests (`RSB_ALLOW_INSECURE_HTTP=1`).

For a self-signed lab certificate, turn off “Verify TLS certificate” in the integration options, or install your CA into Home Assistant.

## Stateless brain

Golden maps, rooms, and missions are durable only in the Home Assistant Store. The brain keeps at most ephemeral RAM state. You can replace or redeploy the container without losing floor plans.

## Matching / GPU

Matching expects a GPU on the brain host. Without CUDA the brain falls back to a **slow CPU** path — wire NVIDIA before you rely on Live matching. There is no separate public match HTTP service in the supported deploy.

## Maps and privacy

Do not commit a personal floor plan, a live Home Assistant snapshot, or real room labels from your home.

Use `testdata/synthetic/` for public tests. Keep real fixtures under `testdata/private/`. That path is gitignored.

Home Assistant diagnostics redact tokens and passwords. They omit map pixel payloads.
