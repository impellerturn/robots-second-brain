# Contributing

Send a change as a pull request from a fork. The maintainer merges it into `main`.

## Open a pull request

1. Fork [impellerturn/robots-second-brain](https://github.com/impellerturn/robots-second-brain).
2. Create a branch in your fork.
3. Commit the change on that branch.
4. Open a pull request against `main`.

GitHub rejects a direct push to this repository from anyone except the maintainer. GitHub also rejects a force-push to `main`, and it rejects deleting `main`.

## Before you open the pull request

Run the checks that match your change. The commands are in [Deployment](docs/deployment.md).

Do not commit a personal floor plan, a live Home Assistant snapshot, or a secret. Those rules are in [Security](SECURITY.md).

User-facing docs are in English. One page keeps one job. The reading map is in the [docs index](docs/README.md).

Product shape for docs and PRs: **HACS integration + Docker brain**. Do not document the Supervisor addon as supported. Matching runs in the brain; do not revive a separate production match daemon. Follow [AGENTS.md](AGENTS.md) for where code belongs.

