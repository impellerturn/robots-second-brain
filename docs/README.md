# RobotsSecondBrain documentation

Install from the root [README](../README.md). Stay here when you need one topic in full.

Supported product shape: **HACS integration** + **Docker brain** (TLS, tokens, GPU). No Supervisor addon. Matching runs inside the brain.

| Doc | What you get |
| --- | --- |
| [Concepts](concepts.md) | Golden map, live map, transform, wall-align angles, rooms |
| [Architecture](architecture.md) | Components, ownership, trust boundaries, code map |
| [Data flow](data-flow.md) | Map pixels, match path, where data persists |
| [Sequences](sequences.md) | Time order for match, scan, and clean |
| [Home Assistant](home-assistant.md) | Wizard, card, services, sensors |
| [Match library](gpu-match-service.md) | In-process CUDA/CPU match engine (not a prod daemon) |
| [Deployment](deployment.md) | Compose brain, TLS, GPU first, tests, troubleshooting |
| [Security](../SECURITY.md) | Tokens, TLS, secrets, privacy |
