# Concepts

[Docs home](README.md) · [Architecture](architecture.md)

This page names the objects the card and the services use. The product list is in the [README](../README.md).

## The problem

Valetudo is the firmware on the robot. It serves the map over HTTP. A Xiaomi Mi Robot V1 does not keep that map between sessions. After a mapping run, Valetudo exposes a new live map.

Three things change.

- The origin can shift.
- The map can rotate by about 0°, 90°, 180°, or 270°. Those are the wall-align angles.
- A small extra shift and rotation can remain around the dock.

A room drawn on the previous coordinates misses on the new map.

## Golden map

The golden map is the reference you keep. It holds walls, floor, the charger, your room polygons, and forbidden zones.

Home Assistant stores it under `robots_second_brain.<entry_id>`. The robot does not store it.

`save_golden_map` updates it. The brain matches the old golden map onto the new map and moves the rooms. Home Assistant writes the Store only after that answer. A failed match leaves the previous golden map in place. The brain does not keep a durable copy on disk.

## Live map

The live map is the map Valetudo exposes over HTTP now. It grows while the robot explores. A match is often weak at the start of a session. It gets stronger as walls fill in.

## Transform

A transform turns a point on the golden map into a point on the live map. Take the golden point, rotate it, then shift it.

$$
\begin{pmatrix} x' \\\\ y' \end{pmatrix} = R(\theta) \begin{pmatrix} x \\\\ y \end{pmatrix} + \begin{pmatrix} d_x \\\\ d_y \end{pmatrix}
$$

$(x, y)$ is a point on the golden map, in centimetres. $(x', y')$ is the same point on the live map. $R(\theta)$ is the rotation. $\theta$ is the angle. $d_x$ and $d_y$ are the shift.

Stored fields are `dx_cm`, `dy_cm`, `theta_rad`, and `confidence`. `theta_rad` is $\theta$ in radians.

Confidence asks both directions. Do the golden walls land on the live walls? Do the live walls land on the golden walls? The lower score wins. A small live map does not pass when only one direction matches.

Each score is a likelihood field. The matcher blurs the walls by about 1.5 pixels, so a wall a few centimetres off still counts. The blur falls off smoothly around each wall. The golden blur stays cached across rematches. The live blur is built only for the final score.

```mermaid
flowchart LR
  G[Golden walls / rooms] -->|R theta + t| L[Live frame]
  L -->|inverse| G
```

## Wall-align angles

Valetudo snaps the map to the walls. The useful rotations are 0°, 90°, 180°, and 270°. Two matchers search those angles. You pick one with `match_mode`.

Grid mode tries those four angles, then a window of ±10° around the winner.

Particle mode keeps many guesses at once. One particle is one guess. The guess has a shift and a rotation. The matcher scores every particle against the walls and keeps the better ones. About 90% of the particles start near 0°, 90°, 180°, or 270°. If both maps show the charger, some particles start from the two chargers as the same point. Other particles sit on a grid across the golden map, so a partial scan can still land in the right room.

| Mode | How the rotation is searched |
| --- | --- |
| Grid, `mode=grid` | Four wall angles, then ±10° around the winner. |
| Particle, `mode=particle` | Many particles. Most start on the four wall angles. |

Particle scoring is GPU work inside the Docker brain. On CPU alone a full particle run is slow; treat that as a fallback, not the normal setup. Details are in the [match library](gpu-match-service.md).

## Rooms and Valetudo zones

You edit polygons on the golden map. A Valetudo zone is the rectangle the robot accepts for a clean. The sides of that rectangle stay parallel to the live map axes.

The brain turns each polygon into live rectangles with `POST /v1/compute/zones`. Home Assistant sends those rectangles as a Valetudo zone clean. Finished-zone coverage uses `POST /v1/compute/coverage`.

The rectangle step is coarse.

1. Rotate and shift the polygon into live coordinates.
2. Build the bounding rectangle.
3. Inflate it by up to 50 cm. The field is `slack_cm`.
4. Snap the edges to a grid. The default `snap_cm` is 25 cm.

A clean that runs a few centimetres past the golden zone, up to about 50 cm, is accepted.
