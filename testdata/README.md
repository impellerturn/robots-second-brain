# Test fixtures

| Path | Purpose |
|------|---------|
| `synthetic/` | Public, generated maps for CI and unit tests |
| `private/` | Local-only real maps (gitignored). Used for author regression when present |

Generate public fixtures:

```bash
python3 scripts/generate_synthetic_fixtures.py
```

Do not commit personal Valetudo maps, room labels from a real home, or live HA snapshots.
