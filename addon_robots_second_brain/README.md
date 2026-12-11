# Robots Second Brain addon

This Supervisor addon runs the RobotsSecondBrain brain in `rsb_core`. Valetudo credentials stay in the Home Assistant integration.

Install the folder as a local addon, or from your addon store. Set `bridge_token` and `auth_token` before use. Wire a GPU: set `match_backend` to `remote` and `match_url` to a CUDA match host, or run where the addon can use CUDA. Without a GPU, matching falls back to a slow CPU path. Defaults for the match URL are empty on purpose so you notice the gap.

Options are in [DOCS.md](DOCS.md). Start steps are in [Deployment](../docs/deployment.md). Credential rules are in [Security](../SECURITY.md).
