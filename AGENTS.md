# Agent guidance for RobotsSecondBrain

## Designregel: Hirn rechnet, HA spricht nur mit Valetudo und der Karte

Feature-Logik liegt in `rsb_core/` und im **Docker-Hirn** (`deploy/brain/`). Matching-Kerne liegen in `gpu_match_service/` und werden **im Hirn-Prozess** geladen. Die Integration macht Valetudo-HTTP, Entities, die Lovelace-Karte, die Bridge und den **HA Store** (einzige Dauerpersistenz).

| Wo arbeiten | Was dort hingehört |
|-------------|-------------------|
| `rsb_core/` + `deploy/brain/` | Routing, Session-FSM, Match-Orchestrierung, Compute-API, TLS-Entrypoint. Default `match_backend=embedded`. Hirn speichert keine Golden/Räume/Missionen auf Disk. |
| `gpu_match_service/` | Scan-Matching, Scoring, CUDA, Partikel, Grid — als **Library** im Hirn, kein separates Prod-Deployment |
| `custom_components/robots_second_brain/` | Valetudo-HTTP, Entities, Card, Services/WebSocket-Bridge, Store, Install-Assistent |
| `addon_robots_second_brain/` | **Deprecated** — kein Produktpfad, nicht erweitern |

### Verbindliche Konsequenzen für Agents

1. Feature-Logik für Navigation, Match-Throttle, Missionen und FSM in `rsb_core` oder im Hirn-Entrypoint. Nicht in `coordinator.py` erweitern.
2. Matcher-Tuning in `gpu_match_service/`. Danach Hirn-Container/Prozess neu starten und Match/Suchfahrt testen. Kein `ha core restart`, solange nur der Matcher geändert wurde.
3. HA-Änderungen nur bei Entities, Card, Valetudo-Client, Bridge, Store oder Config-Flow.
4. Keine Valetudo-Secrets im Hirn. Die Integration bleibt der einzige Valetudo-Zugang.
5. Es gibt kein `brain_mode` und kein Supervisor-Addon als Support-Pfad. Die Integration startet ohne erreichbares Hirn (`https://` + Token) nicht. Algorithmen nur in `rsb_core` / `gpu_match_service`. Unter `custom_components/` keine zweiten Kopien von `pathfinding.py`, `matcher.py`, …
6. Katalog: Hirn und Bridge F40–F43. Match-Throttle F44. Zonenabdeckung F45. Matcher F26/F27.
7. Algorithmus-Tests importieren `rsb_core` und dieselbe `run_compute`-Funktion wie der HTTP-Handler.
8. Keine Heimnetz-/VLAN-/Host-Dokumentation in öffentlichen Dateien. Öffentliche Doku: Valetudo → HA-Integration → Docker-Hirn (TLS) → CUDA im Hirn.
9. Produktton Matching: **GPU ist der Normalfall.** CPU-Fallback bewusst als langsam bezeichnen. Kein Ton, der CPU als gleichwertige Produktion darstellt.
10. Keine persönlichen Karten committen. Public: `testdata/synthetic/`. Private: `testdata/private/` (gitignored).
11. HA ruft **keinen** separaten Match-HTTP-Dienst mehr auf. Nur Hirn-URL.
12. Persistenz: nur HA Store. Hirn-Disk-Writes für Fachdaten nicht wiedereinführen.

Diese Regel gilt für alle Agents und Sessions.

## Testkatalog-Pflicht (verbindlich)

Jedes Feature braucht in `custom_components/robots_second_brain/tests/TESTKATALOG.md` mindestens **10 Gut-Fälle** und **25 Schlecht-Fälle**.

### Regeln

1. Vor Implementierung oder Erweiterung: Katalog schärfen (`Fnn-G01…G10` / `Fnn-S01…S25`).
2. Neue Features: neue Feature-ID mit eigenem 10+25-Block.
3. Automatisierte Tests mit Katalog-IDs verknüpfen.
4. Ein Test darf mehrere IDs abdecken; eine ID darf mehrere Tests brauchen.
5. Jeder Fall beschreibt konkretes Verhalten (Atomarität, Abbruch, Migration).
6. Katalog und Code bei Verhaltensänderungen mitziehen.

### Abdeckungsnotiz (Beispiel)

```text
F01-G03 ← tests/test_golden_update.py::test_plan_rollover_translates_rooms_with_shifted_map
F01-S07 ← tests/test_golden_update.py::test_plan_rollover_aborts_on_low_confidence
```

### Nicht verhandelbar

Ohne erfüllten 10/25-Katalogblock ist ein Feature für die Testplanung nicht abnahmefähig.

## Match entwickeln (ohne HA-Neustart)

Matching lebt als Library unter `gpu_match_service/`, ausgeführt **im Hirn**. Schwere Tests können weiterhin `RSB_MATCH_URL` nutzen, wenn ein HTTP-Matcher zum Bench erreichbar ist; fehlt die Env → `pytest.skip`. Bevorzugt: Hirn mit CUDA oder In-Process-Library-Tests.

Algorithmus ändern → Hirn neu starten → Match/Suchfahrt. Kein Core-Restart nur für Matcher-Änderungen.

Live-Rematch steuert das **Hirn** (Throttle X/Y/Z); Helper/UI bleiben in HA. Katalog: **F26**, **F27**, **F30**, **F31**, **F44**. Default-Mode `particle`.

Prod-Defaults: Likelihood **σ=1.0**, **N≈800**. Bench: `scripts/bench_bedroom_partial.py`.

## TDD

1. Katalog 10+25 anlegen/schärfen.
2. Tests zuerst (rot), dann Implementierung (grün).
3. Jeder Fix = Regressionstest + Katalog-ID.
4. Schwere Match-Tests → Env oder Hirn mit CUDA.

## Parallel-Agents: genau ein HA-Writer

Mehrere Agents dürfen parallel an Katalog, `rsb_core`, Hirn-Contracts und Doku arbeiten. **Zu jedem Zeitpunkt darf nur ein Agent Home Assistant mutieren** (Config, Integration deployen, `ha core restart`, Lovelace, Live-Services am Roboter). Andere nur lesen oder lokal testen. Hirn-Deploy darf parallel zum Code laufen, nicht parallel zu einem zweiten HA-Writer.
