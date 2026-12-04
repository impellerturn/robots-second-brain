# Concepts

[Docs home](README.md) · [Architecture](architecture.md)

The two times you run a match are in the [README](../README.md). This page names the objects those steps use.

## The problem

A Xiaomi Mi Robot V1 class robot does not keep a map between sessions. After a mapping run, Valetudo exposes a new live map.

Three things change.

- The origin can shift.
- The map can rotate by about 0°, 90°, 180°, or 270°. Those are the wall-align angles.
- A small extra shift and rotation can remain around the dock.

A zone drawn on the previous coordinates misses on the new map.

## Golden map

The golden map is the reference you keep. It holds walls, floor, the charger, your room polygons, and forbidden zones.

Home Assistant stores it under `robots_second_brain.<entry_id>`. The robot does not store it.

`save_golden_map` updates it. The addon matches the old golden map onto the new map and moves the rooms. Home Assistant writes storage only after that answer. A failed match leaves the previous golden map in place.

## Live map

The live map is the map Valetudo exposes over HTTP now. It grows while the robot explores. A match is often weak at the start of a session. It gets stronger as walls fill in.

## Transform

A rigid 2D transform maps golden centimetres to live centimetres.

\[
\begin{pmatrix}x'\\y'\end{pmatrix}
=
R(\theta)
\begin{pmatrix}x\\y\end{pmatrix}
+
\begin{pmatrix}d_x\\d_y\end{pmatrix}
\]

Stored fields are `dx_cm`, `dy_cm`, `theta_rad`, and `confidence`.

Confidence is the minimum of the golden-to-live score and the live-to-golden score. Each score is a likelihood field, as in Olson CSM. The matcher smears one map's walls with a Gaussian kernel. Sigma is about 1.5 px. It looks up the other map's wall samples on that field. The golden field stays cached across rematches. The live field is built only for the final symmetric score.

The lower score wins. A small live map does not pass when only one direction matches.

```mermaid
flowchart LR
  G[Golden walls / rooms] -->|R theta + t| L[Live frame]
  L -->|inverse| G
```

## Wall-align angles

Valetudo snaps map orientation to walls. The matchers search multiples of 90°.

| Mode | How phi is handled |
| --- | --- |
| Grid, `mode=grid` | Score 0°, 90°, 180°, and 270°. Then score a fine window of ±10° around the winner. |
| Particle, `mode=particle` | About 90% of particles start near 0°, 90°, 180°, or 270°. When both maps have a charger, particles also start on dock-to-dock anchors. A translation lattice covers partial scans. |

Details are in the [GPU match service](gpu-match-service.md).

## Rooms and Valetudo zones

You edit polygons on the golden map. Valetudo zone cleaning wants axis-aligned rectangles in live coordinates.

The addon turns each polygon into live rectangles with `POST /v1/compute/zones`. Home Assistant sends those rectangles as a Valetudo zone clean. Finished-zone coverage uses `POST /v1/compute/coverage`.

The rectangle step is coarse.

1. Rotate and shift the polygon into live coordinates.
2. Build the bounding rectangle.
3. Inflate it by up to 50 cm. The field is `slack_cm`.
4. Snap the edges to a grid. The default `snap_cm` is 25 cm.

A clean that runs a few centimetres past the golden zone, up to about 50 cm, is accepted.
