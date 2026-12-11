# Agent guidance for RobotsSecondBrain

## Designregel: Addon rechnet, HA spricht nur mit Valetudo und der Karte

Feature-Logik liegt in `rsb_core/` und im Addon. `gpu_match_service/` macht das Scan-Matching. Die Integration macht Valetudo-HTTP, Entities, die Lovelace-Karte und die Bridge.

| Wo arbeiten | Was dort hingehört |
|-------------|-------------------|
| `rsb_core/` und `addon_robots_second_brain/` | Routing, Session-FSM, Match-Orchestrierung (wann und warum rematchen, Warm-Start, Gate X/Y/Z), Golden, Räume, Missionen, Policies. Option `match_backend` ist `remote` oder `embedded`. |
| `gpu_match_service/` | Scan-Matching, Scoring, CUDA, Partikel, Grid, Match-HTTP-API |
| `custom_components/robots_second_brain/` | Valetudo-HTTP, Vacuum- und HA-Entities, Lovelace-Card, Services und WebSocket als Bridge, Robot-Ops-Executor |

### Verbindliche Konsequenzen für Agents

1. Feature-Logik für Navigation, Match-Throttle, Missionen und FSM in `rsb_core` oder im Addon implementieren. Nicht in `coordinator.py` erweitern.
2. Matcher-Tuning und neue Match-APIs nur in `gpu_match_service/`. Danach den Match-Dienst neu starten und einen Match oder eine Suchfahrt laufen lassen. Kein `ha core restart`, solange nur der Matcher geändert wurde.
3. HA-Änderungen nur, wenn Entities, Card, Valetudo-Client oder Bridge betroffen sind.
4. Keine Valetudo-Secrets im Addon. Die Integration bleibt der einzige Valetudo-Zugang.
5. Es gibt kein `brain_mode`. Das Addon ist Pflicht. Die Integration startet ohne erreichbares Addon nicht. Wegsuche, CPU-Matcher, Zonenplaner, Golden-Update, Editor und Zonenabdeckung existieren nur in `rsb_core` oder in `gpu_match_service/`. Die Integration ruft `POST /v1/compute/{op}` und behält keine zweite Kopie. Unter `custom_components/` liegen keine Dateien `pathfinding.py`, `matcher.py`, `zone_optimizer.py`, `golden_update.py`, `editor.py` oder `zone_coverage.py`.
6. Katalog: Hirn und Bridge sind F40 bis F43. Match-Throttle ist F44. Zonenabdeckung ist F45. Matcher sind F26 und F27.
7. Tests der Algorithmen importieren `rsb_core`. Sie rufen dieselbe `run_compute`-Funktion auf, die der Addon-HTTP-Handler aufruft. Es gibt keine Suite ohne Addon und keine Algorithmus-Kopie unter `custom_components/`.
8. Keine Heimnetz-, VLAN- oder Host-Dokumentation in öffentlichen Dateien. Öffentliche Doku nennt die Kette Valetudo und Home Assistant, dann Integration, dann Addon, dann GPU.
9. Produktton Matching: GPU ist der Normalfall. CPU-Fallback bewusst als langsam bezeichnen, damit Nutzer eine GPU anbinden. Keine Formulierungen, die `embedded` ohne CUDA als gleichwertige Produktion darstellen.
10. Keine persönlichen Karten committen. Öffentliche Fixtures liegen in `testdata/synthetic/`. Private Fixtures liegen in `testdata/private/` und sind gitignored.

Diese Regel gilt für alle Agents und Sessions.

## Testkatalog-Pflicht (verbindlich)

Jedes Feature, auch ein zukünftiges, braucht im Testkatalog

`custom_components/robots_second_brain/tests/TESTKATALOG.md`

mindestens:

- **10 Gut-Fälle** und
- **25 Schlecht-Fälle**,

die dieses Feature konkret abtesten. Ein reiner Name im Katalog reicht nicht.

### Regeln

