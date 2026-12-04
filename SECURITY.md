# Security

## Component trust

RobotsSecondBrain runs on your network. The chain is Valetudo and Home Assistant, then the integration, then the addon, then the GPU matcher.

You choose the hosts. Do not expose the addon HTTP API on the public internet. Do not expose the GPU matcher on the public internet.

## Secrets

The Valetudo username and password stay in the Home Assistant config entry. The addon must not receive them.

`auth_token` and `bridge_token` are shared secrets between Home Assistant and the addon. Defaults are empty. Set strong values before you bind beyond loopback.

An open bind on `0.0.0.0` or `::` requires a non-empty `auth_token`.

## GPU matcher

The GPU HTTP service has no built-in auth. Only callers that should use it may reach the port. It receives wall and floor pixel lists and match parameters. It never receives Valetudo credentials.

## Maps and privacy

Do not commit a personal floor plan, a live Home Assistant snapshot, or real room labels from your home.

Use `testdata/synthetic/` for public tests. Keep real fixtures under `testdata/private/`. That path is gitignored.

Home Assistant diagnostics redact tokens and passwords. They omit map pixel payloads.
