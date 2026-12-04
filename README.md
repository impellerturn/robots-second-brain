# RobotsSecondBrain

RobotsSecondBrain gives a Valetudo vacuum a floor plan, named rooms, and cleaning plans. The usual robot is a Xiaomi Mi Robot V1.

Valetudo is firmware on the vacuum. It replaces the vendor cloud app and publishes the current map on your network. The original robot firmware does not keep that map, those rooms, or a plan for the next run. RobotsSecondBrain keeps them in Home Assistant.

Home Assistant then does the work the robot firmware does not.

- A reference map. You save one floor plan and draw rooms on it. The next time the robot maps, RobotsSecondBrain finds how the new map shifted and rotated, and moves your rooms with it. You can step back to the previous reference map.
- Keep-out areas. A room can be marked so the robot does not clean it and does not drive across it.
- A drive to a named room. After a restart the robot has no map of its own, so it cannot head for "the office". RobotsSecondBrain finds a path on free floor and sends that path as drive-to-point commands. Then it starts the clean.
- The card. It shows the reference map, the live map, and both on top of each other. You see the robot and the planned route on your reference map.
- Mission control. A mission is a named list of rooms. You start it, pause it, and resume it. You can put it on a schedule, and you can skip holidays. The card shows which rooms are done.
- Several robots. Each vacuum is one asset, with its own map match. One mission can split the rooms across those robots.

| Overlay | Reference map | Live map |
| --- | --- | --- |
| ![Overlay of the reference map and live walls](docs/images/card-overlay.png) | ![Reference map with rooms](docs/images/card-golden.png) | ![Live map](docs/images/card-live.png) |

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
- How to send a change: [Contributing](CONTRIBUTING.md).
