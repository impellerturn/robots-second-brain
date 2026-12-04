# RobotsSecondBrain

Home Assistant support for Valetudo vacuums **without a persistent map** —
typically the Xiaomi Mi Robot V1. Golden map, rooms, navigation and workflows.

**Design rule:** Brain work lives in the **addon / `rsb_core`** or
**`gpu_match_service/`**. The HA integration does **only** Valetudo communication,
HA entities and the UI/bridge. Agent details: [`AGENTS.md`](AGENTS.md).

Logical chain:

**Valetudo + Home Assistant** ↔ **RSB Integration** ↔ **RSB Addon** ↔ **GPU matching service**

The **addon** orchestrates routing, matching (when and why), the golden map, rooms,
missions and zone coverage (`rsb_core/` + `addon_robots_second_brain/`). The optional
**GPU service** (`gpu_match_service/`) runs scan matching. Valetudo secrets stay in
the integration. How you reach the pieces on your own network is up to you — this
repo does not describe a home-network layout. See also [`SECURITY.md`](SECURITY.md).

The **addon is required**. The integration does not load without a reachable addon.
There is no `brain_mode` and no second copy of the algorithms inside Home Assistant.
Pathfinding, the CPU matcher, the zone planner, golden update, editor math and zone
coverage live only in `rsb_core` (the addon runs it) or in the GPU service.
Catalog F40–F45.

**Architecture, data flow and sequence diagrams:** → [`docs/`](docs/README.md)

The Lovelace card speaks English unless Home Assistant’s locale starts with `de`.
German is a locale, not the source language.

## What this is for

The V1 does not store stable room segments. After a mapping run the home looks
similar, but the coordinates are not exactly the same. This integration keeps a
golden map as the reference, finds the shift and rotation against the live map,
and converts zones into that frame.

**Intended workflows:**

1. **After mapping** — full clean / mapping run finished → match → store the transform → send zones.
2. **During the run** — once agreement is high enough, stop the full clean and send zones (option in the integration settings).

**Not included:** everyday cleaning with no mapping run at all.

## Installation (HACS)

1. HACS → three dots → **Custom repositories**
2. Enter the repository URL, category **Integration**
3. Install **RobotsSecondBrain**
4. Restart Home Assistant
5. Settings → Devices & services → Add integration → **RobotsSecondBrain**

Manual: copy `custom_components/robots_second_brain` to
`config/custom_components/`, then restart.

## Setup

In the config flow:

- Vacuum entity (for example `vacuum.valetudo_mi_robot_v1`)
- Valetudo host (IP), user, password — for map download and zone cleaning over HTTP

The integration checks that the Valetudo map is reachable when you create the entry.
The Lovelace card loads automatically (no separate HACS frontend).

## Lovelace card (rooms + live matching)

Dashboard → add card → **RobotsSecondBrain**
(`custom:robots-second-brain-card`).

You can:

- save and update the golden map
- draw rooms as polygons, select them, drag corners, save or delete
- match live and see **where the robot is estimated on the golden map**
  (live pose from the vacuum, mapped back through the current transform)
- **drive to and clean** one room or all rooms
- see the planned GoTo route on the golden map

The pictures show the card on the synthetic home from `testdata/synthetic/full_map`. Rooms, walls and the known alignment come from that fixture. It is not a real dwelling.

| Overlay | Reference map | Live map |
| --- | --- | --- |
| ![Overlay of the reference map and live walls](docs/images/card-overlay.png) | ![Reference map with rooms](docs/images/card-golden.png) | ![Live map](docs/images/card-live.png) |

Regenerate with `python3 scripts/build_card_showcase_payload.py`, then in `frontend` run `RSB_SCREENSHOTS=1 npx playwright test --config=playwright.screenshots.config.js`.

```yaml
type: custom:robots-second-brain-card
# entry_id: optional, otherwise the first instance
refresh_seconds: 5
```

## Navigation (GoTo in segments)

After a restart the V1 has no map, so it cannot “just drive to room X”. Zone cleaning
only helps once the robot can already reach the zone. The integration waits for the
drive, and the addon does the path search:

1. A live map and a match must exist (mapping run / full clean in the session).
2. The addon searches the drivable floor (freespace) for a path to the room center (A*).
   A missing freespace path is a normal failure — there is no straight cut through walls.
3. The path is split into GoTo waypoints (about 80 cm apart).
4. The integration sends the points to Valetudo one by one and waits for arrival each time.
5. Only then does zone cleaning start for that room.

Services: `navigate_to_room`, `cancel_navigation`, and `clean_rooms` with
`navigate: true` (the default).

## Golden map and rooms

You save and update the golden map with the same service: `save_golden_map`.

**First save:** the current Valetudo map becomes the golden map.

**Update:** the addon matches the **old** golden map onto the **new** map and
moves every room and other golden asset into the new coordinate system. The
integration writes the result only after that. This is **atomic**: if matching or
saving fails, the previous golden data stays as it was. With `keep_rooms: false`
the new map is committed without carrying rooms over.

You draw rooms as **free shapes (polygons)** on the golden map. The robot receives
only **rectangles** when it cleans. The conversion stays deliberately coarse:

1. Rotate and shift the polygon into live coordinates
2. Build the bounding rectangle
3. Inflate it by up to **50 cm** (`slack_cm`)
4. Snap edges to a coarse grid (`snap_cm`, default 25 cm)

Cleaning a few centimeters (up to about 50 cm) past the golden zone is acceptable.
That does not need fine sampling or puzzle tiles.

## Services

