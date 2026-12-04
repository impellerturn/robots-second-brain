# Concepts

← [Docs home](README.md) · [Architecture](architecture.md) →

## The problem

Some Valetudo-capable robots (notably early Xiaomi V1-class devices) do **not**
persist a map between sessions. After a mapping / full-clean run you get a new
“live” map that looks like the same apartment, but:

- the origin may have shifted,
- the whole map may be rotated by roughly **0° / 90° / 180° / 270°** (wall
  alignment),
- and small residual rotation/translation remain around the dock.

If you draw rooms on yesterday’s coordinates, today’s zone clean will miss.

## Golden map

The **golden map** is the reference Valetudo map you trust: walls, floor,
charger, and (in HA storage) your room polygons and forbidden zones.

- Stored inside Home Assistant (`robots_second_brain.<entry_id>`), not on the
  robot.
- Updated deliberately via `save_golden_map`. The Addon matches the old golden
  onto the new map and remaps rooms; Home Assistant commits storage only after
  that answer. A failed match leaves the previous golden untouched.

## Live map

The **live map** is whatever Valetudo currently exposes over HTTP. It grows as
the robot explores. Match quality is often weak early in a session and rises as
walls fill in.

## Transform

A rigid 2D transform maps **golden centimetres → live centimetres**:

\[
\begin{pmatrix}x'\\y'\end{pmatrix}
=
R(\theta)
\begin{pmatrix}x\\y\end{pmatrix}
+
\begin{pmatrix}d_x\\d_y\end{pmatrix}
\]

Stored fields: `dx_cm`, `dy_cm`, `theta_rad` (and `confidence`).

**Confidence** is the *minimum* of golden→live and live→golden **likelihood-field**
scores (Olson CSM): each map’s walls are smeared once with a Gaussian kernel
(σ≈1.5 px); the other map’s wall samples are looked up on that field. The golden
field is cached across rematches; the live field is built only for the final
symmetric score.
That avoids a tiny live map looking “half matched” when only one direction
scores well.

```mermaid
flowchart LR
  G[Golden walls / rooms] -->|R θ + t| L[Live frame]
  L -->|inverse| G
```

## Wall-align angles

Valetudo (and the robot’s SLAM) tends to snap map orientation to walls. In
practice the interesting rotations are multiples of **90°**. The matchers
exploit that:

| Mode | How φ is handled |
| --- | --- |
| Grid (`mode=grid`) | Score 0° / ±90° / 180°, then fine ±10° around the winner |
| Particle (`mode=particle`) | ~90% of particles spawn near 0°/90°/180°/270°, dock×dock anchors when both sides have chargers, plus a golden translation lattice via the live robot (partial-scan basins) |

See [GPU match service](gpu-match-service.md).

## Rooms vs Valetudo zones

- You edit **polygons** on the golden map (Lovelace card).
- Valetudo zone cleaning wants **axis-aligned rectangles** in live coordinates.
- Pipeline: the Addon turns the polygon into live rectangles
  (`POST /v1/compute/zones`), then Home Assistant sends those rectangles as a
  Valetudo zone clean. Coverage of finished zones is decided the same way
  (`/v1/compute/coverage`).

## Workflows (product intent)

1. **Post-map:** finish mapping → match → store transform → clean rooms.
2. **Early match (optional):** during a full clean, abort early once confidence
   is high enough and switch to zone cleaning.
3. **Scan-until-matchable:** if confidence is still low, start a normal clean for
   up to 2 minutes (robot finds floor itself), then freepace GoTos; rematch until
   the threshold or the 10-minute budget.

Everyday cleaning *without* any mapping pass is **out of scope**.
