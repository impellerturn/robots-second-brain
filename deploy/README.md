# Docker brain deploy

Supported way to run the RobotsSecondBrain brain.

- Compose: [docker-compose.yml](docker-compose.yml)
- Entrypoint: [brain/run.py](brain/run.py) (TLS in-process, mandatory tokens, stateless)
- Operator steps: [docs/deployment.md](../docs/deployment.md)
- Security: [SECURITY.md](../SECURITY.md)

Generate lab certificates with `scripts/gen-dev-certs.sh`. Put tokens in `.env` (see `env.example`). Attach an NVIDIA GPU; without CUDA, matching is slow on purpose.
