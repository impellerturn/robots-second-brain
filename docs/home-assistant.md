# Home Assistant integration

[Sequences](sequences.md) · [Docs home](README.md) · [Deployment](deployment.md) · [Match library](gpu-match-service.md)

Who owns match, routing, and storage is in [Architecture](architecture.md).

## Domain

- Domain id: `robots_second_brain`.
- Install from HACS. The brain must already be reachable over **HTTPS** with tokens ([Deployment](deployment.md)).
- Config flow (wizard): intro → brain URL / access token / bridge token / TLS verify → Valetudo vacuum + host + credentials.
- Options: brain URL and tokens, TLS verify, confidence thresholds, early-match flag, `gpu_match_mode` (`particle` or `grid`, default `particle`).
- There is no supported `gpu_match_url` path. Matching runs only in the brain. Attach a GPU there; CPU-only matching is slow.

Durable golden maps, rooms, and missions live in the Home Assistant Store for the config entry. The brain does not keep them on disk.

## Lovelace card

The file is `www/robots-second-brain-card.js`. Home Assistant serves it as a frontend module.

The card has three map views: Live, Golden, and Overlay.

You can draw a room, edit corners, and mark a forbidden zone. The Missions tab shows mission controls. History preview stays on that tab.

At the start of a mission slice the card arms a Valetudo path baseline. `mission_track_golden_cm` and history `swept_paths` keep only the path after that start. If the firmware resets the path, the new trail is the whole path. Idle, or no baseline, means an empty live mission track. GoTo paint clears when you cancel navigation and when a baseline is armed.

The card polls `get_editor` every `refresh_seconds`. The default is 5.

| Entity | Role |
| --- | --- |
| `input_boolean.robotssecondbrain_zonen_debug` | Zone debug overlay. Set it as `zone_debug_entity` on the card. |
| `input_boolean.robotssecondbrain_live_matching` | Arms live matching. The **brain** decides when a rematch runs. Leave it off until CUDA works. |

## Services

Automations call these services. Schemas are in `services.yaml` and `strings.json`.

| Service | Purpose |
| --- | --- |
| `robots_second_brain.save_golden_map` | Save or update the golden map (HA Store). |
| `robots_second_brain.revert_golden_map` | Swap back to the previous golden map. |
| `robots_second_brain.match` | Match the live map via the brain; store the transform in HA. |
| `robots_second_brain.set_rooms` | Replace all rooms. |
| `robots_second_brain.upsert_room` | Create or change one room. |
| `robots_second_brain.rename_room` | Rename one room. |
| `robots_second_brain.remove_room` | Delete one room. |
| `robots_second_brain.clean_rooms` | Match if needed, build rectangles, run zone cleaning. |
| `robots_second_brain.navigate_to_room` | GoTo chain to the room on the live map. |
| `robots_second_brain.navigate_to_point` | GoTo chain to one point. |
| `robots_second_brain.cancel_navigation` | Cancel navigation or a scan. |
| `robots_second_brain.return_to_dock` | Drive back to the charger. |
| `robots_second_brain.pause_action` | Pause navigation, a scan, or cleaning. |
| `robots_second_brain.resume_action` | Resume a paused action. |
| `robots_second_brain.scan_until_matchable` | Search run. Up to 2 minutes of cleaning, then free-floor GoTo. Stop at 10 minutes. |
| `robots_second_brain.start_post_map_workflow` | Start a full clean. |

`set_zones` does the same work as `set_rooms`. `clean_zones` does the same work as `clean_rooms`.

Room coordinates in service data are centimetres on the golden map.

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

A rectangle still works.

```yaml
action: robots_second_brain.upsert_room
data:
  name: hall
  rectangle: [1700, 2000, 2200, 2500]
```

One post-map automation is four steps.

1. Call `start_post_map_workflow`, or `vacuum.start`.
2. Wait until the vacuum is `docked`.
3. Call `match`.
4. When the match-agreement sensor is high enough, call `clean_rooms`.

## Drive to a room

After a restart the V1 has no map. It cannot drive straight to a room name. GoTo is the Valetudo command that drives the robot to one point. A zone clean is the Valetudo command that cleans rectangles. Zone cleaning starts only when the robot can already reach the zone.

`navigate_to_room`, and `clean_rooms` with `navigate: true`, do this.

1. A live map and a match must already exist.
2. The brain searches free floor for a path to the room center. A missing path is a normal failure. The path does not cut through walls.
3. The path becomes GoTo waypoints about 120 cm apart. On a clear stretch they stay at least 70 cm apart.
4. The integration sends one point, waits for arrival, then sends the next point.
5. Zone cleaning starts after the last arrival.

## Sensors

Each config entry exposes these sensors.

- Match confidence.
- Shift X, shift Y, and rotation.
- Session phase.
- Room count.
- Whether a golden map is stored.
- Whether a previous golden map is stored.
- When the golden map was updated.
- A voice status string.

## What to restart

| You change | Restart |
| --- | --- |
| `gpu_match_service/` algorithm | Restart the **brain** container/process only. Do not restart Home Assistant core. |
| Integration Python / options | Reload the integration, or restart Home Assistant core. |
| Card JavaScript | Hard-reload the frontend. |

Match failure order is in [Architecture](architecture.md).
