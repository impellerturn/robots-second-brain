# Robots Second Brain Addon

Supervisor addon that runs the RSB brain (`rsb_core`).

Install via Home Assistant Supervisor from this repository folder (local addon)
or your published addon store entry. Set **bridge_token**, **auth_token**, and
(when `match_backend=remote`) **match_url** before use — defaults are empty on
purpose.

Valetudo credentials stay in the HA integration, not here.

See [DOCS.md](DOCS.md), [../docs/deployment.md](../docs/deployment.md), and
[../SECURITY.md](../SECURITY.md).
