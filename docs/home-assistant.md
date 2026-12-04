# Home Assistant integration

← [Sequences](sequences.md) · [Docs home](README.md) · [GPU match service](gpu-match-service.md) →

## Domain

- Domain id: `robots_second_brain`
- Config flow: Valetudo host + vacuum entity + credentials
- Options: confidence thresholds, early-match flag, **GPU URL**, **GPU mode**
  (`particle` | `grid`)

## Thin integration (hands only)

**Design rule (see root [AGENTS.md](../AGENTS.md)):** brain work lives only in
`rsb_core` / the Addon or `gpu_match_service/`. This integration owns Valetudo
HTTP, HA entities, the Lovelace card, and the bridge — not rematch policy,
routing strategy, or mission logic. **Addon is required** (no `brain_mode`, no
in-process brain). Setup fails if the Addon is unreachable.

Valetudo stays here via `RobotOpsExecutor` / `AddonClient`
(`addon_client.py`, `robot_ops_executor.py`).

| Concern | Owner |
| --- | --- |
| Golden / rooms / transform / missions | Addon volume + state feed |
| Match orchestration (incl. F44 throttle) | Addon `match_backend` → GPU |
| Navigation policy | Addon commands over bridge |
| Valetudo HTTP | Integration only (executor) |
| Editor / UI | Card + WS; payload from Addon `GET /v1/editor` |

Matching that can take time is async HTTP: first the GPU job, then
`POST /v1/compute/match` on the Addon. There is no CPU matcher inside the Home
Assistant process, and no blocking CUDA call on the event loop. Routing, zone
planning, golden rollover, coverage and the editor model use the same compute
API (`route`, `zones`, `golden_rollover`, `coverage`, `coverage_world`,
`editor`, `nav`, `room_goal`, `snap_floor`, `fusion_view`).

## Lovelace card

`www/robots-second-brain-card.js` (served as a frontend module):

- Views: Live / Golden / Overlay
- Room draw / edit / forbidden zones
- Missions UI (history preview only under the Missions tab)
- Mission track (F33): at slice start a Valetudo path baseline is armed; live
  `mission_track_golden_cm` and history `swept_paths` keep only the post-start
  delta (firmware path reset → whole new trail). Idle / no baseline → empty
  live mission track. GoTo paint clears on nav cancel and when the baseline is
  armed.
- Polls `get_editor` on an interval (`refresh_seconds`, default 5)

Dashboard helpers (author setup):

| Entity | Role |
| --- | --- |
| `input_boolean.robotssecondbrain_zonen_debug` | Zone debug overlay |
| `input_boolean.robotssecondbrain_live_matching` | Arm Addon live-matching (F44 throttle decides when) |

## WebSocket & services

The card talks WebSocket commands under the domain prefix (editor, match,
rooms, goto, …). Automations can use services such as:

- `robots_second_brain.save_golden_map`
- `robots_second_brain.match`
- `robots_second_brain.scan_until_matchable`
- `robots_second_brain.clean_rooms` / `navigate_to_room`
- mission CRUD / start / cancel

Exact schemas live in `services.yaml` and `strings.json`.

## Sensors

Per entry, typical entities expose match confidence, `dx` / `dy` / θ, workflow
state, room count, golden presence / previous-golden flag.

## Match chain

```mermaid
flowchart TD
  A[Match requested] --> B{GPU job succeeds?}
  B -->|yes| E[Use GPU result]
  B -->|no| F[Log warning]
  F --> C["Addon /v1/compute/match"]
  E --> G[Save transform]
  C --> G
```

If the Addon is down, setup already refused to load the integration. A later
compute call fails in the open instead of running the search locally.

Default mode is **`particle`**. Set options `gpu_match_mode: grid` for the
older cardinal+fine sweep only.

## Developing the UI vs the matcher

| You change… | Restart needed? |
| --- | --- |
| `gpu_match_service/` algorithm | Deploy service only — **no** HA core restart |
| `gpu_match_client.py` / coordinator | HA core / integration reload |
| Card JS | Frontend cache bust / hard reload |

See [Deployment](deployment.md) and root [AGENTS.md](../AGENTS.md).
