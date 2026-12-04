# RobotsSecondBrain

RobotsSecondBrain keeps a reference floor plan for a vacuum that forgets its map. The usual robot is a Xiaomi Mi Robot V1.

The robot runs Valetudo. Valetudo is firmware on the vacuum. It replaces the vendor cloud app and publishes the current map on your network.

After a mapping run the home looks the same. The coordinates are not the same. A room you drew yesterday misses today.

This project stores one golden map. It finds the shift and the rotation of the new live map. It sends your rooms in that frame.

Use it in either of these cases.

- The mapping run has finished. Match the maps, store the transform, and send the zones.
- A full clean is still running. When agreement is high enough, stop the full clean and send the zones. Turn this on in the integration settings.

Everyday cleaning with no mapping run is out of scope.

The Lovelace card draws the rooms and shows the live match. These pictures use the synthetic home in `testdata/synthetic/full_map`. They are not a real dwelling.

| Overlay | Reference map | Live map |
| --- | --- | --- |
| ![Overlay of the reference map and live walls](docs/images/card-overlay.png) | ![Reference map with rooms](docs/images/card-golden.png) | ![Live map](docs/images/card-live.png) |

On the card you can:

- Save and update the golden map.
- Draw rooms, move corners, and mark a keep-out.
- Match the live map and see the robot on the golden map.
- Drive to a room and clean it.
- See the planned route on the golden map.

## Install

The addon must be running. The integration does not load without it.

1. Open HACS, then the three dots, then **Custom repositories**.
2. Enter this repository URL. Set the category to **Integration**.
3. Install **RobotsSecondBrain**.
4. Restart Home Assistant.
5. Open Settings, then Devices & services, then Add integration, then **RobotsSecondBrain**.

To install without HACS, copy `custom_components/robots_second_brain` to `config/custom_components/`. Then restart Home Assistant.

Start the addon with the steps in [Deployment](docs/deployment.md).

## Setup

In the config flow, set four fields.

- The vacuum entity, for example `vacuum.valetudo_mi_robot_v1`.
- The Valetudo host. Use an IP or a hostname.
- The Valetudo user.
- The Valetudo password.

The integration checks that the Valetudo map answers when you create the entry. The card loads with the integration. You do not add a second HACS frontend.

Add this card on a dashboard.

```yaml
type: custom:robots-second-brain-card
# entry_id: optional, otherwise the first instance
refresh_seconds: 5
```

## Read next

- Terms for golden map, live map, and rooms: [Concepts](docs/concepts.md).
- Who talks to whom: [Architecture](docs/architecture.md).
- Services, sensors, and driving to a room: [Home Assistant integration](docs/home-assistant.md).
- Addon, GPU matcher, and tests: [Deployment](docs/deployment.md).
- What not to publish: [Security](SECURITY.md).
