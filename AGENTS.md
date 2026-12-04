# Agent guidance — RobotsSecondBrain

## Designregel: Addon-/GPU-Hirn, HA nur Hände (verbindlich)

**Neue Arbeit gehört nicht mehr in die HA-Integration als Hirn.**

| Wo arbeiten | Was dort hingehört |
|-------------|-------------------|
| **`rsb_core/` + `addon_robots_second_brain/`** | Routing, Session-FSM, Match-Orchestrierung (wann/warum rematchen, Warm-Start, Gate X/Y/Z), Golden/Räume/Missionen, Policies |
| **`gpu_match_service/`** | Scan-Matching-Algorithmus, Scoring, CUDA, Partikel/Grid, Match-HTTP-API |
| **`custom_components/robots_second_brain/`** | **Nur** Valetudo-HTTP, Vacuum-/HA-Entities, Lovelace-Card/UI, Services/WS als Bridge zum Hirn, Robot-Ops-Executor |

### Verbindliche Konsequenzen für Agents

1. Feature-Logik (Navigation, Match-Throttle, Missionen, FSM, …) in **`rsb_core` / Addon** implementieren — nicht in `coordinator.py` „schnell mal“ erweitern.
2. Matcher-Tuning und neue Match-APIs nur in **`gpu_match_service/`**. Danach genügt ein neuer Match-/Suchfahrt-Lauf — kein `ha core restart`, solange nur der Matcher getuned wird.
3. HA-Änderungen nur, wenn Entities, Card, Valetudo-Client oder Bridge/Proxy betroffen sind.
4. **Keine** Valetudo-Secrets im Addon. Integration bleibt alleiniger Valetudo-Zugang.
5. **Kein `brain_mode`, kein Legacy-In-Process-Hirn.** Das Addon ist Pflicht. Die Integration startet ohne erreichbares Addon nicht. Wegsuche, CPU-Matcher, Zonenplaner, Golden-Update, Editor und Zonenabdeckung existieren nur in `rsb_core` (Addon-Image) oder `gpu_match_service/`. Die Integration ruft `POST /v1/compute/{op}` und behält keine zweite Kopie.
6. Katalog: Hirn/Bridge **F40–F43**; Match-Throttle **F44**; Zonenabdeckung **F45**; Matcher **F26/F27/…**.
7. Tests der Algorithmen importieren `rsb_core` (dieselbe `run_compute`-Funktion, die der Addon-HTTP-Handler aufruft). Es gibt keine Suite „ohne Addon“ und keine Algorithmus-Kopie unter `custom_components/`.
8. **Keine Heimnetz-/VLAN-/Host-Dokumentation** in öffentlichen Dateien. Nur die logische Kette Valetudo+HA ↔ Integration ↔ Addon ↔ GPU.
9. **Keine persönlichen Karten** committen. Public fixtures: `testdata/synthetic/`. Private: `testdata/private/` (gitignored).

Diese Regel gilt für **alle** Agents und Sessions. Altcode mit In-Process-Hirn wird entfernt, nicht hinter Flags belassen.

## Testkatalog-Pflicht (verbindlich)

Jedes Feature — bestehende und **zukünftige** — braucht im Testkatalog

`custom_components/robots_second_brain/tests/TESTKATALOG.md`

mindestens:

- **10 Gut-Fälle** und
- **25 Schlecht-Fälle**,

die dieses Feature **plausibel** abtesten (nicht nur erwähnen).

### Regeln

1. **Vor Implementierung oder Erweiterung** eines Features: Katalog-Einträge anlegen oder schärfen (IDs `Fnn-G01…G10` / `Fnn-S01…S25`).
2. **Neue Features** bekommen eine neue Feature-ID (`F11`, `F12`, …) mit eigenem 10+25-Block.
3. **Bestehende automatisierte Tests** dürfen die Fälle abdecken — dann im Katalog (oder in einer Abdeckungszeile) die **Katalog-ID** und den **Testnamen** verknüpfen.
4. Ein Test darf mehrere IDs abdecken, wenn er das plausibel tut; umgekehrt darf eine ID später mehrere Tests brauchen.
5. „Plausibel“ heißt: Der Fall beschreibt ein konkretes Verhalten oder einen konkreten Fehlerpfad des Features (inkl. Atomarität, Abbruch, Migration), nicht nur eine Wiederholung des Feature-Namens.
6. Katalog und Code bei Verhaltensänderungen **mitziehen** (z. B. Golden-Update mit Match + Asset-Transform + atomarem Commit).

### Abdeckungsnotiz (Beispiel)

```text
F01-G03 ← tests/test_golden_update.py::test_plan_rollover_translates_rooms_with_shifted_map
F01-S07 ← tests/test_golden_update.py::test_plan_rollover_aborts_on_low_confidence
```

### Nicht verhandelbar

Ohne erfüllten 10/25-Katalogblock gilt ein Feature bzw. eine Feature-Änderung als **nicht abnahmefähig** für die Testplanung — auch wenn schon etwas Code existiert.

## GPU-Scan-Match entwickeln (ohne HA-Neustart)

Das Scan-Matching (Kandidatensuche, Scoring, CUDA) lebt in `gpu_match_service/`.
URL und Ports setzt der Betreiber; schwere Tests lesen **`RSB_MATCH_URL`** bzw.
**`RSB_MATCH_URL_TEST`** / **`RSB_MATCH_URL_PROD`**. Fehlt die Env → `pytest.skip`.

**Wichtig für Agents:** Algorithmus und Parameter am Matcher dort ändern und den
Dienst neu starten. Danach genügt ein neuer Match- oder Suchfahrt-Lauf — **kein**
`ha core restart` und **kein** Card-/Frontend-Reload, solange nur der Matcher
getuned wird. Core/Card neu nur bei Änderungen an Integration/Bridge, Optionen
oder Lovelace-JS.

### Tests: GPU per HTTP (bevorzugt für schwere Fälle)

Schwere Match-/Particle-/GT-Tests sollen den konfigurierten Match-HTTP-Dienst
nutzen — nicht lokal CPU-Partikel nachbauen, wenn GPU erreichbar ist.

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

## Addon-Hirn / HA-Hände (siehe Designregel oben)

Kurzform derselben verbindlichen Regel:

- **Addon** (`addon_robots_second_brain/`, Package `rsb_core/`): Routing, Session-FSM,
  Match-Orchestrierung, Golden/Räume/Missionen. Option `match_backend=remote|embedded`.
- **GPU-Service** (`gpu_match_service/`): Matching-Mathematik und CUDA.
- **Integration**: Valetudo-HTTP, Vacuum-Entity, Card, Services/WS. Schwere Schritte sind HTTP an `/v1/compute`. **Keine** Valetudo-Secrets im Addon. **Keine** Dateien `pathfinding.py`, `matcher.py`, `zone_optimizer.py`, `golden_update.py`, `editor.py`, `zone_coverage.py` in der Integration.
- Katalog **F40** RobotIO, **F41** Bridge, **F42** Addon-API, **F43** Thin Proxy (Addon Pflicht), **F44** Match-Throttle.
- Kein `brain_mode` — nur Addon-Hirn + HA-Hände.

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