1. **Vor Implementierung oder Erweiterung** eines Features: Katalog-Einträge anlegen oder schärfen (IDs `Fnn-G01…G10` / `Fnn-S01…S25`).
2. **Neue Features** bekommen eine neue Feature-ID (`F11`, `F12`, …) mit eigenem 10+25-Block.
3. Bestehende automatisierte Tests dürfen die Fälle abdecken. Dann im Katalog die Katalog-ID und den Testnamen verknüpfen.
4. Ein Test darf mehrere IDs abdecken, wenn er das plausibel tut; umgekehrt darf eine ID später mehrere Tests brauchen.
5. Ein Fall beschreibt ein konkretes Verhalten oder einen konkreten Fehlerpfad. Dazu gehören Atomarität, Abbruch und Migration. Eine Wiederholung des Feature-Namens reicht nicht.
6. Katalog und Code bei Verhaltensänderungen **mitziehen** (z. B. Golden-Update mit Match + Asset-Transform + atomarem Commit).

### Abdeckungsnotiz (Beispiel)

```text
F01-G03 ← tests/test_golden_update.py::test_plan_rollover_translates_rooms_with_shifted_map
F01-S07 ← tests/test_golden_update.py::test_plan_rollover_aborts_on_low_confidence
```

### Nicht verhandelbar

Ohne erfüllten 10/25-Katalogblock ist ein Feature für die Testplanung nicht abnahmefähig. Das gilt auch, wenn schon Code existiert.

## GPU-Scan-Match entwickeln (ohne HA-Neustart)

Das Scan-Matching (Kandidatensuche, Scoring, CUDA) lebt in `gpu_match_service/`.
URL und Ports setzt der Betreiber; schwere Tests lesen **`RSB_MATCH_URL`** bzw.
**`RSB_MATCH_URL_TEST`** / **`RSB_MATCH_URL_PROD`**. Fehlt die Env → `pytest.skip`.

Algorithmus und Parameter am Matcher ändern und den Dienst neu starten. Danach einen Match oder eine Suchfahrt laufen lassen. Kein `ha core restart` und kein Card-Reload, solange nur der Matcher geändert wurde. Core oder Card neu laden nur bei Änderungen an Integration, Bridge, Optionen oder Lovelace-JS.

### Tests: GPU per HTTP (bevorzugt für schwere Fälle)

Schwere Match-Tests nutzen den konfigurierten Match-HTTP-Dienst. Bei erreichbarer GPU keine lokale CPU-Kopie des Partikelfilters bauen.

- URL nur aus Env (`RSB_MATCH_URL` / `RSB_MATCH_URL_TEST`). Unreachable → skip.
- Reine Logik-Unit-Tests (Throttle-Gate, Fingerprint, Bridge-Contracts) bleiben ohne GPU.
- Addon/`rsb_core`-Orchestrator-Tests: Fake GPU oder HTTP gegen die Env-URL.
- Fixtures: `tests.fixture_paths.fixture_dir` → private falls vorhanden, sonst synthetic.

Live-Rematch steuert das **Addon-Hirn** (Throttle X/Y/Z); Helper/UI bleiben in HA.
Katalog: **F26** (Grid), **F27** (Particle), **F30** (Partial + GT),
**F31** (Fusion), **F44** (Throttle/Warm-Start). Match-Mode `particle` (Default)
oder `grid`.

Prod-Defaults zur Abnahme: Likelihood **σ=1.0**, **N≈800**, Translations-Gitter +
Multi-Basin-Elite, Confidence live→golden (+ Floor-Agreement). Bench:
`scripts/bench_bedroom_partial.py` (braucht `RSB_MATCH_URL`).

## TDD

1. Katalog 10+25 anlegen/schärfen.
2. Tests zuerst (rot), dann Implementierung (grün).
3. Jeder Fix = dauerhafter Regressionstest + Katalog-ID.
4. Schwere Match-Tests → Env `RSB_MATCH_URL` (siehe oben).

## Parallel-Agents: genau ein HA-Writer

Mehrere Agents dürfen parallel an Katalog, `rsb_core`, Addon-Contracts und Doku
arbeiten. **Zu jedem Zeitpunkt darf nur ein Agent Home Assistant mutieren**
(Config schreiben, Integration/Addon deployen, `ha core restart`, Lovelace,
Live-Services am Roboter). Andere Agents nur lesen oder lokal testen.
Matcher-Deploy darf parallel zum Code laufen, nicht parallel zu einem zweiten
HA-Writer.
