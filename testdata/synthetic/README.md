# Synthetic fixtures

Public stand-ins that mimic vacuum SLAM maps: skewed walls, mild odometry/SLAM warp (golden vs live differ), furniture as wall blobs, chair-leg islands, and forbidden-zone polygons.

| Folder | Idea |
|--------|------|
| `room_a_partial` | Skewed room_a + stub; cabinet + chairs |
| `full_map` | U-shape with angled hall; sofa keep-out |
| `hall_partial` | Long skewed corridor; shelf keep-out |
| `room_b_absent` | T-shape; live omits room_b stem |
| `room_b_partial` | Stacked dogleg; live = room_b + desk |

```bash
python3 scripts/generate_synthetic_fixtures.py
```