| Service | Purpose |
|---------|--------|
| `robots_second_brain.save_golden_map` | Save or update the golden map |
| `robots_second_brain.match` | Match the live map against the golden map |
| `robots_second_brain.set_rooms` | Replace all rooms (polygons) |
| `robots_second_brain.upsert_room` | Create or change one room |
| `robots_second_brain.remove_room` | Delete a room |
| `robots_second_brain.clean_rooms` | Match if needed, shapes to rectangles, zone cleaning |
| `robots_second_brain.navigate_to_room` | GoTo chain to the room on the live map |
| `robots_second_brain.cancel_navigation` | Cancel navigation or a scan |
| `robots_second_brain.scan_until_matchable` | Search run: 2 min cleaning, then GoTo freespace (10 min max) |
| `robots_second_brain.start_post_map_workflow` | Start a full clean (start of workflow 1) |

Legacy aliases: `set_zones` / `clean_zones` do the same as the room services.

Example room as a polygon (coordinates are **centimeters on the golden map**):

```yaml
action: robots_second_brain.upsert_room
data:
  name: office
  label: Office
  iterations: 1
  slack_cm: 50
  polygon:
    - [1800, 2100]
    - [2100, 2100]
    - [2100, 2400]
    - [1850, 2450]
```

The rectangle shortcut still works:

```yaml
action: robots_second_brain.upsert_room
data:
  name: hall
  rectangle: [1700, 2000, 2200, 2500]
```

Typical workflow 1 in an automation:

1. `start_post_map_workflow` (or `vacuum.start`)
2. Wait until the vacuum is `docked`
3. `match`
4. When the match-agreement sensor is high enough → `clean_rooms`

## Sensors

Each instance exposes, among others: match agreement, shift X/Y, rotation,
workflow status, zone count, and whether a golden map is stored.

The golden map and zones live in HA storage (`robots_second_brain.<entry_id>`),
not in an external service.

## GPU scan match (optional)

Details: [`docs/gpu-match-service.md`](docs/gpu-match-service.md).
Setup interfaces: [`docs/deployment.md`](docs/deployment.md).

The optional `gpu_match_service/` exposes an HTTP API for scan matching.
You set the URL and port in the addon and integration options
(`match_url` / `gpu_match_url`). An explicit match is sent asynchronously to
`/v1/jobs`. If that service is down, the addon computes the match
(`POST /v1/compute/match`). Home Assistant itself has no matcher.

Dashboard: the **Live matching** switch
(`input_boolean.robotssecondbrain_live_matching`) next to **zone debug**.
Only while it is on does a card poll rematch when the live-map nonce changes.

The default mode is **`particle`** (F27). Alternative: option
`gpu_match_mode: grid` (F26 fine search). Matcher changes do not need a
Home Assistant core restart as long as only the GPU service is restarted.

## Layout (for development)

```
rsb_core/                                 # brain: pathfinding, zones, coverage, compute API
addon_robots_second_brain/               # Supervisor addon, runs rsb_core
custom_components/robots_second_brain/   # HA hands: Valetudo, entities, card, calls into the addon
gpu_match_service/                        # optional GPU match HTTP API
docs/                                     # architecture / data flow / sequences
testdata/synthetic/                       # public synthetic map fixtures
tests/                                    # unit and catalog tests against rsb_core (+ optional GPU via RSB_MATCH_URL)
tests/ha/                                 # HA integration tests (marker ha)
scripts/                                  # generator, bench, test runners
requirements-test.txt                     # light .venv (without HA)
requirements-ha-test.txt                  # .venv-ha including pytest-homeassistant
hacs.json
README.md
AGENTS.md
SECURITY.md
```

## Local development

Two separate virtualenvs **inside the repo only** (gitignored), nothing system-wide:

```bash
# Unit + catalog (no Home Assistant, no frontend browser)
./scripts/run_unit_tests.sh

# Create the HA harness once in the repo (.venv-ha, pin pytest-homeassistant==2026.11.1)
./scripts/bootstrap_ha_test_venv.sh
./scripts/run_ha_tests.sh

# Lovelace card: Vitest (jsdom) + Playwright harness (frontend/node_modules)
./scripts/bootstrap_frontend_test_env.sh
./scripts/run_frontend_unit_tests.sh
./scripts/run_frontend_e2e_tests.sh

# Feature e2e F01–F11 locally (FakeApi + card harness, no robot or deploy)
./scripts/run_feature_e2e.sh
```

See also `tests/FEATURE_E2E.md`.

Policy: if HA tests (`@pytest.mark.ha`) are collected and
`pytest-homeassistant` is missing, **the run fails**. Skip only with the
explicit flag `--skip-ha` (`./scripts/run_unit_tests.sh` sets that itself).
Frontend catalog IDs live in `tests/katalog_frontend_ids.py` and run through the
frontend scripts, not the unit runner.

The matching baseline aligns at the dock first, then measures wall overlap
(minimum forward and backward). The fine theta grid and the particle filter run
on the GPU API. If it is down, the CPU matcher in the addon computes the same
thing. Heavy catalog cases (F26–F30) use the URL from `RSB_MATCH_URL` /
`RSB_MATCH_URL_TEST` (missing URL → skip). Pathfinding and zones go through
`rsb_core`.

## Test maps

Public fixtures live under `testdata/synthetic/` (generator:
`scripts/generate_synthetic_fixtures.py`). Personal Valetudo maps do not belong
in the public repo — locally they can sit under `testdata/private/` (gitignored).
For a first golden map on your own system, call `save_golden_map` after a good
mapping run.
