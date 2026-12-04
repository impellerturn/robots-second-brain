# Security

## Component trust

RobotsSecondBrain is a **local automation stack**. Public docs describe only the
logical chain:

**Valetudo + Home Assistant** ↔ **RSB integration** ↔ **RSB addon** ↔ **GPU matching service**

How you place those processes on hosts or networks is your deployment choice.
Do not expose the Addon HTTP API or the GPU matcher to the public internet.

## Secrets

- **Valetudo username/password** stay in the Home Assistant config entry only.
  The Addon must not receive them.
- **Addon `auth_token` / `bridge_token`** are shared secrets between HA and the
  Addon. Leave them empty in defaults; set strong values before binding beyond
  loopback.
- Open bind (`0.0.0.0` / `::`) requires a non-empty `auth_token`.

## GPU matcher

The GPU HTTP service has **no built-in auth**. Treat reachability as the trust
boundary: only components that should call it may reach the port. It receives
wall/floor pixel lists and match parameters, never Valetudo credentials.

## Maps and privacy

Do not commit personal floor plans, live HA snapshots, or real room labels.
Use `testdata/synthetic/` for public tests. Keep real fixtures under
`testdata/private/` (gitignored).

Home Assistant diagnostics redact tokens/passwords and omit map pixel payloads.
