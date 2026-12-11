# RobotsSecondBrain

RobotsSecondBrain gives a Valetudo vacuum a floor plan, named rooms, and cleaning plans. The usual robot is a Xiaomi Mi Robot V1.

Valetudo is firmware on the vacuum. It replaces the vendor cloud app and publishes the current map on your network. The original robot firmware does not keep that map, those rooms, or a plan for the next run. RobotsSecondBrain keeps them in Home Assistant.

Home Assistant then does the work the robot firmware does not.

**Plan for a GPU.** Map matching (lining up the live scan with your saved floor plan) is heavy. On a CPU it is slow on purpose as a last resort. Wire an NVIDIA GPU to the Docker brain before you rely on Live matching, scans, or frequent rematches. See [Deployment](docs/deployment.md).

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

You need two pieces: the **Docker brain** on a GPU host, and this **integration** in Home Assistant. Map data stays in HA; the brain is replaceable.

1. Start the brain with [Deployment](docs/deployment.md) (Compose, TLS, tokens, GPU). Without a GPU, matching falls back to the CPU and stays slow.
2. Open HACS, then the three dots, then **Custom repositories**.
3. Enter this repository URL. Set the category to **Integration**.
4. Install **RobotsSecondBrain**.
5. Restart Home Assistant.
6. Open Settings → Devices & services → Add integration → **RobotsSecondBrain**.
7. Follow the wizard: brain `https://` URL + tokens, then Valetudo.

To install without HACS, copy `custom_components/robots_second_brain` to `config/custom_components/`. Then restart Home Assistant.

## Setup

The wizard binds the brain and one Valetudo vacuum. Credentials stay in Home Assistant. The card loads with the integration. You do not add a second HACS frontend.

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
- Docker brain, TLS, GPU, and tests: [Deployment](docs/deployment.md).
- Match library (in-brain CUDA): [Match library](docs/gpu-match-service.md).
- What not to publish: [Security](SECURITY.md).
- How to send a change: [Contributing](CONTRIBUTING.md).

