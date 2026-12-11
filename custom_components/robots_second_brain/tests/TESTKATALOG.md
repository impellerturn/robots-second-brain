# Testkatalog — RobotsSecondBrain

Stand: Integration v0.8.7 (+ F18 Previous-Golden / Revert)

**Regel (verbindlich, siehe auch Repo-Root `AGENTS.md`):** Pro Feature — auch zukünftige — gelten **mindestens 10 Gut-Fälle** und **25 Schlecht-Fälle**, die das Feature plausibel abtesten. Bestehende Tests dürfen IDs abdecken (Testname + ID verknüpfen).

Gesamt Soll: 18 Features × 35 = **630 Katalogfälle**.

ID-Schema: `F{nn}-G{01..10}` / `F{nn}-S{01..25}`  
Beispiel: `F06-G01` = Feature 06 Zone Anfahren, erster Gut-Fall.

---

## Feature-Inventar

| ID | Feature |
|----|---------|
| F01 | Golden Map speichern und updaten |
| F02 | Räume auf der Golden Map definieren und updaten |
| F03 | Shape → Roboter-Rechteck umrechnen |
| F04 | Matching Live-Karte ↔ Golden Map |
| F05 | Live-Pose auf die Golden Map projizieren |
| F06 | Zone anfahren (GoTo-Kette zum Raum) |
| F07 | Punkt anfahren (einzelnes GoTo / Wegpunkt) |
| F08 | Anfahren und putzen (Navigation + Zone Cleaning) |
| F09 | Workflows (Post-Map / Early-Match) |
| F10 | Home-Assistant-Anbindung (Config, Services, WebSocket, UI) |
| F11 | Scan-bis-matchbar (2 min Reinigung, danach GoTo-Freespace, max. 10 min) |
| F12 | Live-Kartenansicht und Overlay (Preview vor Golden-Save; Overlay nach Match) |
| F13 | Klick-GoTo auf der Karte (Modus, Sofortfahrt, Retarget, Abschnitts-Fallback, Pfad in allen View-Modi) |
| F14 | Live-Rerouting: bei neuen Wänden/Hindernissen auf der Live-Karte Restroute neu planen |
| F15 | Roboterbreite / Footprint: Routenplanung hält Körper-Abstand zu Wänden (Floor-Erosion) |
| F16 | Waypoint-Spacing: Segmente ≥70 cm, Geraden-Vereinfachung (String-Pull / Douglas-Peucker) |
| F17 | Rolling-Carrot: weit vorausliegendes Live-Ziel, Nachschieben während der Fahrt, Roboter-Planner nutzen |
| F18 | Previous Golden: eine Generation vorhalten und bei Bedarf zurücksetzen (Swap-Revert) |
| … | F19–F32 siehe Abschnitte unten |
| F33 | Mission-Track, Historie-Zeiten, Ziel ausblenden, Card-Button-UX, Default Overlay |
| F34 | Card-Hauptbereiche (Karte/Räume/Missionen), Statusbox, Pause/Resume, deferred Room-Save, Debug-Transform aus Card |
| F35 | Busy-Spinner und Aktionsstatus in der Statusbox (Klick-Feedback, Hintergrundjobs) |
| F36 | Asset-Session-FSM (Phase, Übergänge, session_view, Reconcile) |
| F37 | Mission-Controller-FSM (Work-set, Replan, Defer, Unavailable, Finalize) |
| F38 | Voice-Status, Dock-Rückfahrt, Valetudo-Timeout-Härtung |
| F39 | Sofort-Stop bei Abbruch + Routing-Neuplan bei Match-Drift |
| F40 | RobotIO (Domain-Roboter-Schnittstelle für rsb_core) |
| F41 | Robot-Bridge Integration ↔ Addon |
| F42 | Addon Command-/State-/Editor-API + Match-Backend |
| F43 | Thin Integration Proxy (Services/WS → Addon, Valetudo-Executor; kein local brain) |
| F44 | Live-Match-Throttle / Warm-Start (X/Y/Z-Gate, Eliten, Early-Stop; Addon-Hirn) |
| F45 | Dynamische Zonenabdeckung (Fusionskarte, raumweiser Planer, Abschlussprüfung) |
| F46 | Golden-Backbone + Live-Tür-Probe (Approach/Push, Sticky, kein Plan↔Fail-Loop) |
| F47 | Session-Integrität nach manuellem Tragen (Dock/Pose-Check → Transform leeren → F11) |

Kurzbeschreibung der Implementierung: siehe Abschnitte unten und README der Integration.

### Feature-E2E (lokal)

Lokale End-to-End-Journeys (FakeValetudoApi + Playwright-Harness, kein Live-Roboter):
siehe `tests/FEATURE_E2E.md` und `./scripts/run_feature_e2e.sh`.

```text
F01-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f01_golden_save_and_rollover
F02-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f02_rooms_upsert_remove_set
F02-G01 / F02-G08 (Card Klick→Map CSS/DPR Math) ← frontend/tests/unit/card-coords.test.js
F02-G01 ← frontend/tests/e2e/card-clicks.spec.js::polygon_click_maps_to_golden_cm
F02-G01 ← frontend/tests/e2e/card-clicks.spec.js::polygon_click_dpr2_roundtrip
F02-G08 ← frontend/tests/e2e/card-clicks.spec.js::vertex_drag_updates_polygon
F02-S22 / F12 ← frontend/tests/e2e/card-clicks.spec.js::draw_ignored_in_live_mode
F02-G04 ← tests/katalog/f02_rooms.py (Label/Rename) + frontend/tests/e2e/card-rename.spec.js::rename_display_name_keeps_id
F02-S11 (Rename-Kollision) ← tests/katalog/f02_rooms.py + frontend/tests/e2e/card-rename.spec.js::rename_id_collision_rejected_via_service
F03-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f03_shape_to_live_rectangles
F04-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f04_match_live_to_golden
F04-G02 / G03 / G05 ← tests/katalog/f04_match.py (Raster 0,3° + ICP-Refine; Translation/Rotation/Fernrest)
F04-G04 ← tests/katalog/f04_match.py (Likelihood-Feld min(live→golden, golden→live); Tiny-Map < 0,25)
F04-G05 ← tests/katalog/f04_match.py + tests/test_golden_update.py::test_match_reports_honest_confidence_on_shifted_walls (1‑px-Weichscore)
F04-S10 ← tests/katalog/f04_match.py (ICP ohne genug Assoziationen → kein Fake-Match)
F01-G02 / G07 ← tests/test_golden_update.py::test_prune_drops_walls_on_former_floor
F18-G01… / S… ← tests/katalog/f18_previous_golden.py + tests/test_previous_golden.py
F05-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f05_robot_pose_on_golden
F06-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f06_navigate_to_room
F07-G04 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f07_single_waypoint_goto
F08-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f08_navigate_and_clean
F08-G01 / F11-G01 ← tests/ha/e2e/test_ensure_match_scan.py::test_f08_g01_ensure_match_skips_scan_when_already_good
F08-G01 / F11-G02 ← tests/ha/e2e/test_ensure_match_scan.py::test_f08_g01_ensure_match_starts_scan_when_weak
F08-G01 ← tests/ha/e2e/test_ensure_match_scan.py::test_f08_g01_adhoc_mission_scans_before_room_nav
F08-S05 ← tests/ha/e2e/test_ensure_match_scan.py::test_f08_s05_ensure_match_no_scan_flag_still_raises
F08-S05 ← tests/ha/e2e/test_ensure_match_scan.py::test_f08_s05_scan_timeout_fails_visible
F08-S05 ← tests/ha/e2e/test_ensure_match_scan.py::test_f08_s05_adhoc_mission_records_scan_timeout
F06 / F08 (scan gate) ← tests/ha/e2e/test_ensure_match_scan.py::test_f08_navigate_uses_scan_gate
F11-G06 ← tests/ha/e2e/test_ensure_match_scan.py::test_f11_g06_scan_publishes_interim_transform
F09-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f09_post_map_workflow
F10-G04 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f10_ha_services_and_sensors
F11-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f11_scan_until_matchable
F12-G01 ← frontend/tests/e2e/live-view.spec.js::live_preview_without_golden
F12-G02 ← frontend/tests/e2e/live-view.spec.js::toggle_live_golden
F12-G02 / G03 (Farben) ← frontend/tests/unit/card-helpers.test.js::keeps golden and live map colors distinct
F12-G03 ← frontend/tests/e2e/live-view.spec.js::overlay_enabled_after_match
F12-S05 ← frontend/tests/e2e/live-view.spec.js::overlay_disabled_without_transform
F01-G01 (UI-Anteil) ← frontend/tests/e2e/live-view.spec.js::save_golden_from_live_preview
F13-G01 ← frontend/tests/e2e/card-goto.spec.js::goto_mode_click_starts_nav
F13-G04 ← frontend/tests/e2e/card-goto.spec.js::retarget_on_second_click
F13-G08 / G09 / G10 ← frontend/tests/e2e/card-goto.spec.js::path_visible_all_view_modes
F13-G02 / G05 / G06 / S01 / S05 ← tests/katalog/f13_click_goto.py
F14-G01 / G02 / G03 / G05 / S01 / S02 / S05 / S14 ← tests/katalog/f14_live_reroute.py
```

---

## F01 — Golden Map speichern und updaten

Erstspeicherung sowie **atomares Update**: Match alte→neue Golden-Karte, Transformation aller Räume/Golden-Assets, Commit erst bei Erfolg — sonst bleiben die alten Daten.

### Gut-Fälle (10)

1. **F01-G01** Aktuelle Valetudo-Karte nach Kartierfahrt als Golden speichern (Erstspeicherung).
2. **F01-G02** Update: alte→neue Golden matchen und **Fusionskarte** committen (Live-Wände addieren, Live-Freiraum räumt golden belegt; Ghost-Wände auf ehemaligem Free-Floor vorher gepruned; neu erkundete Bereiche bleiben).
3. **F01-G03** Update mit `keep_rooms: true` transformiert Raum-Polygone in die neue Golden-Karte.
4. **F01-G04** Update mit `keep_rooms: false` committed neue Karte mit leerer Raumliste.
5. **F01-G05** Nach erfolgreichem Commit ist Sensor „Golden vorhanden“ = ja.
6. **F01-G06** `golden_updated_at` wird erst nach erfolgreichem atomarem Commit gesetzt; Match/Fusion laufen im Executor (HA-Event-Loop bleibt antwortfähig).
7. **F01-G07** Gespeicherte Map enthält Floor- und Wall-Layer der Fusion; Wall-Layer ohne Clutter auf altem Free-Floor.
8. **F01-G08** Weitere Golden-Assets (z. B. Nav-Pfad auf Golden) werden mit transformiert (oder geleert laut Policy).
9. **F01-G09** Abbruch vor Commit lässt Storage und Memory auf dem alten Stand (Atomarität).
10. **F01-G10** Nach erfolgreichem Update ist Live-Transform zur neuen Golden identity — gebunden an die Live-`metaData.nonce`; bei neuer Nonce muss neu gematcht werden (kein eingefrorener 100%-Score).

### Schlecht-Fälle (25)

1. **F01-S01** Valetudo-Host nicht erreichbar — alte Golden bleibt.
2. **F01-S02** Falsches Passwort / 401 — alte Golden bleibt.
3. **F01-S03** Timeout beim Map-Abruf — alte Golden bleibt.
4. **F01-S04** Antwort ohne JSON — alte Golden bleibt.
5. **F01-S05** JSON ohne `layers` — alte Golden bleibt.
6. **F01-S06** Leere Layer-Liste — alte Golden bleibt.
7. **F01-S07** Old→new Match-Confidence unter Schwellwert — **kein Commit**, alte Daten gelten.
8. **F01-S08** Storage-Schreibfehler nach erfolgreichem Match — Memory unverändert, alte Daten gelten.
9. **F01-S09** Paralleles zweites Update — kein halb migrierter Raum-Mix.
10. **F01-S10** Raum-Polygon korrupt während Transform → Abort, alte Daten.
11. **F01-S11** Aufruf ohne konfigurierte Integration.
12. **F01-S12** Unbekannte `entry_id`.
13. **F01-S13** Neue Map stark anders (andere Etage) → Match scheitert → Abort.
14. **F01-S14** Exception mitten in Raum-Migration → Abort ohne Partial-Write.
15. **F01-S15** Roboter liefert Map während Status `error` — bei schlechtem Match Abort.
16. **F01-S16** HTTP-Abbruch mitten in der Antwort — alte Golden bleibt.
17. **F01-S17** Extrem große Map — kein Crash; sonst Abort ohne Commit.
18. **F01-S18** Update ohne brauchbaren Floor → Match/Abort.
19. **F01-S19** WebSocket `save_golden` mit ungültigem `keep_rooms`-Typ.
20. **F01-S20** HA-Restart genau vor `async_save` — nach Restart weiterhin alte Golden.
21. **F01-S21** Diagnostics ohne Passwort-Leak.
22. **F01-S22** Editor ohne Golden → Hinweis, kein Crash.
23. **F01-S23** Doppelter Config-Entry für denselben Vacuum verhindert.
24. **F01-S24** Host leer im Config-Flow.
25. **F01-S25** Nach Abort sind Raum-Koordinaten noch die der **alten** Golden Map.

### Abdeckung durch bestehende Tests (Auszug)

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F01-G02 / F01-G03 (Anteil Match+Raum-Transform) | `tests/test_golden_update.py::test_plan_rollover_translates_rooms_with_shifted_map` |
| F01-G02 / F01-G07 (Clutter-Prune) | `tests/test_golden_update.py::test_prune_drops_walls_on_former_floor` |
| F01-G03 / F01-G08 (Anteil) | `tests/test_golden_update.py::test_plan_rollover_identity_keeps_room_geometry` |
| F01-G04 | `tests/test_golden_update.py::test_plan_rollover_keep_rooms_false_clears_assets` |
| F01-S07 / F01-S13 (Anteil) | `tests/test_golden_update.py::test_plan_rollover_aborts_on_low_confidence` |
| F01-G03 (Polygon-Transform Baustein) | `tests/test_golden_update.py::test_transform_room_applies_translation` |

Noch offen für F01: atomarer Storage-Commit/Rollback in HA (`F01-G06`, `F01-G09`, `F01-S08`, `F01-S20`, `F01-S25`), HTTP-/Config-Fehlerpfade, Sensoren.

---

## F02 — Räume auf der Golden Map definieren und updaten

Polygone/Rechtecke anlegen, ändern, ersetzen, löschen; Editor-UI.

### Gut-Fälle (10)

1. **F02-G01** Raum als Polygon (≥3 Punkte) anlegen; Klickpunkte liegen auf der Golden Map genau dort, wo geklickt wurde (CSS-Koordinatenraum, unabhängig von `devicePixelRatio`/Canvas-Backing-Store).
2. **F02-G02** Raum per Rechteck-Kurzform anlegen.
3. **F02-G03** Bestehenden Raum per `upsert_room` geometrisch ändern.
4. **F02-G04** Label und Iterationszahl speichern/ändern; in der Card nur den sichtbaren **Raumnamen** (`label`) umbenennen — technische Raum-ID (`name`) bleibt intern stabil, Geometrie bleibt; Service darf optional auch die ID ändern, wenn sie eindeutig ist.
5. **F02-G05** `set_rooms` ersetzt die gesamte Raumliste atomar.
6. **F02-G06** Raum löschen entfernt ihn aus Storage und Editor.
7. **F02-G07** Mehrere Räume gleichzeitig anlegen und wiederfinden.
8. **F02-G08** Raum-Eckpunkt in der Karte ziehen und speichern persistiert neue Koordinaten; Hit-Test und Drag nutzen denselben CSS-Koordinatenraum wie das Zeichnen.
9. **F02-G09** Nach Golden-Update mit `keep_rooms: true` bleiben Raum-IDs stabil.
10. **F02-G10** Legacy-Rechteckliste wird in Polygon(+extras) migriert lesbar.

### Schlecht-Fälle (25)

1. **F02-S01** Polygon mit 0 Punkten.
2. **F02-S02** Polygon mit 1 Punkt.
3. **F02-S03** Polygon mit 2 Punkten.
4. **F02-S04** Weder polygon noch rectangle noch rectangles.
5. **F02-S05** Fehlender Raum-`name`.
6. **F02-S06** Leerer Name.
7. **F02-S07** Ungültige Koordinaten (NaN / non-numeric).
8. **F02-S08** Rechteck mit ≠4 Werten.
9. **F02-S09** `remove_room` für unbekannten Namen.
10. **F02-S10** `set_rooms` mit leerer Liste löscht alles — danach Clean ohne Räume scheitert (erwartbar).
11. **F02-S11** Doppelter Name in einem `set_rooms`-Payload (letzter gewinnt oder Reject — Policy testen); Umbenennen auf bereits vergebene Raum-ID → Reject, alter Stand bleibt.
12. **F02-S12** Iterationswert 0 oder >3 → Validierungsfehler.
13. **F02-S13** `slack_cm` > 50 bei Raumdefinition → Reject.
14. **F02-S14** `snap_cm` > 50 → Reject.
15. **F02-S15** Extrem selbstüberschneidendes Polygon — speichern erlaubt, Umrechnung bleibt robust (ein AABB).
16. **F02-S16** Raum-Polygon komplett außerhalb Golden-BBox — speicherbar, Navigation später schlecht (Kopplung).
17. **F02-S17** Upsert ohne Shape-Felder.
18. **F02-S18** WebSocket-Room mit nur `polygon_cm` ohne Mapping auf `polygon` — muss akzeptiert/normalisiert werden; Fehllauf ohne Normalisierung = Bug-Fall.
19. **F02-S19** Gleichzeitiges Löschen und Upsert desselben Namens — deterministischer Endzustand.
20. **F02-S20** Sehr viele Eckpunkte (DoS-artig) — Limit oder akzeptable Performance.
21. **F02-S21** Editor speichert ohne Golden Map — klarer Hinweis.
22. **F02-S22** Zeichnen abbrechen lässt keinen Halb-Raum zurück; Zeichnen im Live-/Overlay-Modus erzeugt keine Draft-Punkte auf Live-Koordinaten (Kopplung F12).
23. **F02-S23** `zones`-Alias und `rooms`-Alias inkonsistent befüllt → Validierung.
24. **F02-S24** Storage-Version alt ohne `rooms`-Key — Migration von `zones`.
25. **F02-S25** Ungültiges YAML/Object im Service-Selector (falscher Typ).

---

## F03 — Shape → Roboter-Rechteck umrechnen

Golden-Polygon → Live → loses Rechteck (Slack ≤50 cm, Snap).

### Gut-Fälle (10)

1. **F03-G01** Achsenparalleles Rechteck-Polygon → ein Live-Rechteck.
2. **F03-G02** Beliebiges Polygon → genau ein AABB (Default-Modus).
3. **F03-G03** Slack 50 cm vergrößert die enge Hülle nach außen.
4. **F03-G04** Snap 25 cm rastet Kanten nach außen ein.
5. **F03-G05** Slack 0 + Snap 0 liefert enge Hülle (Test/Debug).
6. **F03-G06** Nach Translation-Transform liegen Rechteck-Ecken korrekt verschoben.
7. **F03-G07** Überstand der Roboterzone zur engen Hülle bleibt im Rahmen Slack+Snap.
8. **F03-G08** Mehrere Legacy-Polygone eines Raums erzeugen mehrere Rechtecke.
9. **F03-G09** L-Form wird bewusst mit einem losen Rechteck abgedeckt (Überputzen ok).
10. **F03-G10** Ergebnis ist Valetudo-tauglich (4 Ecken / pA–pD).

### Schlecht-Fälle (25)

1. **F03-S01** Transform fehlt → Umrechnung für Clean/Nav abgelehnt.
2. **F03-S02** Polygon leer.
3. **F03-S03** Alle Punkte identisch (degeneriert).
4. **F03-S04** Slack > 50.
5. **F03-S05** Negativer Slack.
6. **F03-S06** Negativer Snap.
7. **F03-S07** Confidence zu niedrig — Rechtecke werden nicht an den Roboter geschickt.
8. **F03-S08** Live-Koordinaten nach kaputter Transform (NaN).
9. **F03-S09** Rechteck mit x1>x2 nach Bug — Normalisierung oder Fehler.
10. **F03-S10** Extrem großes Rechteck (ganze Map + Slack) — noch gültig, aber dokumentiert.
11. **F03-S11** Grid-Modus mit `grid_cm` ≤ 0.
12. **F03-S12** Grid-Modus ohne Floor-Bezug liefert leere Cover → Fallback auf loses Rechteck.
13. **F03-S13** Polygon nur 2D-Linie (Fläche 0) — robustes Verhalten.
14. **F03-S14** Sehr große Koordinaten (Overflow-Risiko).
15. **F03-S15** Gemischte int/float-Punkte — akzeptiert.
16. **F03-S16** Falsche Punktstruktur `[[x],[y]]`.
17. **F03-S17** Room ohne `polygon_cm` in Storage.
18. **F03-S18** Doppelte Umrechnung ohne neues Match liefert stabile Rechtecke (Determinismus).
19. **F03-S19** Slack+Snap kombiniert überschreitet „gefühlte“ 50 cm stark wegen Snap-Korn — Policy: Snap ≤50, dokumentiert testen.
20. **F03-S20** Zone-API bekommt leere `rectangles`-Liste → Fehler vor PUT.
21. **F03-S21** Iterationswert ungültig an Zone-Payload.
22. **F03-S22** Rechtecke in Golden-cm fälschlich ohne Transform an Roboter — darf nicht passieren.
23. **F03-S23** Rotation der Transform verdreht AABB (größer) — Überstand trotzdem begrenzt behandeln/loggen.
24. **F03-S24** Concurrent Clean zweier Räume mit überlappenden Rechtecken — sequentielle Policy.
25. **F03-S25** Valetudo lehnt Zone-Payload ab → Fehler nach außen.

---

## F04 — Matching Live-Karte ↔ Golden Map

Dock-Anker, Wand-Score, Transform, Schwellwerte.

### Gut-Fälle (10)

1. **F04-G01** Identity-Match Golden↔Golden → dx/dy≈0, Confidence hoch.
2. **F04-G02** Reine Translation der Live-Karte wird als dx/dy erkannt (Raster + ICP-Nachschärfung, nicht stillschweigend 0).
3. **F04-G03** Dock-Rotation: kleine Abweichung (±~2°) **und** Wand-Ausrichtung (±90°/180°) werden gefunden (Kardinal-Hotspots + Feinsuche 0,3°, danach ICP); Transform speichert `theta`.
4. **F04-G04** Confidence = **Live→Golden** Likelihood-Feld (Olson, σ≈1 px): alle Live-Wandpunkte gegen einmal verschmiertes Golden-Feld; 100 %, wenn Live exakt auf Golden sitzt. Kein hartes Nullsetzen bei Teilkarte/ohne Dock. Winzige Scribble-Karten werden nur weich nach Wandlänge abgewichtet (Floor ≥0,15), nicht auf 0 gezwungen.
5. **F04-G05** dx/dy/theta-Sensoren aktualisieren sich; bei verschobenen Wänden kein Fake-100%; 1‑Pixel-Versatz ohne Korrektur-Transform scored weich (Feld > 0); Restversatz weit vom Dock nach Match kleiner als nur Dock-Anker. Mehrere Dock-Stationen (Plural) sind Init-Anker für Partikel.
6. **F04-G06** Match nach erfolgreicher Kartierfahrt überschreitet `min_confidence_post`.
7. **F04-G07** Workflow-Status wird `matched`.
8. **F04-G08** Charger auf beiden Karten vorhanden → Anker-Match.
9. **F04-G09** Erneutes Match aktualisiert `last_match_at`. Editor-Auto-Rematch bei neuer Live-`nonce` ist vorübergehend **aus** (`EDITOR_AUTO_REMATCH=False`), weil der feine Match die Card/HA zu träge machte; explizites Match/Scan/`ensure_match` rematcht weiter.
10. **F04-G10** Editor zeigt nach Match projizierbare Robot-Pose.

### Schlecht-Fälle (25)

1. **F04-S01** Keine Golden Map.
2. **F04-S02** Live-Map HTTP-Fehler.
3. **F04-S03** Live-Map ohne Walls.
4. **F04-S04** Live-Map ohne Floor.
5. **F04-S05** Kein Charger auf Golden und Live → Fallback-Pfad, Confidence ggf. niedrig.
6. **F04-S06** Confidence unter `min_confidence_post`.
7. **F04-S07** Confidence unter `min_confidence_early` (Workflow 2).
8. **F04-S08** Komplett andere Etage / andere Silhouette.
9. **F04-S09** Leere Live-Map nach Neustart.
10. **F04-S10** Match während Roboter noch fährt und Karte unvollständig — niedrige Confidence; ICP bricht ab bzw. hebt den Score nicht, wenn zu wenige Wand-Assoziationen (kein Fake-Match).
11. **F04-S11** Korrupte compressedPixels.
12. **F04-S12** pixelSize unterschiedlich Golden vs Live — dokumentiertes Verhalten.
13. **F04-S13** Translations-Kandidaten um θ≈0 bleiben im Suchfenster; Kardinal-Rotationen dürfen dx/dy verschieben.
14. **F04-S14** Negativer/unsinniger Schwellwert in Options — Validierung.
15. **F04-S15** Schwellwert > 1.
16. **F04-S16** Parallel zwei Match-Aufrufe — kein inkonsistenter Transform-Mix.
17. **F04-S17** Storage speichert Transform nicht → nach Reload verloren (Bug-Fall).
18. **F04-S18** Workflow bleibt fälschlich `matched` trotz Score 0; bzw. gespeicherte Identity mit Confidence 1.0 nach Golden-Save wird nach Live-Nonce-Wechsel nicht als frischer 100%-Match angezeigt.
19. **F04-S19** Auth-Fehler beim Live-Abruf.
20. **F04-S20** Timeout Live-Abruf.
21. **F04-S21** Map-Klasse unerwartet / Vendor-Format-Änderung.
22. **F04-S22** Match ohne Wall-Overlap-Score-Berechnung (Exception) → failed.
23. **F04-S23** Options-Reload mitten im Match.
24. **F04-S24** Entry unload während Match.
25. **F04-S25** Diagnostics zeigen Score, aber keine Secrets.

---

## F05 — Live-Pose auf die Golden Map projizieren

Inverse Transform, Winkel, Kartenanzeige.

### Gut-Fälle (10)

1. **F05-G01** Bei Identity-Transform entspricht Golden-Pose der Live-Pose.
2. **F05-G02** Bei bekannter Translation liegt Pose = Live − (dx,dy).
3. **F05-G03** Roundtrip apply→invert rekonstruiert Golden-Punkt.
4. **F05-G04** Winkel wird um theta korrigiert angezeigt.
5. **F05-G05** Editor markiert Pose als `projected: true`.
6. **F05-G06** Charger auf Golden bleibt Referenz neben Roboterpunkt.
7. **F05-G07** Regelmäßiger Refresh aktualisiert die Pose.
8. **F05-G08** Pose innerhalb Golden-BBox bei sinnvollem Match.
9. **F05-G09** Docked am Charger → Pose nahe Charger auf Golden.
10. **F05-G10** Kartendarstellung rendert Roboterpunkt ohne Crash.

### Schlecht-Fälle (25)

1. **F05-S01** Keine Transform → nicht projiziert.
2. **F05-S02** Keine robot_position in Live-Map.
3. **F05-S03** robot_position unvollständig (nur eine Koordinate).
4. **F05-S04** Live-Map fehlt komplett.
5. **F05-S05** Confidence schlecht, Pose trotzdem angezeigt aber als unzuverlässig gekennzeichnet (Policy).
6. **F05-S06** Extreme theta → Winkel-Normalisierung.
7. **F05-S07** Pose weit außerhalb Golden-BBox nach Fehlmatch — Warnung.
8. **F05-S08** NaN in robot points.
9. **F05-S09** Refresh-Intervall 0 / negativ in Card-Config.
10. **F05-S10** Card ohne Hass-Objekt — kein WS-Spam-Crash.
11. **F05-S11** Invert-Mathematik-Regression (Vorzeichenfehler).
12. **F05-S12** pixelSize 0 in Map — Division abfangen.
13. **F05-S13** Gleichzeitiges Match ändert Transform während Render.
14. **F05-S14** Alte Pose nach Cancel Navigation nicht eingefroren falsch.
15. **F05-S15** Fehlendes angle-Meta → Pose ohne Richtung ok.
16. **F05-S16** Editor `fetch_live: false` → keine Fake-Pose erfinden.
17. **F05-S17** Falsche Einheit (px statt cm) — Regressionstest.
18. **F05-S18** Doppelte Entities robot_position — deterministische Wahl.
19. **F05-S19** Karte 5120er-Space, Pose am Rand.
20. **F05-S20** UI bei fehlender Golden: Hinweis statt leerem Crash.
21. **F05-S21** Sehr hoher devicePixelRatio Canvas — Render ok.
22. **F05-S22** Websocket liefert Pose, REST Map nicht — kein Mischzustand ohne Klarheit.
23. **F05-S23** Zeitzone/`last_match_at` irrelevant für Pose; kein Blocker.
24. **F05-S24** Projektion mit theta≠0 und Translation kombiniert (bekanntes Sample).
25. **F05-S25** Pose-Update darf Storage nicht mit Map-Müll fluten.

---

## F06 — Zone anfahren (GoTo-Kette zum Raum)

Existierende Raum-ID → Ziel in Live → A* → Waypoints → GoTo-Sequenz.

### Gut-Fälle (10)

1. **F06-G01** Existierende Zone/Raum-ID als Navigationsziel akzeptieren.
2. **F06-G02** Pfad auf befahrbarer Live-Fläche (Freespace/Floor) zur Zone finden — Route bleibt auf Floor-Zellen.
3. **F06-G03** Wegpunkte mit sinnvollem Abstand (≥70 cm, Ziel ~120 cm) erzeugen; Sehnen zwischen Wegpunkten schneiden keine Walls.
4. **F06-G04** Ersten GoTo-Punkt erfolgreich senden.
5. **F06-G05** Ankunft im Radius eines Wegpunkts erkennen.
6. **F06-G06** Gesamte Kette bis Raumziel abschließen (`arrived`).
7. **F06-G07** Navigationsfortschritt (Index/Total) in State/UI.
8. **F06-G08** Geplante Route auf Golden als gelbe Linie sichtbar.
9. **F06-G09** Zielpunkt ist die **geometrische/begehbare Raummitte** im Raumpolygon (live-Koordinaten; `goal_inside_room_live` / Centroid, ggf. auf Floor snappen). Expanded Zonen-AABBs dürfen nicht als GoTo-Ziel dienen. Fehlt Live-Floor im Raum (Partial-Scan): Raummitte bleibt gültig, Routing über Golden-Fusion-Pfad — **kein** Abbruch mit „no walkable interior floor cell“. Ankunft bei ≤1,5 m (`DEFAULT_ROOM_CENTER_ARRIVAL_CM`); nur „irgendwo im Raum“ reicht nicht. Helper `goal_approach_live` (Türnähe) bleibt für Fusion-Tests (F31), steuert aber die normale Raum-Anfahrt nicht mehr.
10. **F06-G10** Nach Ankunft Workflow nicht mehr `navigating`.

### Schlecht-Fälle (25)

1. **F06-S01** Zone existiert nicht in den Golden-/Room-Daten.
2. **F06-S02** Kein Freespace-Pfad zur Zone (Wand/Barrier trennt Start und Ziel) → `NoPathError`, **kein** Geradeaus-Fallback durch Walls.
3. **F06-S03** Keine Golden Map.
4. **F06-S04** Kein erfolgreiches Match / Confidence zu niedrig.
5. **F06-S05** Keine Live-Floor-Layer (Neustart ohne Kartierung).
6. **F06-S06** Keine Roboterpose.
7. **F06-S07** Valetudo GoTo API Fehler.
8. **F06-S08** Timeout an einem Wegpunkt.
9. **F06-S09** Roboter busy (cleaning) und lehnt GoTo ab.
10. **F06-S10** `cancel_navigation` bricht ab und sendet Stop.
11. **F06-S11** Strikter Helper `require_floor=True`: Raumpolygon ohne Live-Floor-Innenpunkt → ValueError. Nav/Mission nutzen `require_floor=False` und fallen auf geometrisches Ziel zurück.
12. **F06-S12** Startzelle nicht nahe Floor.
13. **F06-S13** Zielzelle nicht nahe Floor.
14. **F06-S14** Leere Waypoint-Liste trotz „Erfolg“ — darf nicht als arrived gelten.
15. **F06-S15** Unbekannte `entry_id`.
16. **F06-S16** Navigation ohne Raumname.
17. **F06-S17** Zweiter Navigate-Aufruf während laufender Navigation — Cancel/Queue-Policy.
18. **F06-S18** HA unload während Navigation.
19. **F06-S19** Map verschwindet mitten in der Sequenz (Roboter-Reset).
20. **F06-S20** Ankunftsradius 0 → praktisch nie arrived (Config/Defaults testen).
21. **F06-S21** Wegpunkt-Koordinaten vertauscht x/y — Regression.
22. **F06-S22** Pfad darf Walls nicht schneiden (weder Downsample-Brücke über dünne Wände noch Chord-Thinning noch Straight-Fallback).
23. **F06-S23** Extrem langer Pfad (Performance/Timeout gesamt).
24. **F06-S24** Status `error` vom Roboter während GoTo.
25. **F06-S25** Nach Fehlschlag bleibt UI/State nicht ewig `navigating`.

---

## F07 — Punkt anfahren (einzelnes GoTo / Wegpunkt)

Einzelziel in erreichbarer Area; Baustein der Kette und direkter GoTo.

### Gut-Fälle (10)

1. **F07-G01** Punkt liegt auf Floor der Live-/Session-Karte → GoTo erlaubt.
2. **F07-G02** Punkt nahe Floor (Snap auf nächste Floor-Zelle) → GoTo erlaubt.
3. **F07-G03** GoTo-Payload an Valetudo hat korrekte cm-Koordinaten.
4. **F07-G04** Ankunft innerhalb `arrival_cm` wird erkannt.
5. **F07-G05** Status idle/docked nahe Ziel wird als Ankunft akzeptiert (Policy).
6. **F07-G06** Punkt als Zwischen-Waypoint einer Kette funktioniert.
7. **F07-G07** Punkt als finales Raumziel funktioniert.
8. **F07-G08** Settle-Wartezeit nach GoTo-Sendung wird eingehalten.
9. **F07-G09** Fortschritt enthält `target_cm` und `robot_cm`.
10. **F07-G10** Erfolgreicher Einzelpunkt setzt Progress-Message sinnvoll.

### Schlecht-Fälle (25)

1. **F07-S01** Punkt nicht in erreichbarer Area (kein Floor in Reichweite).
2. **F07-S02** Punkt außerhalb Map-BBox.
3. **F07-S03** Punkt in Wall-Pixel.
4. **F07-S04** Punkt mit NaN/Inf.
5. **F07-S05** Negativ unsinnige Extreme ohne Floor.
6. **F07-S06** GoTo ohne Auth.
7. **F07-S07** GoTo HTTP 400/500.
8. **F07-S08** Timeout ohne Ankunft.
9. **F07-S09** Roboter bewegt sich vom Ziel weg (Stuck/Escape) bis Timeout.
10. **F07-S10** Keine Pose zum Distanzmessen.
11. **F07-S11** arrival_cm negativ.
12. **F07-S12** Poll-Intervall 0 → Busy-Loop verhindern.
13. **F07-S13** Punkt in Golden-cm fälschlich ohne Transform als Live gesendet.
14. **F07-S14** Doppeltes GoTo zum selben Punkt spammt API — Rate/Skip-Policy.
15. **F07-S15** Cancel genau zwischen Send und Poll.
16. **F07-S16** State-API liefert unbekanntes Statusformat.
17. **F07-S17** Map-API während Warten fehlerhaft.
18. **F07-S18** Ziel springt (Raum geändert) mitten in Anfahrt.
19. **F07-S19** Wegpunkt-Abstand 0 erzeugt Duplikate — Dedupe/Handling.
20. **F07-S20** Einzelpunkt gleich Startpose → sofort arrived, kein Endlos-GoTo.
21. **F07-S21** Floating-Rundung cm vs px Drift.
22. **F07-S22** Roboter berichtet Pose, Status bleibt ewig `going`.
23. **F07-S23** Basic Stop nach Fehlschlag wird versucht.
24. **F07-S24** UI zeigt Zielpunkt, obwohl API abgelehnt hat — kein Fake-Erfolg.
25. **F07-S25** Punkt in nicht gematchter Session (falsches Koordinatensystem).

---

## F08 — Anfahren und putzen (Navigation + Zone Cleaning)

`clean_rooms` mit `navigate: true/false`, Sequenz mehrerer Räume.

### Gut-Fälle (10)

1. **F08-G01** Ein Raum als Ad-hoc-Mission (`async_start_room_clean`): `_ensure_match(scan_if_needed=True)` (schwach → F11-Suchfahrt), dann Anfahren zur **geometrischen/begehbaren Raummitte** (nicht Zonenrand). Zonen kommen aus Golden-Heuristik und werden nur per Transform nach Live projiziert. Fehlt Live-Floor im Zielraum, bleibt die Raummitte als Ziel gültig; Anfahrt über Golden-Fusion-Routing. Schon ≤1,5 m von der Raummitte → Nav überspringen. Danach Zone-Clean: **alle Zonen des Raums in Batches à max. `DEFAULT_ZONE_CLEAN_BATCH_SIZE` (5, Vendor-`zoneCount.max`)** in einem `ZoneCleaningCapability`-Aufruf, weitere Batches nur wenn >5.
2. **F08-G02** `navigate: true` Default; Match ≥ Schwellwert → kein blockierendes Rematch wegen Live-Nonce; Mission bricht nicht ab, wenn Live-Matching im Hintergrund fertig wird.
3. **F08-G03** `navigate: false` sampelt Live-Zonen und putzt ohne Nav.
4. **F08-G04** Nach Match/Travel: Live-Zonen aus Heuristik (F24), nicht mehr ein loses Raum-AABB.
5. **F08-G05** Iterationszahl des Raums wird an Valetudo übergeben.
6. **F08-G06** Missions-Phasen: (1) einmal `_ensure_match`, (2) Zonen sampeln, (3) Nav `ensure_match=False` zur **Raummitte** (`goal_inside_room_live` / Polygon-Centroid auf befahrbarer Fläche) **nur wenn Roboter weiter als 1,5 m (`DEFAULT_ROOM_CENTER_ARRIVAL_CM`) von der Raummitte entfernt ist** (sonst direkt Zone clean); Ankunft bei ≤1,5 m zur Raummitte, danach Annahme dass Zonen von dort erreichbar sind, (4) Zone clean, (5) nächste Raummitte — zwischen Phasen kein blockierendes `async_match`, Mission läuft durch.
7. **F08-G07** Nach Zone-/Batch-Clean: Status aus ``StatusStateAttribute`` (HA zeigt oft „Rückkehr zur Ladestation“ = Valetudo ``returning``). Solange noch weitere Batches/Räume offen sind, wird die automatische Dock-Rückfahrt (`returning`/`docking`/`docked`/… ) per wiederholtem `stop` abgebrochen und die nächste Arbeit direkt gestartet. Kurzes `cleaning→idle→returning` darf die Wait nicht vorzeitig beenden (Grace + engeres Polling bei `suppress_dock_return`). Nach der **letzten** Arbeit darf `returning` als fertig gelten.
8. **F08-G08** Zone-Clean läuft onboard: nach `clean` Roboter in Ruhe bis der Batch fertig ist — kein `stop`, keine neuen Zonenpunkte *während*dessen. Erst wenn der Batch endet und noch Arbeit offen ist, wird die Dock-Rückfahrt unterbunden. Live-Matching darf den Transform aktualisieren; genutzt wird er erst für die *nächste* Phase/Batch. Nur `scanning` unterdrückt Rematch.
9. **F08-G09** Nach Missionsende wieder Live-Matching erlaubt (workflow darf wieder MATCHED/FAILED setzen).
10. **F08-G10** Karten-Button „Anfahren + putzen“ für selektierten Raum.

### Schlecht-Fälle (25)

1. **F08-S01** Keine Räume konfiguriert.
2. **F08-S02** Unbekannte Raumliste teilweise ungültig.
3. **F08-S03** Navigation scheitert → kein Zone Clean danach.
4. **F08-S04** Zone Clean API Fehler nach erfolgreicher Nav.
5. **F08-S05** Match-Confidence unter Schwellwert → Anfahren/Putzen scheitert sichtbar **ohne** Auto-Scan; explizites `scan_until_matchable` bleibt optional.
6. **F08-S06** Keine Session-Karte nach Neustart.
7. **F08-S07** Leere Rechteckliste trotz Raum.
8. **F08-S08** Timeout Warten auf idle nach Clean.
9. **F08-S09** Roboter Status `error` während Clean.
10. **F08-S10** Cancel Navigation mitten in Multi-Room-Sequenz.
11. **F08-S11** `navigate: false` trotz unerreichbarer Zone (Roboter dock) — Vendor kann scheitern; Fehler sichtbar. Letzte Zone einer Sequenz: Dock-Rückfahrt wird nicht abgebrochen.
12. **F08-S12** Parallel zweites `clean_rooms` — keine doppelte Steuerung ohne Policy.
13. **F08-S13** Entry unload während Clean-Sequenz.
14. **F08-S14** Raum zwischen Nav und Clean gelöscht.
15. **F08-S15** Transform ändert sich stark während einer laufenden Zone (Rematch) — laufende Zone wird nicht abgebrochen/neu gesendet; neuer Transform erst nach Zone-Ende für die nächste Zone. Falsch-Positiv: `returning` mitten in Zone (Flag noch zone) wird nicht als Dock-Abbruch gewertet.
16. **F08-S16** Valetudo Zone action falsch (`start` statt `clean`) → 400, Roboter bleibt idle nach Anfahren; Payload muss ``action: clean`` sein.
17. **F08-S17** Mehr Zonen als Vendor-`zoneCount.max` (5): in Batches à ≤5 splittet `async_run_zone` / `iter_zone_batches`; kein unbegrenzter Einzel-PUT.
18. **F08-S18** Clean ohne vorheriges Match und ohne Golden.
19. **F08-S19** Multi-Room: Fehler bei Raum 2 nach Erfolg Raum 1 — klarer Partial-State.
20. **F08-S20** HA Service-Timeout bei sehr langer Sequenz — Task weiter/Status abfragbar.
21. **F08-S21** Falscher Parameter `zones` vs `rooms` gemischt leer.
22. **F08-S22** Iterations-Override ungültig.
23. **F08-S23** Stop von außen (User vacuum.stop) → Sequenz erkennt Idle/Abbruch.
24. **F08-S24** Zone-Befehl startet nicht (Vacuum bleibt idle) → kein stiller Erfolg; Fehler statt „fertig“.
25. **F08-S25** Nach Fehlschlag bleibt `cleaning_zones` hängen.

---

## F09 — Workflows (Post-Map / Early-Match)

Workflow 1 nach Mapping; Workflow 2 Schwellwerte/Option; Start Full Clean.

### Gut-Fälle (10)

1. **F09-G01** `start_post_map_workflow` startet Vacuum Clean.
2. **F09-G02** Workflow-State wird `mapping`.
3. **F09-G03** Nach Docked + Match → `matched` bei ausreichender Confidence.
4. **F09-G04** Danach Clean/Nav gemäß Workflow 1 möglichbar.
5. **F09-G05** Options: `min_confidence_post` wird gelesen.
6. **F09-G06** Options: `min_confidence_early` wird gelesen.
7. **F09-G07** `enable_early_match` true speichert Option.
8. **F09-G08** Sensor Workflow-State spiegelt Phasen.
9. **F09-G09** Erfolgreicher Durchlauf Mapping→Match→ein Raum putzen.
10. **F09-G10** Idle-Zustand nach Abschluss/Abbruch erreichbar.

### Schlecht-Fälle (25)

1. **F09-S01** Vacuum-Entity fehlt / ungültig.
2. **F09-S02** `vacuum.start` schlägt fehl.
3. **F09-S03** Mapping bricht mit error ab.
4. **F09-S04** Match nach Mapping unter Post-Schwellwert → `failed`.
5. **F09-S05** Early-Match ausgelöst trotz `enable_early_match: false` — darf nicht.
6. **F09-S06** Early-Match unter Early-Schwellwert — kein Abort/Clean.
7. **F09-S07** Everyday ohne Mapping (bewusst nicht unterstützt) — kein stiller Erfolgspfad.
8. **F09-S08** Workflow-State inkonsistent (cleaning ohne Match).
9. **F09-S09** Neustart HA mitten in `mapping` — Recovery/Idle.
10. **F09-S10** Options-Werte außerhalb 0..1.
11. **F09-S11** Early-Schwellwert < Post-Schwellwert unlogisch — dokumentieren/testen.
12. **F09-S12** Doppelter start_post_map_workflow.
13. **F09-S13** Match während mapping ohne genug Karte.
14. **F09-S14** Clean während mapping ohne Match.
15. **F09-S15** Navigation während mapping ohne Floor.
16. **F09-S16** Workflow `failed` wird nicht angezeigt.
17. **F09-S17** Automation-Beispiel mit falscher Entity.
18. **F09-S18** Docked erkannt, aber Map noch alt/leer.
19. **F09-S19** Roboter kehrt nicht zum Dock zurück — Workflow hängt.
20. **F09-S20** Manuelles vacuum.stop unterbricht Workflow unklar — State-Klärung.
21. **F09-S21** Entry-Options ändern sich live — nächster Schritt nutzt neue Werte.
22. **F09-S22** Sensor unique_id Kollision nach Reconfigure.
23. **F09-S23** Start Workflow ohne Valetudo-Erreichbarkeit.
24. **F09-S24** Parallel Workflow + manuelles navigate.
25. **F09-S25** Nach failed kein automatisches Blind-Clean.

---

## F10 — Home-Assistant-Anbindung (Config, Services, WebSocket, UI)

Config Flow, Options, Services, WS, Lovelace-Karte, Diagnostics.

### Gut-Fälle (10)

1. **F10-G01** Config Flow mit gültigem Vacuum + Valetudo-Login legt Entry an.
2. **F10-G02** Options Flow speichert Schwellwerte.
3. **F10-G03** Services sind nach Setup registriert.
4. **F10-G04** WebSocket `list_entries` liefert Instanz.
5. **F10-G05** WebSocket `get_editor` liefert Kartenpayload.
6. **F10-G06** Frontend-Karte wird geladen (`custom:robots-second-brain-card`).
7. **F10-G07** Unload entfernt Services wenn letzte Instanz weg.
8. **F10-G08** Diagnostics ohne Passwort.
9. **F10-G09** Mehrere Instanzen unterscheidbar per `entry_id`.
10. **F10-G10** Deutsche/englische Strings für Config sichtbar.

### Schlecht-Fälle (25)

1. **F10-S01** Config Flow: Vacuum fehlt.
2. **F10-S02** Config Flow: Host leer.
3. **F10-S03** Config Flow: cannot_connect.
4. **F10-S04** Config Flow: invalid_map.
5. **F10-S05** Bereits konfigurierter Vacuum → abort already_configured.
6. **F10-S06** Service ohne Entry bei mehreren Instanzen ohne `config_entry_id`.
7. **F10-S07** Service mit unbekannter Entry-ID.
8. **F10-S08** WS-Typ unbekannt.
9. **F10-S09** WS-Payload Schema verletzt.
10. **F10-S10** Card ohne Integration → Fehlermeldung in UI.
11. **F10-S11** Card Config kaputt (refresh negativ).
12. **F10-S12** Static Path nicht registriert → 404 Karte.
13. **F10-S13** Doppel-Registrierung Frontend ohne Fehler/Loop.
14. **F10-S14** Service-Remove bei Unload unvollständig.
15. **F10-S15** Platform setup fail rollt Entry zurück.
16. **F10-S16** Options Flow ohne config_entry-Kontext.
17. **F10-S17** HA Version ohne StaticPathConfig-API — dokumentierte Mindestanforderung.
18. **F10-S18** Token/Password in Logs.
19. **F10-S19** Lovelace Resource manuell doppelt — Card trotzdem einmal define.
20. **F10-S20** Websocket während HA-Shutdown.
21. **F10-S21** Service-Aufruf mit Extra-Unknown-Keys (voluptuous).
22. **F10-S22** Diagnostics bei fehlendem Coordinator.
23. **F10-S23** Reconfigure Host auf unerreichbar.
24. **F10-S24** Entity rename Vacuum bricht Config-Data (bekannte HA-Falle) — dokumentieren/testen Hinweis.
25. **F10-S25** Card-Editor dispatch config-changed fehlerhaft — Config bleibt stabil.

---

## F11 — Scan-bis-matchbar (Hybrid: 2 min Reinigung, dann GoTo, max. 10 min)

Wenn die Live-Karte gegen Golden **nicht ausreichend** matcht, startet die Suchfahrt
zuerst eine normale **Reinigung** (BasicControl `start`, Default **120 s**). Der V1
findet so selbst Freiraum — ohne GoTo-Ziele, die oft mit „cannot reach the target
point“ scheitern. Reicht die Confidence danach noch nicht, folgt Phase 2:
**GoTo Richtung neuen Freespace** — Ziele an der Grenze zu **unbekanntem** Kartengebiet
(nicht nur Wandkanten), möglichst weit vom bekannten Floor-Schwerpunkt und von
bereits besuchten Hops. Geplante Pfade/`target_cm` werden für die Card gemeldet
(`path_cm` → `last_nav_path_*`). Ziel: erreichbare Fläche schnell wachsen lassen,
dann Confidence ≥ Schwellwert. Harte Obergrenze: **10 Minuten**. Beim Verlassen
wird eine laufende Reinigung gestoppt.

Confidence = **min**(Wand-Trefferquote Golden→Live, Live→Golden). Nur Wände;
Floor/Räume zählen nicht. Siehe Matcher `match_confidence`.

### Gut-Fälle (10)

1. **F11-G01** Live bereits ≥ Schwellwert → sofort Erfolg, **kein** `start`, kein GoTo.
2. **F11-G02** Unter Schwellwert; nach Reinigungs-Start und gewachsener Live-Karte → Match ≥ Schwellwert; `stop` am Ende.
3. **F11-G03** GoTo-Scan-Ziele (Phase 2) liegen auf Floor, nicht in Wall-Zellen; echte Frontier = Nachbar unbekannt (nicht nur Wand).
4. **F11-G04** Früher Erfolg beendet den Scan ohne Reinigung/GoTo.
5. **F11-G05** Custom-Schwellwert wird respektiert.
6. **F11-G06** Fortschritt: Versuchszähler, Confidence, `mode=cleaning`/`goto`, Zwischen-Transform; in GoTo-Phase `path_cm` + `target_cm` gesetzt.
7. **F11-G07** GoTo-Ziele: Separation zu Besuchten; Bad+Korridor bevorzugt Ziel Richtung unerkundetem Korridor (nicht Wand-Pendeln).
8. **F11-G08** Nach Erfolg ist die gespeicherte Transform die zuletzt gemessene Match-Transform.
9. **F11-G09** Service `scan_until_matchable` setzt Workflow auf `scanning` bis Ende.
10. **F11-G10** Cancel während Reinigungs-Phase → `CancelledError`, `stop` gesendet, nicht `matched`.

### Schlecht-Fälle (25)

1. **F11-S01** Unbrauchbare/leere Map → Abbruch.
2. **F11-S02** Dauerhaft kein Floor in der Reinigungsphase → Timeout, kein Endlosloop.
3. **F11-S03** Timeout bei dauerhaft niedriger Confidence.
4. **F11-S04** Reinigungs-`start` schlägt fehl → Abbruch.
5. **F11-S05** Auth/401 beim Map-Abruf → Abbruch.
6. **F11-S06** Map-Abruf schlägt fehl → Abbruch.
7. **F11-S07** Fehlende Roboterpose: Reinigungsphase läuft trotzdem; kurzes Budget → Timeout (kein Pose-Abort).
8. **F11-S08** `max_seconds` ≤ 0 → Validierung.
9. **F11-S09** `min_confidence` außerhalb 0…1 → Validierung.
10. **F11-S10** Parallel zweiter Scan → abgelehnt/serialisiert.
11. **F11-S11** Roboter-Status `error` → Abbruch.
12. **F11-S12** Roboter schon `cleaning` → kein zweites `start`; am Ende `stop`; Timeout wenn Match schwach.
13. **F11-S13** Nur Wall-Layer → wie S02 (Timeout in Reinigungsphase).
14. **F11-S14** `clean_phase_seconds=0` + winzige Floor-Insel → GoTo ohne Ziele → Timeout.
15. **F11-S15** Andere Etage → Timeout, kein Falsch-`matched`.
16. **F11-S16** HA-Unload mitten im Scan → Cancel, kein Crash.
17. **F11-S17** Cancel während Reinigungs-Poll → nicht `matched`, `stop` gesendet.
18. **F11-S18** `max_seconds` > 600 ohne Override → auf 600 geklemmt.
19. **F11-S19** Kaputte Map-JSON → Abbruch.
20. **F11-S20** Match wirft unerwartet → Abbruch.
21. **F11-S21** Unbekannte `entry_id` am Service.
22. **F11-S22** Scan ohne konfigurierte Integration.
23. **F11-S23** Fortschritts-Callback wirft → kontrollierter Abbruch.
24. **F11-S24** Clock-Mock: synthetischer Timeout ohne echte Wartezeit.
25. **F11-S25** Nach Timeout: Status `timeout`, nicht `matched`; Confidence unter Schwellwert.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F11-G01… | `tests/katalog/f11_scan_match.py` / `tests/test_katalog.py` |
| F11-G01 / G02 + F08-G01 / S05 (Suchfahrt vor Clean) | `tests/ha/e2e/test_ensure_match_scan.py` (pro Fall siehe Abdeckungszeilen oben) |
| F11-S01… | dito; HA-only → Skip + `tests/BLOCKERS.md` |

---

## F12 — Live-Kartenansicht und Overlay

Ohne Golden die Live-Karte in der Card zeigen (kein Blind-Speichern). Mit Golden Umschalter Live / Golden / Overlay. Overlay nur nach Match (Transform): Live-Wände im Golden-Koordinatenrahmen. Raumzeichnen nur im Golden-Modus.

### Gut-Fälle (10)

1. **F12-G01** Ohne Golden, Live-Map verfügbar → Canvas zeigt Live (Floor/Wall), nicht nur Leer-Hinweis.
2. **F12-G02** Mit Golden: Umschalter Live ↔ Golden wechselt die sichtbare Basiskarte; Golden-Daten immer warm/amber, Live-Daten immer kühl/blau.
3. **F12-G03** Nach erfolgreichem Match mit Transform: Overlay-Modus zeigt Golden + Live-Wände (`live_on_golden`) in denselben festen Farben; Räume haben eigene Schattierungen mit Kontrast zu beiden Wandfarben. **Ausgewählter Raum** nutzt die Aktiv-Orange-Farbe (`#ef6c00` / `roomFillSelected`) mit dichterer (weniger transparenter) Fläche und orangem Kontur — nicht nur eine dünne weiße Linie. Zeichenreihenfolge Floor → Raumflächen → Wände (Golden, dann Live) → Raumkonturen, damit Wand-Überdeckung im Overlay sichtbar bleibt und Raumflächen keinen falschen „Karten-Delta“ vortäuschen.
4. **F12-G04** Standard mit Golden ist Golden-Modus (Raum-Editor bleibt nutzbar).
5. **F12-G05** Ohne Golden erzwingt die Card Live-Modus (kein Golden-/Overlay-Toggle nötig).
6. **F12-G06** `get_editor` mit `fetch_live: true` liefert `live` View-Model (gleiche Felder wie `golden`).
7. **F12-G07** Mit Transform liefert Payload `live_on_golden.wall` (Runs im Golden-Pixelraum).
8. **F12-G08** Ohne Golden, Live-Roboter → `robot_on_live` mit Pose in Live-cm.
9. **F12-G09** „Golden speichern“ aus Live-Preview → danach Golden-Ansicht und `has_golden`.
10. **F12-G10** Nach einem automatischen Abgleich ist Overlay einschaltbar (`live_on_golden` gesetzt, kein eigener Match-Knopf).

### Schlecht-Fälle (25)

1. **F12-S01** Live-Abruf 401/Auth → Card zeigt Fehler/Hinweis, kein Crash; Golden bleibt nutzbar falls vorhanden.
2. **F12-S02** Live-Abruf Timeout → `live` fehlt, Meta weist darauf hin.
3. **F12-S03** Live-JSON ohne Layer → kein `live` View-Model / leere Runs, kein Crash.
4. **F12-S04** `fetch_live: false` → kein `live`, kein `robot_on_live` erfinden.
5. **F12-S05** Overlay ohne Transform → Button disabled, Hinweis dass der Abgleich noch fehlt.
6. **F12-S06** Overlay-Klick „aktivieren“ ohne Daten ändert Ansicht nicht / bleibt Golden.
7. **F12-S07** Zeichnen im Live-Modus → keine Draft-Punkte, kein Raum-Commit.
8. **F12-S08** Zeichnen im Overlay-Modus → ebenfalls blockiert (nur Golden).
9. **F12-S09** pixelSize Live ≠ Golden bei Overlay-Transform → klarer Fehler oder Skip Overlay, kein korruptes `live_on_golden`.
10. **F12-S10** Extrem große Live-Map → Payload/Paint bleiben stabil (kein UI-Freeze-Crash).
11. **F12-S11** Refresh während Live-Modus aktualisiert Live-Daten ohne Modus-Reset auf Golden (wenn keine Golden).
12. **F12-S12** Refresh mit Golden im Live-Modus behält gewählten Modus (Sticky) oder dokumentierte Policy.
13. **F12-S13** `live_on_golden` ohne `wall`-Runs → Overlay leer aber Golden sichtbar.
14. **F12-S14** Transform identity (dx=dy=θ=0) → Overlay-Runs deckungsgleich zu Golden-Walls (Toleranz); Raumflächen dürfen die Wandpixel nicht überdecken (Wände liegen in der Paint-Order darüber).
15. **F12-S15** Verschobene Live-Map (nur Translation) → Overlay-Wände liegen nach `invert_cm` korrekt auf Golden.
16. **F12-S16** Alte Card-JS ohne Cache-Buster → nach Version-Bump laden neue Modi (Deploy-Fall).
17. **F12-S17** Doppelte Lovelace-Resource → Card define bleibt einmalig, Modi funktionieren.
18. **F12-S18** WebSocket `get_editor` parallel → letzter Payload gewinnt, kein Halb-`live`/Halb-`golden`-Mix in einem Frame.
19. **F12-S19** Unbekannte `entry_id` → Fehler, Canvas leer/Hinweis.
20. **F12-S20** Card ohne Hass → Wartezustand, kein Live-Spam.
21. **F12-S21** Live vorhanden, Golden null, Save schlägt fehl → Live bleibt sichtbar, Fehlertext.
22. **F12-S22** Match schlägt fehl → Overlay bleibt disabled, Golden unverändert.
23. **F12-S23** `live_on_golden` Feld korrupt (keine Liste) → Card ignoriert Overlay-Layer, kein Crash.
24. **F12-S24** ViewMode-State nach Disconnect/Reconnect der Card zurückgesetzt auf Policy-Default.
25. **F12-S25** Charger nur auf Live, nicht auf Golden → Live-Modus zeigt Charger; Golden-Modus nicht erfinden.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F12-G06 / G07 / G08 / S04 / S09 / S14 / S15 | `tests/katalog/f12_live_view.py` |
| F12-G01…G05 / G09 / G10 / S05 / S07 | `frontend/tests/e2e/live-view.spec.js` / `card-clicks.spec.js` |
| F12-G02 / G03 / S14 (Farben + Paint-Order) | `frontend/tests/unit/card-helpers.test.js` |
| F02-G01 / G08 / S22 (UI) | `frontend/tests/e2e/card-clicks.spec.js` |

---

## F13 — Klick-GoTo auf der Karte

Button **GoTo** aktiviert einen Klick-Modus: Mausklick setzt Ziel, Roboter fährt sofort los; neuer Klick retargetet. Liegt das Ziel nicht auf der aktuellen Live-Karte, plant die Integration über Golden-Floor-**Abschnitte** und fährt den auf der Live-Karte erreichbaren Prefix. Geplante Abschnitte/`last_nav_path_*` werden in **Live, Golden und Overlay** gezeichnet.

### Gut-Fälle (10)

1. **F13-G01** GoTo-Modus aktiv → Klick auf befahrbaren Live-Punkt startet Navigation (GoTo/Waypoints) ohne Raumauswahl.
2. **F13-G02** Ziel liegt auf Live-Floor → Direkplanung (`direct_live`), Waypoints mit ~80 cm Abstand.
3. **F13-G03** Roboter beginnt sofort (erster GoTo wird gesendet), ohne auf komplette Ketten-Ankunft der UI zu warten.
4. **F13-G04** Zweiter Klick während Navigation → alte Nav wird abgebrochen (Task + Valetudo-Motion clear), neue Route startet (Retarget); serialisiert über `_nav_start_lock`.
5. **F13-G05** Ziel nur auf Golden, nicht auf Live-Floor → Fallback `sections_frontier`: Golden-Pfad, Live-Prefix aus erreichbaren Abschnitten.
6. **F13-G06** Klick im Golden-Modus speichert Ziel in Golden-cm und transformiert korrekt nach Live.
7. **F13-G07** Klick im Live-Modus nutzt Live-cm; Golden-Pfad wird per Invert für die Visualisierung befüllt.
8. **F13-G08** Abschnitts-Pfad (`last_nav_path_cm`) ist im Live-View sichtbar (Linie + Punkte); leeres `path_cm` während `navigating` löscht die Linie nicht.
9. **F13-G09** Derselbe Pfad (`last_nav_path_golden_cm`) ist im Golden-View sichtbar; fehlt nur ein Frame, füllt Transform den anderen.
10. **F13-G10** Derselbe Pfad ist im Overlay-View sichtbar, solange die Navigation aktiv ist (oder nach Fehler zur Diagnose stehen bleibt).

### Schlecht-Fälle (25)

1. **F13-S01** GoTo-Klick ohne Golden und ohne brauchbare Live-Karte → klarer Fehler, kein Crash.
2. **F13-S02** Kein Match / Confidence zu niedrig → Navigation abgelehnt.
3. **F13-S03** Keine Roboterpose auf Live → Fehler.
4. **F13-S04** Live ohne Floor-Layer → Fehler.
5. **F13-S05** Ziel weder auf Live erreichbar noch Golden-Floor-Pfad möglich → Reject, State nicht ewig `navigating`.
6. **F13-S06** GoTo-Modus aus → Klick wählt Raum / keine Navigation.
7. **F13-S07** GoTo während Raum-Zeichnen → Zeichnen hat Vorrang oder GoTo deaktiviert Draw (Policy: GoTo beendet Draw).
8. **F13-S08** Valetudo GoTo API Fehler → Workflow `failed`, Pfad darf stehen bleiben zur Diagnose.
9. **F13-S09** Cancel während Klick-GoTo → Stop, Status nicht `navigating`.
10. **F13-S10** Unbekannte `entry_id` → Fehler.
11. **F13-S11** NaN/ungueltige Koordinaten → Reject.
12. **F13-S12** Extremes Ziel weit außerhalb beider Maps → Reject oder leerer Frontier ohne Fake-arrived.
13. **F13-S13** PixelSize Live ≠ Golden bei Fallback → robuster Umgang (Transform bleibt Quelle), kein korrupter Pfad.
14. **F13-S14** Retarget-Spam (viele Klicks) → `_nav_start_lock` + Motion-Clear, kein Doppel-GoTo-Chaos; Card-Generation verwirft veraltete Antworten.
15. **F13-S15** Overlay-Klick ohne Transform → GoTo nur wenn Match möglich, sonst Fehlerhinweis.
16. **F13-S16** Pfad-Visualisierung mit leerer Liste → keine Linie, kein Crash.
17. **F13-S17** `last_nav_path_cm` korrupt (kein Array) → Card ignoriert, kein Crash.
18. **F13-S18** HA unload während Klick-GoTo → Task endet, kein Zombie.
19. **F13-S19** Frame-Parameter falsch (`frame` weder live noch golden) → Reject.
20. **F13-S20** Ziel == Startpose → sofort arrived / kein Endlos-GoTo.
21. **F13-S21** Parallel Room-Navigate und Klick-GoTo → Retarget/Serialisierung (ein aktiver Nav-Lauf).
22. **F13-S22** Frontier-Pfad hat 0 Live-Abschnitte → klarer Fehler.
23. **F13-S23** Card ohne Hass im GoTo-Modus → kein Send, Fehler/Wartehinweis.
24. **F13-S24** Nach Fehlschlag bleibt UI bedienbar (GoTo-Modus kann erneut genutzt werden).
25. **F13-S25** GoTo-Modus sticky über Refresh, bis User deaktiviert oder Navigation-Cancel (dokumentierte Policy: sticky bis Toggle).

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F13-G02 / G05 / G06 / S01 / S05 / S11 / S19 / S20 / S22 | `tests/katalog/f13_click_goto.py` |
| F13-G08 / G09 / G10 / S08 (Pfad nicht löschen / Frames) | `tests/katalog/f13_nav_path_paint.py` |
| F13-G01 / G04 / G08 / G09 / G10 / S06 / S07 | `frontend/tests/e2e/card-goto.spec.js` |

---

## F14 — Live-Rerouting bei neuen Hindernissen

Während einer laufenden GoTo-Kette wird die Live-Karte weiter gelesen. Erscheinen neue Wände/Hindernisse (Floor-Loch oder Wall auf dem Restpfad), plant die Integration die Restroute vom aktuellen Roboter zum Ziel neu — ohne Wall-Cut. Scheitert die Neuplanung, ist das ein normaler Fehler.

### Gut-Fälle (10)

1. **F14-G01** Restroute noch freies Freespace → kein Reroute, Navigation läuft unverändert weiter. String-Pull-/Fused-Sehnen, die Clearance nur schneiden aber A*-verbunden bleiben, zählen **nicht** als Blockade.
2. **F14-G02** Neues Hindernis blockiert Chord/Waypoint auf Floor (keine A*-Alternative auf Clear) → `remaining_route_blocked` true.
3. **F14-G03** Restroute mit A*-Lücke (z. B. Insel-Waypoint) → erfolgreiches Replan auf verbundenem Freespace; `reroute_count` steigt.
4. **F14-G04** Nach Reroute wird neuer erster Waypoint per GoTo gesendet.
5. **F14-G05** `progress.path_cm` und Editor-`last_nav_path_*` aktualisieren sich nach Reroute (UI-Linie folgt).
6. **F14-G06** Ziel (`goal_cm`) bleibt über Reroutes hinweg stabil.
7. **F14-G07** Mehrere aufeinanderfolgende Hindernisse → beliebig viele Reroutes bis Ankunft (Umplanen ist Normalzustand; Zähler nur Info). Zeitbudget `max_duration_s` (Default 15 min) begrenzt die Fahrt, nicht die Reroute-Anzahl.
8. **F14-G08** Room-Navigate und Point-Navigate nutzen dasselbe Reroute (goal_cm gesetzt).
9. **F14-G09** Chrome zeigt `Reroute×N` wenn `reroute_count > 0`.
10. **F14-G10** Nach erfolgreichem Reroute Ankunft am Originalziel (`arrived`).

### Schlecht-Fälle (25)

1. **F14-S01** Blockade und kein alternativer Freespace-Pfad → nach wiederholten Replan-Misses (`≥3`) `ValetudoApiError`, Status `failed`; einzelne Misses behalten die aktuelle Route.
2. **F14-S02** Live-Floor verschwindet mitten in der Nav → Reroute/Fehler, kein Fake-arrived.
3. **F14-S03** Robot nicht mehr nahe Floor → Route als blockiert behandelt.
4. **F14-S04** Waypoint liegt plötzlich auf Wall-Pixel → blockiert.
5. **F14-S05** Reroute-Spam: Mindestintervall verhindert Endlos-Replan in derselben Poll-Schleife.
6. **F14-S06** Gesamtdauer `max_duration_s` (Default 15 min) überschritten → Abbruch mit klarer Zeitmeldung; Reroute-Anzahl allein bricht nicht ab.
7. **F14-S07** `enable_reroute=false` → trotz Blockade kein Replan (Legacy/Test-Policy).
8. **F14-S08** Cancel während Reroute → `cancelled`, Stop gesendet.
9. **F14-S09** Leere Waypoint-Liste nach Trim → auf `goal` fallen oder fail (kein arrived ohne Ziel).
10. **F14-S10** NaN/kaputte Map während Poll → Fehlerpfad, kein Crash der Task-Schleife.
11. **F14-S11** Goal selbst nicht mehr auf Floor → Replan scheitert als normaler Fehler.
12. **F14-S12** Reroute-Pfad schneidet Walls → verboten (gleiche Floor-only-Planung wie F06).
13. **F14-S13** Parallel zweites `run_waypoints` während Reroute → „already running“.
14. **F14-S14** Reroute-Intervall 0 in Tests erlaubt sofortiges Replan; Produktiv-Default > 0.
15. **F14-S15** Fortschritts-Callback wirft → Navigation bricht kontrolliert ab.
16. **F14-S16** Sehr langer Restweg + häufige Map-Updates → Performance bleibt nutzbar (kein Freeze > wenige Sekunden pro Poll).
17. **F14-S17** Transform fehlt beim Sync der Golden-Pfad-Visualisierung → Live-Pfad trotzdem gesetzt.
18. **F14-S18** `path_cm` im Progress korrupt → Sync überspringt, kein Crash.
19. **F14-S19** Hindernis nur hinter dem Roboter (bereits passiert) → kein unnötiges Reroute der Restroute.
20. **F14-S20** Ankunft am Waypoint und Blockade gleichzeitig → Ankunft gewinnt für aktuellen Punkt, Rest wird beim nächsten geprüft.
21. **F14-S21** Scan-Workflow (`enable` getrennt) wird durch Nav-Reroute nicht gestartet.
22. **F14-S22** Unbekanntes `entry_id` beim Service während Nav — unabhängig; Reroute bleibt lokal im Controller.
23. **F14-S23** Roboter `stuck`/`error` Status → Fehler vor/ohne sinnloses Reroute.
24. **F14-S24** Nach failed Reroute bleibt Workflow nicht ewig `navigating`.
25. **F14-S25** Deduplizierung nach Reroute entfernt Near-Duplicates; Goal bleibt erhalten.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F14-G01…G08 / G10 / S01…S07 / S09 / S11…S14 / S19 / S25 | `tests/katalog/f14_live_reroute.py` |
| F14-G05 / G09 (UI-Pfad/Chrome) | Card nutzt `navigation.reroute_count` + `last_nav_path_*` |

---

## F15 — Roboterbreite / Footprint

Die Routenplanung plant nicht für einen unendlich dünnen Punkt, sondern für den Roboter-Körper. Der begehbare Floor wird um den Roboter-Radius (Default `DEFAULT_ROBOT_RADIUS_CM`, typisch ~15 cm) nach innen „abgeschält“ (erodiert). Die A*-Route läuft auf diesem freigeräumten Bereich, damit der Körper nicht in Wände oder enge Lücken greift. `robot_radius_cm=0` schaltet das Footprint aus (nur für Geometrie-Tests).

### Gut-Fälle (10)

1. **F15-G01** `robot_radius_px` wandelt cm in ganze Pixel (Aufrunden) um; Default liefert ≥1.
2. **F15-G02** `erode_freespace` verkleinert den Floor; Zentrum bleibt, Randzellen fallen weg.
3. **F15-G03** `plan_goto_waypoints` mit Radius liefert Waypoints nur auf freigeräumtem Floor.
4. **F15-G04** `NavigationController` speichert und nutzt `robot_radius_cm`.
5. **F15-G05** Schmaler Korridor: ohne Radius frei, mit Radius `remaining_route_blocked` true.
6. **F15-G06** `plan_point_goto_sections` respektiert Footprint auf Direct-Live-Pfad.
7. **F15-G07** Produktiver Default-Radius ist positiv (>0).
8. **F15-G08** `robot_radius_cm=0` / `radius_px=0` lässt den vollen Floor (Geometrie-Modus).
9. **F15-G09** Wand-Pixel im Footprint-Disk schließen Nachbarzellen aus dem Clear-Floor aus.
10. **F15-G10** Live-Reroute mit Footprint um Teilbarriere → Ankunft, `reroute_count≥1`.

### Schlecht-Fälle (25)

1. **F15-S01** Negativer Radius → `ValueError`.
2. **F15-S02** Korridor schmaler als Roboter → `NoPathError` (footprint/narrower).
3. **F15-S03** Start auf winziger Insel ohne Clearance, Zielraum außer Snap-Reichweite → Planung scheitert.
4. **F15-S04** Radius größer als Raum → leerer Clear-Floor.
5. **F15-S05** 1-Zellen-Korridor gilt mit Footprint als blockierte Restroute.
6. **F15-S06** `pixel_size≤0` → `ValueError`.
7. **F15-S07** Zelle mit Wall im Disk hat keine Clearance.
8. **F15-S08** 1-Zellen-Lücke in einer Wand: Footprint verweigert Durchfahrt.
9. **F15-S09** Kein Floor → Planung scheitert (kein Fake-Pfad).
10. **F15-S10** `NavigationController` mit negativem Radius → `ValueError`.
11. **F15-S11** Extrem großer Radius → kein freigeräumter Floor.
12. **F15-S12** Chord am Kartenrand: auf Roh-Floor ok, auf erodiertem Floor blockiert.
13. **F15-S13** `plan_point_goto_sections` auf schmaler Live-Karte → `NoPathError`.
14. **F15-S14** Bruchteil-cm werden nach oben gerundet (Ceil), nicht abgeschnitten.
15. **F15-S15** Durchgehende Wall-Schicht blockiert Footprint-Pfad.
16. **F15-S16** Erosion+Plan auf großer Karte bleibt unter wenigen Sekunden.
17. **F15-S17** Radius 0 → `robot_radius_px` liefert 0.
18. **F15-S18** Clearance bei `radius_px=0` = reine Floor-Mitgliedschaft.
19. **F15-S19** Reroute scheitert, wenn nur Nullbreiten-Pfad existiert → `failed`.
20. **F15-S20** Alle geplanten Waypoints liegen auf Clear-Floor.
21. **F15-S21** `DEFAULT_ROBOT_RADIUS_CM` ist 15.0 und zentral exportiert.
22. **F15-S22** `erode_freespace` verändert die Eingabe-Menge nicht.
23. **F15-S23** Nur diagonale Trittsteine → Footprint-Planung scheitert.
24. **F15-S24** Ziel weit außerhalb der Karte ohne Clearance-Snap → Fehler.
25. **F15-S25** Deduplizierung nach Footprint-Plan behält finales Ziel.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F15-G01…G10 / S01…S25 | `tests/katalog/f15_robot_footprint.py` |
| Zusatz | `tests/test_pathfinding.py::test_f15_footprint_*` |

---

## F16 — Waypoint-Spacing und Geraden-Vereinfachung

GoTo-Ketten sollen nicht aus vielen Minisegmenten bestehen. Die Pixel-Route wird vereinfacht (nahezu kollineare A*-Treppen weg), per String-Pull auf echte Knickpunkte reduziert und danach auf etwa `DEFAULT_GOTO_SPACING_CM` (120 cm) verdichtet — aber nie dichter als `DEFAULT_GOTO_MIN_SPACING_CM` (70 cm), sofern der Floor das hergibt. Zusätzlich trimmt die Navigation bereits erreichte Kopf-Waypoints, damit nach „reached target“ das nächste sinnvolle Ziel folgt.

### Gut-Fälle (10)

1. **F16-G01** Default-Min-Spacing ≥70 cm; Ziel-Spacing ≥ Min-Spacing.
2. **F16-G02** Douglas-Peucker verkürzt A*-Treppen auf freiem Floor.
3. **F16-G03** String-Pull behält Start/Ziel und entfernt Zwischenpunkte auf klarer Sehne.
4. **F16-G04** Geplante Route: aufeinanderfolgende Waypoints ≥70 cm (wenn Strecke lang genug).
5. **F16-G05** Lange klare Beine werden um Spacing verdichtet, ohne unter Min-Spacing zu gehen.
6. **F16-G06** `path_to_waypoints_cm` liefert deutlich weniger Punkte als Roh-A*-Zellen.
7. **F16-G07** Simplify-Epsilon-Default ist positiv.
8. **F16-G08** Echte Kurve um Barriere behält Knick-Waypoint.
9. **F16-G09** `enforce_min_spacing_cm` entfernt zu nahe Intermediate-Punkte.
10. **F16-G10** Nach Ankunft trimmt Navigation nahe Folgewegpunkte weg → nächstes GoTo ist weiter weg.

### Schlecht-Fälle (25)

1. **F16-S01** Negatives Simplify-Epsilon → `ValueError`.
2. **F16-S02** Spacing ≤0 → `ValueError`.
3. **F16-S03** Negatives Min-Spacing → `ValueError`.
4. **F16-S04** Loch im Floor: Simplify darf die Sehne nicht darüber legen.
5. **F16-S05** Leerer Pixelpfad → leere Waypoint-Liste.
6. **F16-S06** Ein-Zellen-Pfad → ein Waypoint.
7. **F16-S07** `pixel_size≤0` → `ValueError`.
8. **F16-S08** Sehr kurze Gesamtstrecke unter Min-Spacing → trotzdem Start/Ziel.
9. **F16-S09** Enge Intermediate-Punkte werden verworfen; Ziel bleibt.
10. **F16-S10** Einziger Punkt bleibt unverändert.
11. **F16-S11** Densify bleibt auf der Sehne (keine seitliche Drift).
12. **F16-S12** Unerreichbares Ziel → Planungsfehler.
13. **F16-S13** String-Pull auf Einzelliste ist No-Op.
14. **F16-S14** Dedupe hält fernes Ziel.
15. **F16-S15** NavigationController Default-Spacing ≥70 cm.
16. **F16-S16** Densify-Abstände ≥ Min-Spacing.
17. **F16-S17** Zwei-Punkt-Pfad bleibt zwei Punkte.
18. **F16-S18** Epsilon 0 kollabiert exakt kollineare klare Sehne.
19. **F16-S19** String-Pull springt nicht über fehlende Floor-Spalte.
20. **F16-S20** Fast-Duplikat vor Ziel wird zusammengeführt.
21. **F16-S21** Konstante `DEFAULT_GOTO_MIN_SPACING_CM == 70`.
22. **F16-S22** Start≈Ziel → ein Waypoint, keine Schein-Kette.
23. **F16-S23** Trim entfernt nicht den letzten verbleibenden Target.
24. **F16-S24** Densify auf einem Punkt bleibt ein Punkt.
25. **F16-S25** Wall-Cut nach Simplify/Pull weiterhin `NoPathError`.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F16-G01…G10 / S01…S25 | `tests/katalog/f16_waypoint_spacing.py` |

---

## F17 — Rolling-Carrot / pausenloses Route-Following

Die Integration plant den Wunschpfad weiter selbst, steuert den Roboter aber mit **einem** weit vorausliegenden GoTo auf der **aktuellen Live-Karte**. Zwischen-GoTos müssen **hart** mindestens `DEFAULT_ROLLING_MIN_LEAD_CM` (2 m) vom Roboter entfernt sein — kürzere Live-Frontier-Punkte werden **nicht** an Valetudo geschickt; die Navigation wartet, bis die Karte genug gewachsen ist, oder behält das aktuelle Fernziel. Ausnahme: das **echte Endziel** darf näher liegen (letzte Anfahrt). Nähert sich der Roboter dem Carrot (Advance-Fenster), wird das nächste Ziel per Lookahead gewählt und ohne Settle-Pause nachgeschoben — aber ebenfalls nur, wenn der Lead ≥ Min-Lead ist. Retarget braucht mindestens `rolling_retarget_min_cm` Verschiebung (kein 1‑cm-Spam).

### Gut-Fälle (10)

1. **F17-G01** Default-Min-Lead ≥200 cm.
2. **F17-G02** `furthest_path_point_on_live` liefert den weitesten Punkt auf dem Pfad in der Live-Karte.
3. **F17-G03** Live-Frontier-Messung stoppt am kartierten Prefix (`furthest_path_point_on_live`); `select_rolling_carrot` liefert daraus nur dann ein GoTo, wenn Lead ≥ Min-Lead oder Endziel.
4. **F17-G04** `select_rolling_carrot` hält ≥2 m Abstand, wenn Live-Pfad das hergibt.
5. **F17-G05** Advance-/Retarget-/Settle-/Poll-Defaults: Advance ≥200 cm, Settle 0 s, Poll >0.
6. **F17-G06** Volle Live-Abdeckung → erster GoTo zielt weit nach vorne / zum Ziel; Ankunft am Goal.
7. **F17-G07** Karte wächst während der Fahrt → Retarget weiter nach vorne, mehrere GoTos, Ankunft. Auch unter Min-Lead: wächst die Live-Abdeckung entlang der Route, wird der gehaltene Frontier-GoTo nach vorne geschoben. Fahrroute kommt aus `NavigationController.plan_route` (volle Fusions-Polyline in Live).
8. **F17-G08** `NavigationController` speichert `rolling_min_lead_cm`.
9. **F17-G09** Arc-Length-Hilfen (`path_arc_length_cm` / `point_at_arc_length`) stimmen.
10. **F17-G10** Idle auf Zwischen-Carrot markiert nicht arrived, sondern schiebt weiter.

### Schlecht-Fälle (25)

1. **F17-S01** Negatives `min_lead_cm` → `ValueError`.
2. **F17-S02** Leerer Pfad → kein Frontier-Punkt.
3. **F17-S03** Live ohne Floor → kein Frontier-Punkt.
4. **F17-S04** Negatives `rolling_min_lead_cm` am Controller → `ValueError`.
5. **F17-S05** Negatives `rolling_advance_within_cm` → `ValueError`.
6. **F17-S06** Negatives `rolling_retarget_min_cm` → `ValueError`.
7. **F17-S07** Arc-Length auf leerem/einpunktigem Pfad ist definiert.
8. **F17-S08** `path_progress_cm` für Punkt auf der Strecke ≈ erwartete Bogenlänge.
9. **F17-S09** Winzige Live-Insel + fernes Goal → `select_rolling_carrot` liefert `None` (kein Kurz-Zwischen-GoTo unter Min-Lead). Steht Valetudo dabei **idle**, darf die Navigation nicht warten bis Timeout: sie sendet direkt einen GoTo auf das **finale Ziel**.
10. **F17-S10** Leere Waypoint-Liste → Fehler, kein arrived.
11. **F17-S11** Ankunft nur am echten Goal; Zwischen-Idle setzt Fahrt fort.
12. **F17-S12** Konstante `DEFAULT_ROLLING_MIN_LEAD_CM == 200`.
13. **F17-S13** Einpunkt-Pfad hat Arc-Length 0.
14. **F17-S14** Zweites `run_waypoints` parallel → already running.
15. **F17-S15** Cancel während Rolling → cancelled + Stop. Wird der wartende Auftrag abgebrochen, stirbt auch die Carrot-Schleife und schickt danach kein weiteres GoTo.
16. **F17-S16** Footprint kann Frontier früher beenden als Radius 0.
17. **F17-S17** Negative Distanz bei `point_at_arc_length` → Startpunkt.
18. **F17-S18** Robot-Status `stuck` → failed.
19. **F17-S19** Retarget-Min verhindert Spam bei winzigem Carrot-Jitter.
20. **F17-S20** `select_rolling_carrot` auf leerem Pfad → None.
21. **F17-S21** Robot schon am Goal → sofort arrived.
22. **F17-S22** Blockierte Restroute → Reroute unter Rolling, dann arrived.
23. **F17-S23** Einpunkt auf Live → Frontier = dieser Punkt.
24. **F17-S24** Timeout wenn Robot sich nicht zum Goal bewegt.
25. **F17-S25** `path_progress_cm` für weit entfernten Punkt bleibt im Pfad-Längenbereich.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F17-G01…G10 / S01…S25 | `tests/katalog/f17_rolling_carrot.py` |

---

## F18 — Previous Golden vorhalten und zurücksetzen

Nach einem erfolgreichen Golden-Update bleibt genau **eine** ältere Generation (Karte + Räume + Nav-Pfad) gespeichert. Der Nutzer kann darauf zurücksetzen. Revert ist ein **Swap**: die aktuelle Golden wird zur neuen Previous, damit der Revert selbst wieder rückgängig gemacht werden kann. Nach Revert ist die Live-Transform geleert, bis neu gematcht wird.

### Gut-Fälle (10)

1. **F18-G01** Snapshot packt Golden-Map als Deep-Copy (Original unverändert).
2. **F18-G02** Snapshot ist validierbar und trägt `stashed_at`.
3. **F18-G03** Update→Revert-Logik stellt alte Räume wieder her; verdrängte Map bleibt als neue Previous.
4. **F18-G04** Nav-Pfad auf Golden wird mitgestasht.
5. **F18-G05** Raum-Polygone überleben Pack/Unpack unverändert.
6. **F18-G06** Zweites Update überschreibt den Previous-Slot (One-Slot-Policy).
7. **F18-G07** Erstspeicherung ohne Räume: leere Raumliste im Snapshot erlaubt.
8. **F18-G08** Legacy-`zones`-Spiegelung im Snapshot.
9. **F18-G09** Gestaschte Transform/Nonce werden nur gespeichert, nach Revert nicht blind als frischer Match übernommen.
10. **F18-G10** Deep-Copy der Raumliste: Mutation am Snapshot ändert den Caller nicht.

### Schlecht-Fälle (25)

1. **F18-S01** `previous_golden is None` → Validate/Revert fehlgeschlagen.
2. **F18-S02** Previous ist kein Dict.
3. **F18-S03** Leeres Dict ohne `golden_map`.
4. **F18-S04** `golden_map` ist null.
5. **F18-S05** `golden_map` ist Liste statt Dict.
6. **F18-S06** Snapshot mit leerer Raumliste (nach `keep_rooms: false`) bleibt gültig.
7. **F18-S07** Legacy nur-`zones`-Snapshot lädt Räume.
8. **F18-S08** Pack mutiert Caller-Räume nicht.
9. **F18-S09** Pack mutiert Caller-Map-Meta nicht.
10. **F18-S10** Fehlende Transform/Nonce → `null` im Snapshot.
11. **F18-S11** Service/WS Revert ohne Previous → Fehler.
12. **F18-S12** Card-Button „Golden zurücksetzen“ ohne Previous disabled.
13. **F18-S13** `golden_map` Zahl → Validate-Fehler.
14. **F18-S14** Explizit leere `rooms` gewinnt gegen `zones`.
15. **F18-S15** Mehrere Räume im Snapshot bleiben in Reihenfolge.
16. **F18-S16** `stashed_at` fehlt nicht nach Pack.
17. **F18-S17** Nav-Pfad Deep-Copy (Mutation am Snapshot ändert Caller nicht).
18. **F18-S18** HA-Service Revert ohne Previous.
19. **F18-S19** Storage-Schreibfehler beim Revert → Memory unverändert.
20. **F18-S20** Unbekannte `entry_id` beim Revert-Service.
21. **F18-S21** Doppelter Swap stellt die Ausgangs-Golden wieder her.
22. **F18-S22** `golden_map` als String → Validate-Fehler.
23. **F18-S23** Extra-Keys in gestaschter Transform stoßen nicht.
24. **F18-S24** Snapshot enthält keine Passwort-/Secret-Felder.
25. **F18-S25** Korruptes `golden_map: false` wird beim Laden verworfen/abgelehnt.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F18-G01…G10 / S01…S10 / S13…S17 / S21…S25 | `tests/katalog/f18_previous_golden.py` |
| F18-G03 / G06 / S19 (Anteil) | `tests/test_previous_golden.py` |
| F18-S12 | Card: Button disabled ohne `has_previous_golden` |
| F18-S11 / S18 / S20 | HA-Harness (Stub) |

---

## F19 — Verschiebung pro Roboter und Putzpläne in der Karte

Jeder Roboter (Asset) zeigt seine eigene Kartenverschiebung: dx, dy und die Drehung dφ, plus den Match. Die Karte hat einen Reiter „Missionen“: Räume wählen, Saugstufe, Wochentage und Uhrzeit, sofort einmal starten oder nur speichern. Einmal-Pläne verschwinden nach dem Lauf, die Historie bleibt. Unter jedem Raum hält die Mission intern die 50-cm-Zonen. Die Karte und die öffentliche Missionsliste zeigen nur die Räume.

### Gut-Fälle (10)

1. **F19-G01** Ein Asset mit Transform zeigt dx, dy, dφ und Match-Prozent.
2. **F19-G02** Zwei Assets ergeben zwei getrennte Karten, nicht eine gemeinsame Verschiebung.
3. **F19-G03** Fehlende Transform zeigt Striche, keinen erfundenen Null-Match.
4. **F19-G04** Plan mit Namen, Räumen und Mo–Fr 13:15 wird gespeichert und in der Liste angezeigt.
5. **F19-G05** „Sofort einmal starten“ ohne Wochentage schickt `start_now: true`.
6. **F19-G06** Gespeicherter Plan mit Wochentagen schickt `start_now: false` und die Uhrzeit nur an den gewählten Tagen.
7. **F19-G07** Start-Button ruft `start_mission` mit der Plan-ID.
8. **F19-G08** Laufender Plan bietet Abbrechen statt Löschen.
9. **F19-G09** Historie zeigt Name, Status und geplante Räume; bei Teil-/Fehlschlägen zusätzlich OK-/Fehl-/Block-Räume und Fehlertext.
10. **F19-G10** Saugstufe wird nur mitgeschickt, wenn der Nutzer eine gewählt hat.

### Schlecht-Fälle (25)

1. **F19-S01** Plan ohne Namen wird nicht geschickt, Fehlertext bleibt sichtbar.
2. **F19-S02** Plan ohne Raum wird nicht geschickt.
3. **F19-S03** Leere Flotte und keine Transform: Hinweis statt leerer Tabelle mit Nullen.
4. **F19-S04** `confidence: null` wird nicht als 0 % gemalt.
5. **F19-S05** Unbekannte Raum-ID in der Liste fällt auf die ID zurück, kein Absturz.
6. **F19-S06** `schedule: null` wird als „einmalig“ beschrieben.
7. **F19-S07** Laufender Plan: Start-Button ist deaktiviert.
8. **F19-S08** Löschen eines laufenden Plans geht über Abbrechen, nicht über delete.
9. **F19-S09** WebSocket-Fehler beim Speichern landet im Fehlertext, die Liste wird nicht als Erfolg geleert.
10. **F19-S10** Saugstufe leer geht nicht als `""` an die API.
11. **F19-S11** Nur Samstag angehakt: die anderen Tage sind `null`, nicht die Uhrzeit.
12. **F19-S12** Ohne Wochentag und ohne Sofort-Start: `start_now: false`, Plan bleibt liegen.
13. **F19-S13** Historie leer: kein Absturz, Abschnitt fehlt.
14. **F19-S14** `missions` fehlt im Payload: leere Liste, Formular trotzdem da.
15. **F19-S15** Positive dx bekommt ein Plus, negative keines extra.
16. **F19-S16** dφ nutzt `theta_deg`, nicht Bogenmaß.
17. **F19-S17** Asset ohne Titel fällt auf die Vacuum-Entity zurück.
18. **F19-S18** Zweites Speichern leert den Formularnamen, nicht die schon gespeicherte Liste.
19. **F19-S19** Abbrechen aktualisiert die Übersicht aus der Antwort, nicht aus einem alten Cache.
20. **F19-S20** Raum-Checkbox abwählen entfernt die ID aus dem Entwurf.
21. **F19-S21** Entwurf überlebt einen Chrome-Neuaufbau (Name und Räume kommen aus `_missionDraft`).
22. **F19-S22** Unbekannter Mission-Status wird als Text gezeigt, nicht verschluckt.
23. **F19-S23** Mehr als acht Historien-Einträge: die Karte zeigt nur die ersten acht.
24. **F19-S24** Fleet-Liste gewinnt vor dem einzelnen Legacy-`transform`.
25. **F19-S25** Reiter „Missionen“ bleibt im DOM, auch wenn ein anderer Reiter sichtbar ist.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F19-G01 / G03 / S03 / S04 / S15 / S16 / S24 | Karte `_renderAssets` aus `fleet` / `asset` / `transform` |
| F19-G04…G10 / S01 / S02 / S06…S14 / S17…S23 / S25 | Karte `_renderMissions` |

---

## F20 — Polygonpunkte wählen, einfügen, löschen; Bearbeitung überlebt den Refresh

Im Bearbeiten-Modus wählt ein Klick nahe einem Punkt diesen Punkt. Ein Klick nahe einer Kante fügt dort einen Punkt ein. „Punkt entfernen“ löscht den gewählten Punkt, solange mindestens drei bleiben. Ungespeicherte Punkte setzt der 5-Sekunden-Abruf nicht zurück.

### Gut-Fälle (10)

1. **F20-G01** Klick innerhalb der Greifweite wählt den nächsten Eckpunkt.
2. **F20-G02** Klick auf eine Kante liefert `kind: edge` und den Einfüge-Index dahinter.
3. **F20-G03** Einfügen setzt `_unsavedRoomEdit` und den neuen Index als Auswahl.
4. **F20-G04** Ziehen eines Punkts markiert die Form als ungespeichert.
5. **F20-G05** Löschen bei vier Punkten lässt drei übrig und ändert das Original nicht.
6. **F20-G06** Stiller Refresh mit `_unsavedRoomEdit` behält die lokalen `rooms`.
7. **F20-G07** „Raum speichern“ schickt das lokale Polygon und setzt das Dirty-Flag zurück.
8. **F20-G08** „Änderungen verwerfen“ holt die Server-Räume neu.
9. **F20-G09** Gewählter Punkt wird größer und in der Golden-Farbe gezeichnet.
10. **F20-G10** Raumauswahl außerhalb des Bearbeitens springt auf den Reiter „Raum“.

### Schlecht-Fälle (25)

1. **F20-S01** Klick in der Raummitte, weit von jeder Kante: kein Treffer.
2. **F20-S02** `maxDist <= 0` oder leeres Polygon: kein Treffer.
3. **F20-S03** Löschen bei genau drei Punkten liefert `null`.
4. **F20-S04** Löschen mit Index `-1` oder hinter dem Ende liefert `null`.
5. **F20-S05** Löschen ohne Auswahl ist im Button deaktiviert.
6. **F20-S06** Bearbeiten-Klick außerhalb von Punkt und Kante wechselt den Raum nicht.
7. **F20-S07** Stiller Refresh im Zeichen-Modus baut die Leiste nicht neu (Entwurf bleibt).
8. **F20-S08** Stiller Refresh während Tastatureingabe baut die Leiste nicht neu.
9. **F20-S09** Refresh ohne Dirty-Flag übernimmt die Server-Räume.
10. **F20-S10** GoTo-Klick fügt keine Polygonpunkte ein.
11. **F20-S11** Live-Ansicht startet keine Punktbearbeitung.
12. **F20-S12** Punkt-Entwurf im Zeichenmodus und Raum-Polygon sind getrennte Listen.
13. **F20-S13** Einfügepunkt liegt auf der Strecke, nicht auf der Klickposition neben der Kante.
14. **F20-S14** Eckpunkt gewinnt gegen die Kante, wenn beides in Reichweite ist.
15. **F20-S15** Nach dem Löschen bleibt der Auswahlindex innerhalb der neuen Länge.
16. **F20-S16** „Raum löschen“ setzt Dirty-Flag und Auswahl zurück.
17. **F20-S17** Speichern liest `this._payload.rooms`, nicht eine alte Kopie aus dem Knopf.
18. **F20-S18** Verschobene Koordinaten werden auf ganze Zentimeter gerundet.
19. **F20-S19** `removePolygonVertex` gibt ein neues Array zurück.
20. **F20-S20** Polygon mit zwei Punkten hat keinen sinnvollen Einfüge-Treffer unter normaler Distanz nur wenn `length < 2` — Länge 2 darf eine Kante treffen.
21. **F20-S21** Kein Golden: Bearbeiten-Klicks werden vorher abgebrochen.
22. **F20-S22** Doppelklick im Bearbeiten schließt kein neues Polygon.
23. **F20-S23** Wechsel auf Live beendet Zeichen/Bearbeiten nur über die Ansichtslogik, nicht mitten im Ziehen ohne Ansichtswechsel.
24. **F20-S24** Fehler „mindestens 3 Punkte“ erscheint, der Punkt bleibt.
25. **F20-S25** Verwerfen bei fehlgeschlagenem Refresh lässt den Fehlertext stehen und löscht die lokalen Punkte nicht stillschweigend als Erfolg.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F20-G01 / G02 / G05 / S01…S04 / S13 / S14 / S19 | `frontend/tests/unit/polygon-edit.test.js` |
| F20-G03 / G04 / G06…G10 / S05…S12 / S15…S18 / S20…S25 | Karte: Bearbeiten-Handler, `_refresh`, Zeichenlogik |

---

## F24 — Raum-Zonen-Heuristik (Live-Frame, großzügiger Überstand, Verbote)

Ein Raum wird im Koordinatensystem des zugewiesenen Roboters in möglichst wenige achsenparallele Rechtecke zerlegt. Kante ≥ 80 cm. Überstand darf bis **5 m** wachsen, solange fremde Räume (unausgewählt oder anderem Roboter zugewiesen) höchstens **50 cm** und Verbotszonen höchstens **10 cm** geschnitten werden. Weiche Überlappung zwischen eigenen Zonen höchstens ~50 cm (harte Kappe auf die kleinere Schnittachse). Kein Exact-Solver. Mission speichert Live-Rechtecke; `to_public()` zeigt sie nicht. Debug-Overlay auf der Karte.

### Gut-Fälle (10)

1. **F24-G01** Rechteck 200×160 cm, Identität: genau ein Live-Rechteck, Kanten ≥ 80 cm.
2. **F24-G02** L-Form mit Schenkeln ≥ 80 cm: zwei Rechtecke (oder weniger, wenn 5-m-Expand hilft), Kanten ≥ 80; Innenfläche weitgehend gedeckt (`uncovered_cells` klein / 0 wenn navigierbar).
3. **F24-G03** Schmaler Streifen 40 cm: ein Rechteck mit Kante ≥ 80 cm dank Expand in freien Raum (≤ 5 m).
4. **F24-G04** Gleiche Eingabe zweimal liefert dieselbe Rechteckliste (deterministisch).
5. **F24-G05** Transform mit Verschiebung und 90°-Drehung: Rechtecke sind achsenparallel im Live-System.
6. **F24-G06** Mission `to_public()` enthält kein `rect_cm` / kein `room_details`.
7. **F24-G07** Mission-Lauf speichert `frame: "live"` und schickt Live-Rechtecke ohne zweite `rect_golden_to_live`-Umwandlung.
8. **F24-G08** Preview-WS liefert Live-Rechtecke und Golden-Overlay-Hüllen für einen Raum.
9. **F24-G09** Dashboard-Schalter `input_boolean.robotssecondbrain_zonen_debug` aus: keine Zonen-Overlay-Zeichnung.
10. **F24-G10** Dashboard-Schalter an + Raum gewählt: Overlay-Rechtecke mit Nummern auf Golden/Overlay.

### Schlecht-Fälle (25)

1. **F24-S01** Kein Rechteck hat eine Kante unter 80 cm.
2. **F24-S02** Keine Expand-Zelle liegt weiter als 5 m von der Zielform entfernt.
3. **F24-S03** Expand in einen fremden Raum tiefer als 50 cm ist nicht erlaubt.
4. **F24-S04** Leeres / ungültiges Polygon (< 3 Punkte): Fehler oder leere Liste, kein Absturz.
5. **F24-S05** Ohne Transform: Mission sampelt erst nach Match; Preview meldet fehlende Transform klar.
6. **F24-S06** Alte Golden-Zonen (`frame` fehlt/`golden`) werden weiterhin einmal umgerechnet; Live-Zonen nicht noch einmal.
7. **F24-S07** `build_room_details` erzeugt keine 50-cm-Golden-Rasterkästchen mehr.
8. **F24-S08** Überlappung eigener Zonen mit Soft-Extent > ~50 cm (kleinere Achse der Schnitt-AABB, gemessen in der Raum-AABB ± Soft-Rand) wird beim Greedy verworfen — nicht nur bestraft; Freiraum-Flügel außerhalb des Raums blähen die Kappe nicht auf. Nach dem Maximal-Expand füllt ein Soft-begrenztes Nachwachsen aus ungedeckten Innenzellen Reststreifen im Raum nach.
9. **F24-S09** Wirklich unbedeckbare Innenzellen (Kern < 80 cm / Soft-Kappe / Verbot) erhöhen `uncovered_cells`, brechen die Mission nicht — Greedy-Hunger nur durch Maximal-Expand zählt nicht als „unbedeckbar“.
10. **F24-S10** `cell_cm <= 0` oder `min_edge_cm <= 0`: ValueError.
11. **F24-S11** `max_expand_cm` größer als 500 wird auf 500 gekappt.
12. **F24-S12** Preview ohne Raumname / unbekannter Raum: Fehler, keine erfundenen Zonen.
13. **F24-S13** Debug-Overlay erscheint nicht im Reiter Missionen und nicht in der Historie.
14. **F24-S14** Live-Ansicht der Karte zeichnet kein Golden-Zonen-Overlay (nur Golden/Overlay-Frame).
15. **F24-S15** Stiller Refresh löscht aktivierte Debug-Zonen nicht stillschweigend ohne erneutes Laden.
16. **F24-S16** Zusammenlegen erzeugt kein Rechteck mit Kante < 80 cm.
17. **F24-S17** Zusammenlegen erzeugt keinen Expand > 5 m und keinen Fremdraum-Schnitt > 50 cm.
18. **F24-S18** Identity-Transform ändert Koordinaten nicht durch doppelte Rotation.
19. **F24-S19** Polygon weit außerhalb des Rasters: endliche Kandidatenmenge, kein Hang.
20. **F24-S20** Mission-Raum ohne Polygon auf dem Asset: Zone bleibt leer / Raum blockiert nicht die anderen.
21. **F24-S21** `optimize_room_zones` hängt keine Golden-Koordinaten an Live-Rechtecke.
22. **F24-S22** Weiche Überlappung ~50 cm darf eine Zone einsparen (kleinere Anzahl gewinnt).
23. **F24-S23** Öffentliche Missionsliste zeigt weiterhin nur Raumnamen, keine Zonennummern.
24. **F24-S24** Debug-Schalter Standard aus nach Card-Config.
25. **F24-S25** Preview-Antwort enthält keine Missions-IDs und startet keine Reinigung.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F24-G01…G05 / G08 / S01…S04 / S08…S11 / S16…S19 / S21 / S22 | `tests/test_zone_optimizer.py` |
| F24-S08 (Soft-Overlap-Hartkappe + Restfüllen) | `tests/test_zone_optimizer.py::test_f24_s08_own_zone_soft_overlap_hard_cap` |
| F24-G02 / S08 (Reststreifen im Raum) | `tests/test_zone_optimizer.py::test_f24_g02_waist_gap_gets_extra_zone` |
| F24 synthetische Nasszelle | `tests/fixtures/zone_optimizer/wet_room_synthetic.json` ← `tests/test_zone_optimizer.py::test_f24_synthetic_wet_room_fixture` |
| F24-G06 / G07 / S05…S07 / S20 / S23 | `tests/test_zone_sampling.py` / Mission-Wiring |
| F24-G09 / G10 / S12…S15 / S24 / S25 | Karte + `preview_room_zones` WS |

---

## F25 — Verbotszonen (Räume, die nicht geputzt werden)

Räume können als Verbotszone markiert werden (z. B. Dusche, Treppe). Sie erscheinen auf der Karte, werden nicht als Putz-Ziel gewählt, begrenzen den Zonen-Optimierer auf höchstens **10 cm** Schnitt und werden aus der **GoTo-Pfadplanung** herausgeschnitten (kein Waypoint auf der Treppe).

### Gut-Fälle (10)

1. **F25-G01** Raum mit `forbidden: true` wird gespeichert und im Editor-Payload zurückgegeben.
2. **F25-G02** Verbotszone wird auf der Karte mit rot-weiß diagonal gestreifter Schattierung (Hatch-Pattern) gezeichnet, nicht mit der normalen Raumfarbe.
3. **F25-G03** Schalter „Verbotszone“ im Bearbeiten-Modus setzt das Flag und speichert es **sofort** per `upsert_room` (nicht erst über „Raum speichern“); nach Reload bleibt `forbidden: true`.
4. **F25-G04** Optimierer schneidet eine Verbotszone höchstens 10 cm (Zellen tiefer als 10 cm sind nicht `allowed`).
5. **F25-G05** Freier Expand bis 5 m bleibt möglich, solange keine Verbots-/Fremdraum-Grenze verletzt wird.
6. **F25-G06** Mission-Raumliste / Checkboxen listen keine Verbotszonen als Putzziele.
7. **F25-G07** `build_room_details` überspringt Verbotszonen in `room_ids`.
8. **F25-G08** Preview nutzt alle Verbotszonen der Karte als `forbidden_polygons`; GoTo-Planung punch’t dieselben Polygone aus dem Floor.
9. **F25-G09** Umbenennen einer Verbotszone behält `forbidden: true`.
10. **F25-G10** Debug-Overlay zeigt weiterhin nur Putz-Zonen, nicht die Verbotsfläche als Zone-Nummer.

### Schlecht-Fälle (25)

1. **F25-S01** Expand-Zelle mit Verbots-Eindringtiefe > 10 cm wird verworfen.
2. **F25-S02** Fremdraum-Eindringtiefe > 50 cm wird verworfen.
3. **F25-S03** Verbotszone ohne Flag (`forbidden` fehlt) gilt als normaler Raum.
4. **F25-S04** `forbidden: false` speichert und lädt als nicht verboten.
5. **F25-S05** Navigieren/Putzen startet keine Mission nur aus Verbotszonen; GoTo-/Fusion-Pfad legt keine Waypoints in Verbotszonen und zeichnet keine Sehne durch Verbotsflächen (voller fused Golden-Pfad in Live-Koordinaten).
6. **F25-S06** Verbotszone in `room_ids` einer Mission wird beim Detail-Bau übersprungen.
7. **F25-S07** Peer-Räume desselben Roboters in derselben Mission zählen nicht als Fremdraum-50-cm-Grenze.
8. **F25-S08** Anderer Roboter-Slice: dessen Räume zählen als Fremdraum.
9. **F25-S09** Leere Verbots-Polygone werden ignoriert, kein Absturz.
10. **F25-S10** `forbidden_overlap_cm` > 10 wird auf 10 gekappt.
11. **F25-S11** `foreign_overlap_cm` > 50 wird auf 50 gekappt.
12. **F25-S12** Karten-Missionen-Tab bietet keine Verbotszone als Raum-Checkbox.
13. **F25-S13** Speichern / Checkbox-Toggle sendet `forbidden` explizit mit; Häkchen darf nicht auf eine veraltete Room-Referenz nach Silent-Refresh schreiben (Lookup per Name); „Umbenennen“ darf ein lokal gesetztes Verbots-Flag nicht still verwerfen; Legacy ohne Feld lädt als false.
14. **F25-S14** Verbotszone erscheint nicht in `cleaned_room_ids` eines Laufs.
15. **F25-S15** Doppelte Verbotszone-Namen werden wie normale Räume behandelt (Upsert).
16. **F25-S16** Transform dreht Verbots-Polygone mit ins Live-System für den Optimierer.
17. **F25-S17** Ohne Verbotszonen verhält sich der Optimierer nur mit Expand/Fremdraum-Regeln.
18. **F25-S18** Debug-Schalter zeichnet Verbotsräume nicht als gelbe Zonen-Rechtecke.
19. **F25-S19** `max_expand_cm <= 0`: ValueError.
20. **F25-S20** Sehr große Verbotszone blockiert Expand vollständig in ihrem Inneren (>10 cm).
21. **F25-S21** Public Mission enthält kein Zonen-Detail der Verbote.
22. **F25-S22** Room-Fill für Verbote nutzt nicht dieselbe Farbe wie normale Räume; ohne Hatch-Fallback bleibt mindestens die rote Verbotsfarbe, nie ein Mid-Tone aus `rooms[]`.
23. **F25-S23** Preview unbekannter Raum: Fehler wie bisher.
24. **F25-S24** Legacy-Storage ohne `forbidden` lädt als `false`.
25. **F25-S25** Zusammenlegen respektiert Verbots- und Fremdraum-Maske.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F25-G01 / G04 / G05 / G07 / G08 (punch) / G09 / S01…S05 (nav) / S07 / S09…S11 / S16 / S17 / S19 / S20 / S24 / S25 | `tests/test_zone_optimizer.py` / `tests/test_rooms_forbidden.py` |
| F25-G02 / G03 / G06 / G08 (preview) / G10 / S05 (mission) / S06 / S12…S15 / S18 / S21…S23 | Karte + Mission + Preview-WS |
| F25-G02 / S22 (Hatch) | `frontend/tests/unit/card-helpers.test.js` |

---

## F26 — GPU-Scan-Match (Match-HTTP-Dienst, bevorzugter Pfad)

Live↔Golden-Matching läuft über den Match-HTTP-Dienst (`gpu_match_service/`) bzw. CUDA am Hirn. GPU ist der Normalfall; CPU-Fallback ist bewusst langsam. Ein ausdrücklicher Match geht von Home Assistant per HTTP **non-blocking** an die GPU (Job anlegen, pollen, Event-Loop nicht blockieren). Fällt der GPU-Dienst aus, übernimmt das Addon (`POST /v1/compute/match`, ohne CUDA der langsame CPU-Pfad). In der Integration gibt es keinen Matcher. Schwere Fälle brauchen `RSB_MATCH_URL` (sonst Skip).

### Gut-Fälle (10)

1. **F26-G01** `POST /v1/match` mit Golden=Live → dx/dy≈0, Confidence hoch, `backend=cuda`.
2. **F26-G02** Reine Translation der Live-Wände wird als dx/dy erkannt.
3. **F26-G03** Wand-Ausrichtung (±90°) und kleine Abweichung um den Kardinal werden gefunden (nicht nur ±10° um 0).
4. **F26-G04** Response enthält Metadaten: `candidates_evaluated`, `elapsed_ms`, `device`, `forward_overlap`, `backward_overlap`.
5. **F26-G05** Async-Job: `POST /v1/jobs` → `job_id`; `GET /v1/jobs/{id}` wird `done` mit Transform.
6. **F26-G06** HA `async_match` nutzt GPU-URL und aktualisiert Transform/Confidence ohne Event-Loop-Blockade.
7. **F26-G07** Suchfahrt (F11) rematcht über denselben GPU-Client (await), nicht synchron im Poll-Thread der Card.
8. **F26-G08** `GET /health` meldet GPU-Name und `cuda_ok=true`.
9. **F26-G09** Mehrere Jobs nacheinander: GPU-Kontext bleibt stabil, Ergebnisse korrekt.
10. **F26-G10** Konfigurierbare Suchfenster/Theta-Schritt werden vom Dienst respektiert.

### Schlecht-Fälle (25)

1. **F26-S01** Leere Wandlisten → klarer 4xx/Fehler, kein Crash.
2. **F26-S02** pixelSize Golden ≠ Live → Validierungsfehler.
3. **F26-S03** GPU-Dienst unreachable → HA loggt Warning und fragt das Addon (`/v1/compute/match`). Kein `match_maps` im HA-Prozess.
4. **F26-S04** Job-Timeout → Job-Status `failed` / HA bricht await mit Fehler ab (kein Hang).
5. **F26-S05** Unbekannte `job_id` → 404.
6. **F26-S06** Kaputter JSON-Body → 400.
7. **F26-S07** CUDA-Init fehlgeschlagen → `backend=cpu` Fallback im Dienst oder 503 mit klarer Meldung.
8. **F26-S08** Extrem große Kandidatenzahl → geklemmt / Timeout, kein OOM-Crash der VM.
9. **F26-S09** Parallel zweiter Match während Job läuft → queue/serialisiert (eine GPU); HA `_match_lock` startet keinen zweiten Match, bevor der erste fertig ist, wartet aber höchstens `MATCH_LOCK_WAIT_S`.
10. **F26-S10** HA ohne konfigurierte GPU-URL → Match nur über das Addon. Ohne Addon startet die Integration nicht.
11. **F26-S11** Match-HTTP unerreichbar → Addon-Match, kein Matcher in HA.
12. **F26-S12** Job cancelled / Server-Stop mitten im Lauf → sauberer Fehlerstatus.
13. **F26-S13** Occupancy-Grid zu groß → bbox-Clamp / Fehler statt Speicher-Exzess.
14. **F26-S14** Negatives Suchfenster / Schritt → Validierung.
15. **F26-S15** Theta-Schritt ≤ 0 → Validierung.
16. **F26-S16** Confidence-Metadaten fehlen nicht im Erfolgspfad.
17. **F26-S17** Winzige Live-Karte → niedrige Confidence (min forward/backward), kein Fake-~50 %.
18. **F26-S18** Match-Dienst-Port kollidiert nicht mit anderen lokalen Diensten des Betreibers.
19. **F26-S19** systemd-Restart des Match-Dienstes lässt `:8080`-Motion unberührt.
20. **F26-S20** Ungültige Anker-Koordinaten → Fallback BBox / Fehler dokumentiert.
21. **F26-S21** HTTP-Methode falsch (GET auf `/v1/match`) → 405.
22. **F26-S22** Response-Schema-Bruch (fehlendes dx) → HA-Client verwirft das GPU-Ergebnis und fragt das Addon oder meldet den Fehler.
23. **F26-S23** Sehr lange Request-Body → Limit / 413.
24. **F26-S24** GPU-VM aus → Addon-Match; die Card bleibt bedienbar, solange das Addon läuft. Ohne Addon lädt die Integration nicht.
25. **F26-S25** Concurrent Card-Poll triggert keinen GPU-Match (Editor-Auto-Rematch bleibt aus).

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F26-G01… / S… (Dienst-Logik, Client-Fallback) | `tests/katalog/f26_gpu_match.py` / `tests/test_gpu_match_client.py` |
| F26-G08 / Smoke | manuell gegen `$RSB_MATCH_URL` |

---

## F27 — GPU-Partikelfilter-Match (Wand-Ausrichtung)

Erweiterter Scan-Match auf dem GPU-Dienst: N≈800 Partikel
(Prod-Default, Likelihood σ=2.0, ~4–5 s) `(dx, dy, φ)` auf der Golden-Karte,
parallel gescort (CUDA). Unveränderte Elite-Posen behalten ihren Score
(Live-/Golden-Daten ändern sich im Lauf nicht) — nur neu geseedete bzw.
überschriebene Anker werden neu bewertet. Elite 25 % behalten, Rest nahe
Winner resampled. Enge Doppel (Δxy < 5 cm und Δφ < 0,3°) → schlechteres
Partikel streichen. Population schrumpft adaptiv Richtung 50, sobald die
Elite räumlich eng und score-stark ist. **Init:** φ massiv um
**0° / 90° / 180° / 270°** gehäuft (Valetudo-Wandausrichtung), nur dünn
uniform. HA serialisiert Matches (`_match_lock`) und bricht Warten/Jobs ab
(`MATCH_LOCK_WAIT_S` / `GPU_PARTICLE_TIMEOUT_S`).

### Gut-Fälle (10)

1. **F27-G01** Identity Golden=Live → bester Partikel nahe 0/0/0°, Confidence hoch, `backend=cpu` im Unit-Lauf.
2. **F27-G02** Reine Translation wird gefunden (dx/dy).
3. **F27-G03** Live um 90° gedreht (L-Form) → φ≈90°, Confidence brauchbar.
4. **F27-G04** Response enthält `rounds`, `n_final`, `history` mit Best-Transform je Runde; `rounds == len(history)`; History-Einträge ab Runde 2 melden `scored_cached` &gt; 0.
5. **F27-G05** Start-N=200, Ende `n_final` ≤ `n_min`=50; History-`n` monoton nicht steigend.
6. **F27-G06** Init-Histogramm ≥70 % nahe Kardinalen; Slots 0..3 = exakte Charger-Anker.
7. **F27-G07** Merge: Δxy < 5 cm und Δφ < 0,3° → nur der bessere bleibt, Entfernter bleibt.
8. **F27-G08** Async-Job `JobStore` mit `mode=particle` liefert `done` + Transform + History.
9. **F27-G09** HA-Client non-blocking: `async_match_via_gpu(..., mode=particle)` → Transform; ohne GPU lokal `match_maps`.
10. **F27-G10** Mit `refine=False`: finale Transform = letzte History-Runde (argmax der Population).

### Schlecht-Fälle (25)

1. **F27-S01** `n_particles` ≤ 0 → Validierung.
2. **F27-S02** `n_min` > `n_particles` oder `n_min` ≤ 0 → Validierung.
3. **F27-S03** `elite_fraction` ≤ 0 oder > 1 → Fehler.
4. **F27-S04** Leere golden- oder live-Wände → Fehler.
5. **F27-S05** pixelSize-Mismatch → Fehler.
6. **F27-S06** `max_rounds` ≤ 0 → Fehler.
7. **F27-S07** Merge-Schwellen negativ (xy oder φ) → Fehler.
8. **F27-S08** `force_cpu=True` → `backend=cpu`, finite Confidence, kein Hang.
9. **F27-S09** Zu großes Occupancy-Grid → Fehler.
10. **F27-S10** Zwei parallele Partikel-Jobs am selben `JobStore` → beide `done` (Worker-Lock).
11. **F27-S11** Job bleibt `running` → Client `TimeoutError`.
12. **F27-S12** Unbekannte job_id → HTTP 404.
13. **F27-S13** Body kein Objekt → ValueError.
14. **F27-S14** `cardinal_bias` außerhalb [0,1] → Fehler.
15. **F27-S15** Winzige Live-Karte → niedrige Confidence; Confidence ≤ min(forward, backward).
16. **F27-S16** History fehlt im Erfolgspfad nicht; Länge = rounds.
17. **F27-S17** `n` in History monoton fallend; `n_final` < `n_initial`.
18. **F27-S18** Resample mit leerer Elite → Re-Init; enges Fenster + Shift → strukturierte Antwort.
19. **F27-S19** Extremes Suchfenster → kein Crash; `n_final` im [n_min, n_particles].
20. **F27-S20** GET `/v1/particle_match` → HTTP 405.
21. **F27-S21** Schema ohne/`dx_cm` kaputt → Client verwirft.
22. **F27-S22** Body > `MAX_BODY_BYTES` → HTTP 400.
23. **F27-S23** GPU-Host weg (`ClientError`) → Fehler am Client. Der CPU-Matcher bleibt im Addon-Paket (`rsb_core.brain.matcher`) nutzbar, nicht im HA-Prozess.
24. **F27-S24** `cardinal_bias=0` → keine Kardinal-Häufung; Bias=1 + noise=0 → exakter Kardinal.
25. **F27-S25** `EDITOR_AUTO_REMATCH` default aus; Default-Mode `particle`; Prod-Defaults N=800 / σ=1.0 / Likelihood; Confidence live→golden (+ Floor), ohne hartes Visibility-Nullsetzen. Live-Matching entscheidet das Addon (`ingest_live`); `_match_lock` + Timeouts; `editor_light` startet bei GPU-Fehler keinen schweren Addon-Match; Multi-Dock-Anker / Translations-Gitter.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F27-G… / S… | `tests/katalog/f27_particle_filter.py` |
| F27-G08 Smoke | manuell gegen `$RSB_MATCH_URL` |
| Extra Unit | `tests/test_particle_filter.py` |

---

## F28 — Partikelfilter-Interna (Shrink, Anker, Multi-φ)

Vertieft F27: Seed-Determinismus, 180°/270°, Translation+Rotation, `_n_target`-
Ratchet, Elite-Resample, Winkel-Wrap-Merge, Dispatch `mode=pf|particles|grid`.

### Gut-Fälle (10)

1. **F28-G01** Gleicher `seed` → identische Transform auf CPU-Pfad.
2. **F28-G02** Live 180° (L-Form) → φ≈180°, Confidence brauchbar.
3. **F28-G03** Live 270°/−90° → Winkel gefunden.
4. **F28-G04** Translation + 90° gemeinsam → φ≈90° und spürbare |dx|+|dy|.
5. **F28-G05** `_n_target` ratcheted ≤ 0,8·N und ≥ `n_min`; enge Elite → `n_min`.
6. **F28-G06** Hoher `elite_mean` schrumpft stärker/gleich als niedriger Score bei gleicher Streuung.
7. **F28-G07** Init-Slots 0..3 = Charger-Anker für alle vier Kardinalwinkel.
8. **F28-G08** `_resample_near` behält Elite-Köpfe (mit gültigem Score-Cache) und re-injiziert Kardinal-Anker am Ende (Score dort ungültig/NaN → muss neu gescort werden).
9. **F28-G09** History-`n` monoton; `init_cardinal_fraction` ≥ 0,7; `n_final` ≤ letzte History-`n`; ab Runde 2 ist `scored_new` &lt; `n` (Elite-Scores wiederverwendet, Karte unverändert).
10. **F28-G10** `refine=True` verschlechtert Confidence nicht wesentlich gegenüber `refine=False`.

### Schlecht-Fälle (25)

1. **F28-S01** Fehlendes/`pixel_size` ≤ 0 → Fehler.
2. **F28-S02** `search_window_cm` < 0 → Fehler.
3. **F28-S03** `elite_fraction` negativ → Fehler.
4. **F28-S04** `_sample_theta_deg` mit Bias > 1 → Fehler.
5. **F28-S05** `run_match` Aliase `pf` / `particles` → particle-Mode.
6. **F28-S06** Merge über Winkel-Wrap (359° vs 1°) → ein Partikel bleibt.
7. **F28-S07** Merge bei Δφ=90° → beide bleiben.
8. **F28-S08** `_elite_stats` auf leerer Elite → Null-Streuung.
9. **F28-S09** `_n_target` am Floor `n_min` bleibt dort.
10. **F28-S10** `n_particles == n_min` → stabil, kein Shrink unter Floor.
11. **F28-S11** `max_rounds=1` → genau eine History-Zeile.
12. **F28-S12** Verschiedene Seeds → endliche Confidences (Anker dürfen dominieren).
13. **F28-S13** Negatives `n_particles` → Fehler.
14. **F28-S14** `elite_fraction=1` → gültig, Population schrumpft trotzdem per Ratchet.
15. **F28-S15** Merge-Schwellen ≈0 → nur exakte Duplikate fallen; 1 cm Offset bleibt.
16. **F28-S16** `candidates_evaluated` = Summe History-`scored_new` (Elite-Cache); ≤ Summe `n`, ≥ `n_initial`.
17. **F28-S17** Body ohne Wand-Keys → empty-Fehler.
18. **F28-S18** N=4 (= vier Anker) → Confidence brauchbar auf Identity.
19. **F28-S19** Einzel-Partikel-Elite → Streuung 0.
20. **F28-S20** `_angle_diff_deg` Wrap 179/−179 und 0/360.
21. **F28-S21** `search_window_cm=0` → Cluster am Anker, Identity noch matchbar.
22. **F28-S22** Ohne Kardinal-Bias + kleines Fenster auf 90°-Live → Confidence in [0,1], kein Crash.
23. **F28-S23** `mode=grid` über `run_match` → keine particle-`history`/`rounds`.
24. **F28-S24** `cardinal_bias=1`, `noise=0` → exakter Kardinalwinkel.
25. **F28-S25** Confidence in [0,1]; `elapsed_ms` ≥ 0.

### Abdeckung

| Katalog-ID | Automatisierter Test |
|------------|----------------------|
| F28-G… / S… | `tests/katalog/f28_particle_filter_deep.py` |
| Extra Unit | `tests/test_particle_filter.py` |

---

## F29 — Ground-Truth-Scorer (reale Golden/Live/Transform)

Fixture `full_map` (synthetic oder private) = Golden-Karte, Live-Karte und die
als **richtig** freigegebene Transform (≈90°). Damit werden harte Trefferquote
und Likelihood-Feld (σ-Sweep auf Test-Dienst `:8091`) verglichen.
Skript: `scripts/benchmark_scorers.py`.

### Gut-Fälle (10)

1. **F29-G01** Fixture lädt; genug Wände; PixelSize 5; θ nahe 90°.
2. **F29-G02** Bekannte Hard-Confidence der GT-Pose (~0,2–0,5); LF-Score endlich.
3. **F29-G03** LF-Score an GT > Score bei +2 m Versatz.
4. **F29-G04** Prod `:8090` hard/particle findet GT (±30 cm / ±2°).
5. **F29-G05** Prod hard/grid findet GT.
6. **F29-G06** Test `:8091` LF particle σ=0,75 findet GT.
7. **F29-G07** Test LF particle σ=0,5 findet GT.
8. **F29-G08** Test LF particle σ=1,5 findet GT.
9. **F29-G09** Benchmark-Skript `--help` ok.
10. **F29-G10** Lokaler LF@GT ≥ Hard-Confidence (Toleranz).

### Schlecht-Fälle (25)

1. **F29-S01** Fehlende Fixture-Datei → Fehler.
2. **F29-S02** Golden pixelSize ungültig wäre abgelehnt (Smoke: >0).
3. **F29-S03** Live ohne Walls wäre Match-Abort (Smoke: Walls da).
4. **F29-S04** Transform nicht endlich.
5. **F29-S05** θ außerhalb ±π.
6. **F29-S06** Leere Golden-Walls → GPU-Fehler.
7. **F29-S07** Leere Live-Walls → GPU-Fehler.
8. **F29-S08** σ≤0 → Fehler.
9. **F29-S09** θ=0 bei sonst GT-Translation scored schlechter.
10. **F29-S10** Identity weit von GT-Translation.
11. **F29-S11** Wandzahlen Golden/Live (Dokumentation).
12. **F29-S12** pixelSize-Mismatch → GPU-Fehler.
13. **F29-S13** Negatives Suchfenster → ValueError.
14. **F29-S14** Negatives σ → ValueError.
15. **F29-S15** Unbekannter score_mode → hard.
16. **F29-S16** Alias `lf` → likelihood.
17. **F29-S17** Großes σ baut Feld.
18. **F29-S18** Kleines σ peakt auf Wandpixel.
19. **F29-S19** GT-θ nahe Kardinal.
20. **F29-S20** Fixture-Verzeichnis existiert.
21. **F29-S21** Charger Golden≠Live.
22. **F29-S22** Health zeigt score_mode hard/likelihood.
23. **F29-S23** Leere Map → bbox Fehler.
24. **F29-S24** n_particles=0 → ValueError.
25. **F29-S25** README beschreibt Fixture.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F29-G… / S… | `tests/katalog/f29_scorer_gt.py` |
| Bench-Lauf | `scripts/benchmark_scorers.py` → fixture `last_bench.json` |

---

## F30 — Partial-Scan Ground Truths (Five-Fixture Matcher)

Fünf synthetische Fixtures auf dem konfigurierten Test-Match-Dienst:

| Fixture | θ (ca.) | Dock live? | Toleranz |
|---------|---------|------------|----------|
| `room_a_partial` | −91° | nein | ±25 cm / ±2°, conf≥0,70 |
| `full_map` | +90° | ja | ±30 cm / ±2°, conf≥0,70 |
| `hall_partial` | +165° | nein | ±70 cm / ±8°, conf≥0,55 |
| `room_b_absent` | −179° | ja | ±30 cm / ±2°, conf≥0,70 |
| `room_b_partial` | −90,5° | nein | ±40 cm / ±5°, conf≥0,55 |

Skript: `scripts/bench_bedroom_partial.py` (prüft alle fünf).

### Gut-Fälle (10)

1. **F30-G01** Fixture lädt; Overlay/README da; θ nahe −91°.
2. **F30-G02** Blended Score(GT) ≥ 0,70 bei σ=1.
3. **F30-G03** Score(GT) ≥ Score(GT+2 m) + 0,20.
4. **F30-G04** Test-Match-Dienst particle seed=1 findet room_a-GT (±25 cm / ±2°, conf≥0,70).
5. **F30-G05** seed=7 ebenso.
6. **F30-G06** Legacy `full_map` (±30 cm / ±2°) und room_b_absent (~−179°, ±30 cm / ±2°, conf≥0,70) recoverbar.
7. **F30-G07** Lokaler CPU-Particle-Smoke liefert finite Transform.
8. **F30-G08** Payload enthält `golden_floor`, `live_floor`, `live_robot_cm`; room_b_absent- und room_b_partial-Overlay/README vorhanden; room_b_partial-GT θ≈−90,5°.
9. **F30-G09** Bench-Skript existiert; prüft room_a, full_map, hall, room_b_absent und room_b_partial.
10. **F30-G10** hall_partial (~165°) auf dem Test-Match-Dienst ohne Live-Dock (±70 cm / ±8°, conf≥0,55); kein Viertel-Turn daneben.

### Schlecht-Fälle (25)

1. **F30-S01** Fehlende Datei existiert nicht.
2. **F30-S02** pixelSize > 0.
3. **F30-S03** Live-Wände vorhanden.
4. **F30-S04** Transform endlich.
5. **F30-S05** θ in ±π.
6. **F30-S06** Leere Golden-Walls → Fehler.
7. **F30-S07** Leere Live-Walls → Fehler.
8. **F30-S08** σ=0 → Fehler.
9. **F30-S09** θ=0 scored schlechter als GT.
10. **F30-S10** Identity schlechter als GT.
11. **F30-S11** Golden hat mehr Wände als Live.
12. **F30-S12** pixelSize-Mismatch → Fehler.
13. **F30-S13** Negatives Suchfenster → Fehler.
14. **F30-S14** Negatives Lattice-Step → Fehler.
15. **F30-S15** +90° bei GT-Translation schlechter.
16. **F30-S16** Alias `lf` → likelihood.
17. **F30-S17** Großes σ baut Feld / Score endlich.
18. **F30-S18** Kleines σ peakt endlich.
19. **F30-S19** GT-θ nahe Kardinal −90°/270°.
20. **F30-S20** Alle fünf Fixture-Verzeichnisse inkl. Overlays existieren.
21. **F30-S21** Golden hat Dock, Live keines (room_a, hall, room_b_partial).
22. **F30-S22** Test-Health ok.
23. **F30-S23** Leere Map → bbox Fehler.
24. **F30-S24** n_particles=0 → Fehler.
25. **F30-S25** READMEs nennen die synthetischen Winkel: hall ≈165°, room_b_absent ≈−179°, room_b_partial ≈−90,5°.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F30-G… / S… | `tests/katalog/f30_bedroom_partial.py` |
| Bench-Lauf | `scripts/bench_bedroom_partial.py` → fixture `last_bench.json` |

---

## F31 — Live+Golden-Kartenfusion (Routing + Golden-Update)

Dieselbe Occupancy-Fusion gilt für **Navigation** (Golden-Frame) und **Golden-Update** (Live-Frame): Live-Wände werden zur Basis **addiert**; gemessener Live-Freiraum **räumt** belegte Zellen. GoTo plant auf der Fusionskarte und kürzt auf den live erreichbaren Präfix. Golden-Update committed die Fusion (nach optionalem Clutter-Prune) als neue Golden.

### Gut-Fälle (10)

1. **F31-G01** `fuse_maps_for_routing` liefert Floor- und Wall-Layer.
2. **F31-G02** Live-Wandzelle erscheint nach Fusion als Wand in Golden-Koordinaten.
3. **F31-G03** Live-Floor über goldenem Wall entfernt die Wandzelle (Freiraum gewinnt).
4. **F31-G04** Live-Floor ergänzt fehlenden Golden-Floor.
5. **F31-G05** Pfad auf Fusion umgeht Live-Hindernis, das Golden nicht kennt.
6. **F31-G06** Pfad auf Fusion nutzt von Live freigeräumte ehemalige Golden-Wand; Zielraum ohne Live-Floor (Partial-Scan, z. B. room_b) bleibt über Golden-Boden in der Fusion erreichbar — Planung `fused_sections`, Anfahrtziel nahe Eingang auf fused Floor (`goal_approach_live`), voller fused Pfad um Verbotszonen; kein Abbruch wegen fehlendem Live-Boden im Raumpolygon.
7. **F31-G07** `plan_point_goto_sections` mit Golden+Transform nutzt Strategie `fused_sections`. Produktiv-Einstieg ist ausschließlich `NavigationController.plan_route` (Dock, Raum, Klick-GoTo, Scan, Replan) — Coordinator/Scan rufen den Fusions-Algo nicht mehr direkt auf.
8. **F31-G08** Live-Präfix der Fusionsroute liegt nur auf Live-Floor.
9. **F31-G09** `fuse_maps_for_golden_update` / Rollover schreibt Fusion ins Live-Frame (Floor∪, Walls fused); Meta `fused_for_golden_update`.
10. **F31-G10** Ohne Golden/Transform bleibt Live-only-Planung möglich; Erstspeicherung Golden bleibt Live-Kopie.

### Schlecht-Fälle (25)

1. **F31-S01** Golden ohne Floor → Fusion/Planung Fehler.
2. **F31-S02** Live ohne Floor → Fusion/Planung Fehler.
3. **F31-S03** Transform `None` bei Routing-Fusion → Live-only oder Fehler.
4. **F31-S04** Leere Live-Walls → Fusion behält Basis-Walls.
5. **F31-S05** Leere Live-Floor → keine Freiraum-Subtraktion (Update/Routing).
6. **F31-S06** Live-Wand und Live-Floor dieselbe Zelle → Floor gewinnt (Subtraktion nach Add).
7. **F31-S07** Pixel-Size 0 → ValueError.
8. **F31-S08** Start nicht nahe fused clear → ValueError/NoPath.
9. **F31-S09** Ziel nicht nahe fused clear → ValueError/NoPath.
10. **F31-S10** Fusion blockiert kompletten Korridor → NoPathError.
11. **F31-S11** Live-Präfix leer (Ziel nur auf Golden) → NoPathError frontier.
12. **F31-S12** Forbidden punch entfernt fused Floor in Verbotszone.
13. **F31-S13** Reroute ohne Golden-Kontext fällt auf Live zurück.
14. **F31-S14** Identity-Transform: Live-Wall bei gleicher Pose = Golden-Wall-Add.
15. **F31-S15** Update-Fusion: alte Golden-Wand ohne Live-Floor bleibt Wand im Live-Frame.
16. **F31-S16** Fusion ändert Original-Maps nicht (Kopie).
17. **F31-S17** Update ohne Floor in Live → Abort/Fehler.
18. **F31-S18** Goal in Verbotszone nach Fusion weiterhin abgelehnt (Coordinator).
19. **F31-S19** `plan_point_goto_sections` ohne Golden → `direct_live`.
20. **F31-S20** Extrem große Live-Map: Fusion terminiert (kein Hang).
21. **F31-S21** Doppelte Live-Wall-Pixel → Set-Dedup.
22. **F31-S22** Footprint-Radius greift auf fused clear.
23. **F31-S23** Negativer robot_radius → ValueError.
24. **F31-S24** Strategie-String dokumentiert Fusion (`fused_sections`).
25. **F31-S25** Katalog 10+25 und Abdeckung verknüpft; Rollover-Tests decken Update-Fusion ab.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F31-G01…G08 / G10 / S01…S14 / S16 / S19…S24 | `tests/katalog/f31_map_fusion_routing.py` (G06 inkl. `room_b_absent`) |
| F31-G09 / S15 / S17 / S25 (Anteil Update) | `tests/test_golden_update.py` / `f31_map_fusion_routing.py` |
| F06-G09 (Partial ohne Live-Floor) | `tests/katalog/f06_nav_zone.py` |

---

## F32 — Golden-Update-Vorschau (Fusionsvorschau + Save/Restore unter Räume)

Unter **Räume** zeigt die Card die Buttons **Fusion** (Kartenupdate-Vorschau), **Referenzkarte speichern/updaten** und **Referenzkarte zurücksetzen**. **Fusion** schaltet auf die echte Fusionskarte (`golden_update`: Live-Wände addiert, Live-Freiraum räumt Golden-Belegung). Unter der Karte bleiben die Ansichtsbuttons einheitlich **Live / Referenzkarte / Overlay** — Overlay ist nur übereinandergelegte Wände, nicht die Fusionskarte.

### Gut-Fälle (10)

1. **F32-G01** Mit Golden+Live+Transform liefert `get_editor` ein `golden_update` View-Model (Floor/Wall Runs, bbox).
2. **F32-G02** „Fusion“ (Update-Vorschau) ist unter Räume wählbar, wenn `golden_update` oder Erstspeicherung (Live ohne Golden) möglich ist.
3. **F32-G03** In der Fusion-Ansicht wird die Fusionskarte gezeichnet (nicht nur Overlay-Wände).
4. **F32-G04** „Referenzkarte speichern/updaten“ ist unter Räume sichtbar und speichert/updated.
5. **F32-G05** „Referenzkarte zurücksetzen“ ist unter Räume sichtbar und nur aktiv bei `has_previous_golden`.
6. **F32-G06** Nach Speichern wechselt die Ansicht auf Golden; `has_golden` bleibt/wird true.
7. **F32-G07** Ohne Golden, mit Live: Fusion zeigt Live als Kandidaten für Erstspeicherung.
8. **F32-G08** Hinweistext in der Fusion-Ansicht erklärt Update / Speichern.
9. **F32-G09** Viewbar Live/Referenzkarte/Overlay und Karte-Toolbar enthalten keine Save-/Restore-/Fusion-Buttons; Save/Restore/Fusion nur unter Räume.
10. **F32-G10** Räume bleiben in der Fusion-Ansicht sichtbar (Golden-cm auf Fusionsvorschau).

### Schlecht-Fälle (25)

1. **F32-S01** Ohne Live und ohne Golden → Update-Reiter disabled/fehlt.
2. **F32-S02** Golden ohne Live/Transform → kein `golden_update` bzw. Fehlerfeld, Reiter disabled oder Hinweis.
3. **F32-S03** Fusion schlägt fehl → `golden_update_error`, kein Crash der Card.
4. **F32-S04** Save mit ungültigem keep_rooms → Fehler (bestehend F01), UI zeigt Fehler.
5. **F32-S05** Revert ohne Previous → Button disabled.
6. **F32-S06** Zeichnen im Update-Reiter startet nicht (oder wechselt auf Golden).
7. **F32-S07** GoTo im Update-Reiter optional aus / nicht als Hauptaktion.
8. **F32-S08** Poll/Refresh behält Update-Reiter, wenn weiterhin Daten da sind.
9. **F32-S09** pixelSize-Mismatch → kein korruptes View-Model.
10. **F32-S10** Leeres Floor nach Fusion → View-Model fehlt oder Fehler.
11. **F32-S11** Doppelklick Save parallel → kein doppelter Partial-Commit (bestehend).
12. **F32-S12** Nach Revert ist Previous-Swap korrekt (F18), Ansicht Golden.
13. **F32-S13** Missionen-Tab unverändert durch Update-Reiter.
14. **F32-S14** Overlay bleibt unabhängig vom Update-Reiter.
15. **F32-S15** `golden_update` ohne wall-Runs → Floor trotzdem sichtbar.
16. **F32-S16** Card ohne `golden_update`-Feld (alte Payload) → kein Crash, Update disabled.
17. **F32-S17** Sehr große Fusion → Payload bleibt nutzbar (komprimierte Runs).
18. **F32-S18** Save-Fehler lässt alte Golden sichtbar.
19. **F32-S19** Update-Reiter zeigt keine Verbotszonen-Zeichnung als Putzauftrag.
20. **F32-S20** Hard-Reload lädt Reiter-Zustand neu (Default nicht Update).
21. **F32-S21** Live-Matching an/aus ändert Update-Vorschau nach Rematch.
22. **F32-S22** Kein vacuum → Editor trotzdem mit Maps, Save kann scheitern sichtbar.
23. **F32-S23** `has_previous_golden` false nach Erstspeicherung → Restore disabled.
24. **F32-S24** Frontend-Unit: View-Mode `golden_update` mappt auf `golden_update` Base.
25. **F32-S25** Katalog 10+25 und Abdeckung verknüpft.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F32-G01 / S02 / S03 / S09 / S15 / S16 | `tests/katalog/f32_golden_update_view.py` |
| F32-G02…G10 / S01 / S05…S08 / S13 / S14 / S20 / S23…S25 | Card / Frontend E2E oder Unit |
| F32-S04 / S11 / S12 / S18 | bestehend F01/F18 + Card-Fehlerpfad |

---

## F33 — Mission-Track, Historie und Card-UX

Mission-Historie zeigt Start-/Endzeit. Kartenansichten zeichnen die **Spur der aktuellen Mission** (nicht die Altspur von Valetudo). Semantik der Spuren:

| Spur | Bedeutung | Clear-Events |
|------|-----------|--------------|
| **Mission-History-Track** (`swept_paths`) | Was dieser Lauf gefahren hat | Neuer Lauf startet leer; Capture nimmt nur Delta seit Baseline am Slice-Start |
| **Live-`mission_track_golden_cm`** | Dieselbe aktuelle Missionsspur auf Karte/Live | Ohne aktive Baseline (kein Lauf) → leer; mit Baseline → nur Post-Start-Delta |
| **GoTo-Malerei** (`last_nav_path_*`) | Geplante Anfahrtsroute | Clear bei Navigations-Abbruch; zusätzlich Clear beim Arming der Mission-Baseline |

Am Slice-Start (nach Match): Baseline = aktueller Valetudo-Pfad (Live-cm). Firmware-Reset (Pfad ersetzt) → gesamter neuer Pfad zählt. Prefix noch da → nur Suffix. Nach Raumende: Delta nach Golden mergen; am Ende `fusion_view`. Historie-Klick zeigt nur den gewählten Lauf (Reiter Missionen).

### Gut-Fälle (10)

1. **F33-G01** Historie-Eintrag enthält `started_at` und `ended_at` (ISO); Card zeigt beide formatiert.
2. **F33-G02** `extract_path_golden_cm` / `extract_path_live_cm` projizieren bzw. lesen Pfadpunkte.
3. **F33-G03** Editor-Payload liefert `mission_track_golden_cm` nur als **aktuelle** Missionsspur (Baseline-gefiltert), nicht als Roh-Valetudo-Altspur.
4. **F33-G04** Card zeichnet Mission-Track in Live/Golden/Overlay (durchgezogen, eigene Farbe).
5. **F33-G05** Bei Session-Phase `cleaning`/`suppressing_dock`/`mapping` wird `last_nav_goal_*` nicht gezeichnet / geleert.
6. **F33-G06** Slice-Start setzt Path-Baseline + leert GoTo-Malerei; nach jedem Raum und am Ende: nur `path_since_baseline` → Golden in `swept_paths` mergen (Firmware-Reset = ganzer neuer Pfad); am Ende `fusion_view`. Historie bei `partial`/`failed` mit OK-/Fehl-/Block + `error`.
7. **F33-G07** Klick auf Historie-Lauf (Reiter Missionen) aktiviert Preview: Spur auf Overlay/Referenz; unter Karte/Live erscheint diese Historie-Spur nicht.
8. **F33-G08** Klickbare Buttons nutzen Blau; `:active`/`.clicked` Animation; `:disabled` ausgegraut; aktiver Zustand (Tab/View/GoTo/Fusion) ist orange, nicht blau.
9. **F33-G09** GoTo-Button trägt Klasse `goto-active`/`is-active` (orange), solange GoTo-Modus an ist; Haupt-Tabs und Viewbar-Statusbuttons nutzen dieselbe Orange-Aktivfärbung.
10. **F33-G10** Default-`_viewMode` ist Overlay, sobald `live_on_golden` verfügbar (sonst Golden/Live-Fallback).

### Schlecht-Fälle (25)

1. **F33-S01** Historie ohne `ended_at` (laufend) → Endzeit „—“ / „läuft“, kein Crash.
2. **F33-S02** Ungültiges ISO-Datum → Rohstring oder Platzhalter, kein Crash.
3. **F33-S03** Leerer Live-Pfad → `mission_track_golden_cm` = [].
4. **F33-S04** Transform fehlt → kein Track, kein Crash.
5. **F33-S05** Pfad-Entity korrupt → leere Liste.
6. **F33-S06** Track mit einem Punkt → Linie optional aus, kein Crash.
7. **F33-S07** Goal bleibt sichtbar während `navigating` (nur Clean blendet aus).
8. **F33-S08** Goal-Clear bei Zone-Start: geplante Path-Linie darf bleiben oder entfallen dokumentiert; Goal weg.
9. **F33-S09** Fusion-Snapshot scheitert → Track trotzdem speichern, `fusion_view` null.
10. **F33-S10** Historie ohne `swept_paths` → Klick zeigt Hinweis, kein Crash.
11. **F33-S11** Historie mit Track ohne Fusion → Track auf aktueller Golden/Overlay.
12. **F33-S12** Zweiter Historie-Klick / Deselect schließt Preview.
13. **F33-S13** Preview und aktiver GoTo-Pfad gleichzeitig → Preview-Track priorisiert oder beides klar.
14. **F33-S14** Disabled-Button ohne Klick-Handler-Ausführung.
15. **F33-S15** Warn-Button (Abbrechen) bleibt erkennbar, hat trotzdem Klick-Feedback.
16. **F33-S16** GoTo aus → Button wieder blau (nicht orange); inaktiver Tab/View-Button bleibt blau (anklickbar) oder grau (disabled), nie fälschlich orange.
17. **F33-S17** Overlay-Default ohne Match → Golden, nicht hängendes Overlay.
18. **F33-S18** User wählt Live manuell → Auto-Overlay überschreibt nicht mehr.
19. **F33-S19** Update-Reiter bleibt erreichbar; Default bleibt Overlay nicht Update.
20. **F33-S20** Sehr langer Track → Zeichnung gekürzt/robust, UI bleibt bedienbar.
21. **F33-S21** Mehrere Assets in `swept_paths` → Preview nimmt Primary/erstes mit Track.
22. **F33-S22** Hard-Reload: Default wieder Overlay-Policy.
23. **F33-S23** Mission-Log-Zeiten in Lokalzeit der Card (Europe/Berlin lesbar).
24. **F33-S24** Card ohne `mission_track_golden_cm`-Feld (alte Payload) → kein Crash.
25. **F33-S25** Valetudo-Altspur (Baseline-Prefix) darf nach Missionsstart nicht in `swept_paths` / Live-Mission-Track erscheinen; ohne aktive Baseline ist Live-Track leer.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F33-G02 / G03 / G05 / G06 / S03…S05 / S08 / S09 / S25 | `tests/katalog/f33_mission_track_ux.py` |
| F33-G01 / G04 / G07…G10 / S01 / S02 / S10…S24 | Card / Frontend E2E oder Unit |

---

## F34 — Card-Hauptbereiche, Statusbox, Pause und deferred Room-Save

Die Card gliedert sich in drei Hauptbereiche (Karte → Räume → Missionen). Statusmeldungen stehen in einer klar erkennbaren Statusbox. Unter **Karte** und **Missionen** bietet die Viewbar **Live / Referenzkarte / Overlay** (übereinandergelegte Wände). Die echte **Fusion**-Kartenupdate-Vorschau liegt nur unter **Räume**. Abbrechen und Pausieren/Fortsetzen folgen dem Button-UX. Raumabänderungen (inkl. Verbotszone) speichern erst bei „Raum speichern“. Missions-Historie bleibt im Missionsreiter. dx/dy/dφ gehören in die Dashboard-Entity-Liste, nicht in die Card.

### Gut-Fälle (10)

1. **F34-G01** Statusbox zeigt Workflow, Match und Roboter/Nav klar getrennt vom Titel (nicht nur ein Meta-Einzeiler).
2. **F34-G02** Haupt-Tabs „Karte“, „Räume“, „Missionen“; Default-Tab ist Karte; aktiver Tab ist orange (`is-active`), die anderen blau und anklickbar.
3. **F34-G03** Reiter Karte: GoTo, Raumauswahl-Aktionen (Anfahren / Anfahren+Putzen), Abbrechen und Pausieren.
4. **F34-G04** Button „Aktuelle Aktion abbrechen“ ist klickbar hervorgehoben (blau / UX-Schema), nicht ausgegraut solange eine Aktion läuft oder Abbruch möglich ist.
5. **F34-G05** „Aktuelle Aktion pausieren“ setzt `action_paused`; Button wechselt zu „Aktuelle Aktion fortsetzen“; Resume hebt Pause auf. Die Mission bleibt in der Pause stehen und startet keinen nächsten Raum und keine nächste Zone.
6. **F34-G06** Reiter Räume: Zeichnen/Edit, Golden speichern/zurücksetzen; Verbotszone-Haken ändert nur Draft bis „Raum speichern“.
7. **F34-G07** Reiter Missionen: Pläne anlegen/ändern/löschen; Historie-Klick setzt Preview, Tab bleibt „Missionen“.
8. **F34-G08** Historie-Spur nur im Reiter **Missionen** (Auto-Last-Lauf beim Öffnen des Reiters). Unter **Karte**/Live/Referenzkarte/Overlay keine Historie-Spur und kein Historie-Caption; Live darf nur die aktuelle `mission_track_golden_cm` zeigen. Auto-Historie ersetzt die Basiskarte nicht durch `fusion_view`.
9. **F34-G09** Viewbar Live/Referenzkarte/Overlay wechselt die Basiskarte wirklich; Overlay malt immer Referenz + Live-Wände (nie Historie-`fusion_view`); aktiver View-Button orange; Fusion unter Räume orange wenn aktiv.
10. **F34-G10** Card rendert keine dx/dy/dφ-Asset-Tabelle mehr.

### Schlecht-Fälle (25)

1. **F34-S01** Statusbox ohne Payload → Lade-/Wartehinweis, kein Crash.
2. **F34-S02** Fehlerzustand erscheint in der Statusbox (Fehlerfarbe), Meta-Einzeiler entfällt.
3. **F34-S03** Tab-Wechsel zerstört ungespeicherte Raum-Polygone nicht.
4. **F34-S04** Pause ohne laufende Aktion → Button disabled oder No-Op.
5. **F34-S05** Pause während Navigation: Nav-Loop behandelt Valetudo-`paused` nicht als Ankunft.
6. **F34-S06** Pause während Zonenreinigung: Wait-Loop endet nicht bei `paused`.
7. **F34-S07** Resume ohne vorherige Pause → No-Op / idle.
8. **F34-S08** Abbrechen während Pause beendet Aktion, löscht Pause-Flag und bricht die laufende Mission ab (kein nächster Raum).
9. **F34-S09** Verbotszone anhaken ohne Speichern → Storage unverändert; Silent-Refresh hält Draft.
10. **F34-S10** „Änderungen verwerfen“ setzt Forbidden-Draft zurück.
11. **F34-S11** Historie-Klick springt nicht auf Tab Karte.
12. **F34-S12** Deselect Historie bleibt im Missionsreiter; Preview weg.
13. **F34-S13** Auto-Last-Mission nur einmal; nach Deselect nicht sofort wieder erzwungen.
14. **F34-S14** Overlay-Button disabled ohne `live_on_golden` (Karte); Missionsreiter darf Overlay mit Referenzkarte allein. Historie-`fusion_view` allein schaltet Overlay nicht frei und ersetzt die Overlay-Malerei nicht.
15. **F34-S15** Live-Button disabled ohne Live-Karte.
16. **F34-S16** Golden-Update-Aktionen (Fusion/Speichern/Zurücksetzen) nur unter Räume; Viewbar unter der Karte hat keinen Fusion-/Update-Button.
17. **F34-S17** Mission-Edit-Form braucht Name+Raum; leerer Plan speichert nicht.
18. **F34-S18** Pausieren-Button hat Klick-Feedback wie andere klickbare Buttons.
19. **F34-S19** Abbrechen-Label ist „Aktuelle Aktion abbrechen“, nicht „Navigation abbrechen“.
20. **F34-S20** View-Label „Overlay“ (nicht „Fusion“) in der Statusbox/Viewbar unter Karte/Missionen.
21. **F34-S21** Assets/`#assets`-Block fehlt im Card-DOM.
22. **F34-S22** Dashboard-Entity-Liste zeigt Verschiebung X/Y und Drehwinkel separat von der Card.
23. **F34-S23** Hard-Reload: Default-Tab Karte, Statusbox vorhanden.
24. **F34-S24** Scan/Matching-Status erscheint in der Statusbox während Suchfahrt.
25. **F34-S25** Katalog 10+25 und Abdeckung verknüpft.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F34-G05 / G06 / S05 / S06 / S09 | `tests/katalog/f34_card_layout_pause.py` |
| F34-G01…G04 / G07…G10 / S01…S04 / S07…S08 / S10…S25 | Card / Frontend E2E oder Unit |

---

## F35 — Busy-Spinner und Aktionsstatus

Beim Klick auf Aktionen und während Hintergrundjobs (Match, Navigation, Scan) zeigt die Statusbox einen sichtbaren Spinner und einen Klartext, was gerade läuft — damit „nichts passiert“ nicht mehr vorkommt.

### Gut-Fälle (10)

1. **F35-G01** Async-Button-Klick setzt sofort Busy-Label in der Statusbox (vor WS-Antwort).
2. **F35-G02** Spinner (`#status-spinner`) ist sichtbar, solange Busy oder Server-Hintergrundjob aktiv.
3. **F35-G03** Status-Hauptzeile nennt die Aktion (z. B. „Navigation wird gestartet…“, „Raum wird gespeichert…“).
4. **F35-G04** Nach erfolgreicher Antwort verschwindet lokaler Busy; Spinner bleibt bei `match_in_progress` / Scan / Navigation.
5. **F35-G05** `match_in_progress` → Spinner + „Match läuft…“.
6. **F35-G06** Session-Phase `ensuring_match` (oder scan.status) → Spinner + Suchfahrt-Text.
7. **F35-G07** Session-Phase `navigating|cleaning` → Spinner + `session_view.headline`.
8. **F35-G08** Fehler beendet Busy; Statusbox zeigt Fehler (errorish), Spinner aus (außer neuer Hintergrundjob).
9. **F35-G09** Verschachtelte Busy-Aufrufe (Depth) halten Spinner bis der äußerste fertig ist.
10. **F35-G10** Sync-Klicks (View-Wechsel, Tab) starten keinen Busy-Spinner.

### Schlecht-Fälle (25)

1. **F35-S01** Busy ohne Payload → Spinner + Label trotzdem, kein Crash.
2. **F35-S02** Doppelklick auf denselben Button → Depth/Label robust, kein hängender Spinner.
3. **F35-S03** WS-Fehler mid-Busy → Busy clear, Fehlertext.
4. **F35-S04** Silent-Refresh während Busy überschreibt Busy-Label nicht.
5. **F35-S05** Idle-Workflow ohne Busy → Spinner versteckt.
6. **F35-S06** `action_paused` allein → kein Dauer-Spinner (Pause ist ruhig).
7. **F35-S07** Historie-Preview allein → kein Busy-Spinner.
8. **F35-S08** Spinner-CSS animiert (`@keyframes` / transform), nicht statisch.
9. **F35-S09** aria/busy-Attribut oder Klasse `busy` am Statusbox-Root.
10. **F35-S10** Unbekannter WS-Typ → generisches „Befehl wird ausgeführt…“.
11. **F35-S11** GoTo-Kartenklick setzt Busy „Ziel wird angefahren…“.
12. **F35-S12** Abbrechen setzt Busy „Aktion wird abgebrochen…“.
13. **F35-S13** Pause/Resume setzt passendes Busy-Label.
14. **F35-S14** Mission starten/löschen setzt Busy.
15. **F35-S15** Golden speichern/zurücksetzen setzt Busy.
16. **F35-S16** Busy-Label in Deutsch (Klartext), keine Roh-WS-Typen als Hauptzeile.
17. **F35-S17** Disabled-Button erzeugt kein Busy.
18. **F35-S18** `_endBusy` bei Depth 0 ist No-Op.
19. **F35-S19** Nach Busy bleibt Workflow-Status wieder sichtbar.
20. **F35-S20** Lange Labels werden nicht abgeschnitten bis zur Unlesbarkeit (wrap ok).
21. **F35-S21** Parallel Match+lokaler Busy: beide Signale, Spinner an.
22. **F35-S22** Hard-Reload: kein hängender Spinner ohne Payload-Busy.
23. **F35-S23** Playwright kann Spinner-Sichtbarkeit und Busy-Text prüfen.
24. **F35-S24** Detailzeile darf Match/Raum-Infos behalten, während Hauptzeile Busy zeigt.
25. **F35-S25** Katalog 10+25 und Abdeckung verknüpft.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F35-G01…G10 / S01…S25 | Card / Frontend E2E (`frontend/tests/e2e/live-view.spec.js`) |

---

## F36 — Asset-Session-FSM

Pro Roboter eine State Machine: Phase, Intent, Capability-Fakten, harte Übergänge, `session_view`, Snapshot/Reconcile. **Einzige Phasenquelle** (kein paralleler `workflow_state`). Live-Matching ändert während Nav/Clean nur den Transform, nicht die Phase. Modul: `session_fsm.py`. Phase `mapping` für Post-Map-Kartierfahrt.

### Gut-Fälle (10)

1. **F36-G01** Start in `idle`; erlaubter Übergang `match_ok` → `matched`.
2. **F36-G02** `match_weak` bei niedriger Confidence.
3. **F36-G03** `matched` + `start_navigate` → `navigating`; `arrived` → `matched` (Intent nav-only).
4. **F36-G04** Nav-Intent clean: `arrived` → `cleaning`; `batch_done` + more_work → `suppressing_dock`.
5. **F36-G05** `suppressing_dock` + `dock_cleared` → zurück zu `matched` oder nächste Arbeit laut Intent.
6. **F36-G06** `pause` speichert Vor-Phase; `resume` stellt sie wieder her.
7. **F36-G07** `battery_low` / `must_charge` → `unavailable` + Fact `can_accept_work=False`.
8. **F36-G08** `session_view` liefert phase, headline, busy, allowed_actions.
9. **F36-G09** Reconcile: Snapshot `cleaning` + Roboter idle + kein Task → `matched` (kein toter Spinner).
10. **F36-G10** Snapshot round-trip (`to_snapshot` / `from_snapshot`) erhält Phase und Kontext.

### Schlecht-Fälle (25)

1. **F36-S01** `start_navigate` aus `cleaning` → Ablehnung mit Grund.
2. **F36-S02** Unbekanntes Event → Ablehnung.
3. **F36-S03** `match_ok` während `navigating` ändert Phase nicht (nur Facts/Transform-Hinweis).
4. **F36-S04** `resume` ohne Pause → Ablehnung.
5. **F36-S05** `arrived` außerhalb `navigating` → Ablehnung.
6. **F36-S06** `batch_done` außerhalb `cleaning` → Ablehnung.
7. **F36-S07** Doppel-`start_navigate` → Ablehnung.
8. **F36-S08** `cancel` aus `idle` → `idle`/`matched` ohne Crash.
9. **F36-S09** Negativer Akku in Facts wird geklemmt/abgelehnt.
10. **F36-S10** `allowed_actions["start_navigate"]` false in `cleaning`.
11. **F36-S11** `busy` false nach Reconcile aus totem `cleaning`.
12. **F36-S12** `failed` + `clear_error` → `idle`/`matched`.
13. **F36-S13** `room_blocked` aus `navigating` → `failed` mit Reason.
14. **F36-S14** Leerer Asset-ID beim Construct → ValueError.
15. **F36-S15** Kaputtes Snapshot ohne phase → Default `idle`.
16. **F36-S16** `suppressing_dock` ohne more_work → nach clear `matched`.
17. **F36-S17** `asset_available_again` nur aus `unavailable`.
18. **F36-S18** Headline nie Roh-Event-Name allein.
19. **F36-S19** `ensuring_match` → `match_ok` → `matched` dann Nav erlaubt.
20. **F36-S20** Parallel-Fact-Update ohne Event ändert Phase nicht.
21. **F36-S21** `cancelling` → `cancelled_done` landet in `matched`/`idle`.
22. **F36-S22** Intent `None` nach Finalize.
23. **F36-S23** `dock_seen` in `suppressing_dock` hält Phase bis clear.
24. **F36-S24** View `can_accept_work` false wenn unavailable.
25. **F36-S25** Katalog 10+25 registriert und unit-getestet.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F36-G01…G10 / S01…S25 | `tests/katalog/f36_asset_session.py` |

---

## F37 — Mission-Controller-FSM

Eigene FSM pro Lauf: Work-set (`pending`/`in_progress`/`done`/`blocked`/`deferred`), Assignment, Replan bei Blockade, Defer bei Unavailable/Akku, Finalize atomar mit Run-Status. Modul: `mission_fsm.py`. Event-Vertrag mit Asset-Session.

### Gut-Fälle (10)

1. **F37-G01** Start: `planning` → Assignment → `dispatching`/`running` mit pending rooms.
2. **F37-G02** `slice_finished` markiert Raum `done`, nächstes pending wird dispatched.
3. **F37-G03** Alle Räume `done` → `finalizing` → `completed`.
4. **F37-G04** `room_blocked`: Raum `blocked`, Replan auf anderes Asset wenn möglich.
5. **F37-G05** Kein Asset kann Rest erreichen → `partial` oder `failed` (je nachdem ob done>0).
6. **F37-G06** `asset_unavailable`: in_progress zurück auf deferred/pending → `waiting_capacity` oder Replan.
7. **F37-G07** `asset_available_again` aus `waiting_capacity` → erneut `replanning`/`dispatching`.
8. **F37-G08** `mission_view` zeigt phase, counts, unavailable assets, Gründe.
9. **F37-G09** Cancel → `cancelled` + Work-set eingefroren.
10. **F37-G10** Snapshot round-trip erhält Work-set und Phase.

### Schlecht-Fälle (25)

1. **F37-S01** Start ohne Räume → ValueError / failed.
2. **F37-S02** Start ohne Assets → ValueError.
3. **F37-S03** Event für unbekanntes Asset → Ablehnung/Ignorieren dokumentiert.
4. **F37-S04** `slice_finished` für Raum der nicht in_progress → Ablehnung.
5. **F37-S05** Doppel-Start während `running` → Ablehnung.
6. **F37-S06** Replan ohne pending ändert Phase nicht zu endless loop.
7. **F37-S07** Alle blocked, zero done → `failed` nicht `completed`.
8. **F37-S08** Unavailable ohne in_progress → trotzdem waiting/replan ok.
9. **F37-S09** Terminal-Phase akzeptiert keine Dispatch-Intents.
10. **F37-S10** Leere Assignment nach Replan aller blocked → finalize.
11. **F37-S11** `mission_view.busy` false in terminal.
12. **F37-S12** Deferred-Raum nicht als done zählen.
13. **F37-S13** Zwei Assets: blocked auf A, B übernimmt pending.
14. **F37-S14** Cancel in `waiting_capacity` → `cancelled`.
15. **F37-S15** Kaputtes Snapshot → sicherer Idle-Run oder Fehler.
16. **F37-S16** room_id leer in Event → Ablehnung.
17. **F37-S17** Finalize räumt in_progress.
18. **F37-S18** `partial` wenn done und blocked gemischt.
19. **F37-S19** Procrastinate: nur ein Asset, unavailable → waiting_capacity nicht failed.
20. **F37-S20** available_again ohne deferred/pending → running/completed korrekt.
21. **F37-S21** Unbekanntes Mission-Event → Ablehnung.
22. **F37-S22** Work-item state machine: pending→in_progress→done nur vorwärts erlaubt.
23. **F37-S23** blocked Raum nicht erneut an dasselbe Asset ohne Replan-Flag.
24. **F37-S24** View-Texte Deutsch/klar, keine Roh-Enums als einzige Headline.
25. **F37-S25** Katalog 10+25 registriert und unit-getestet.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F37-G01…G10 / S01…S25 | `tests/katalog/f37_mission_controller.py` |

---

## F38 — Voice-Status, Dock-Rückfahrt, Valetudo-Timeout-Härtung

Valetudo-HTTP mit Retry bei transienten Fehlern (Timeout / ClientError / 5xx mit MiioTimeout), Service `return_to_dock` (Dock-Pose aus Live- oder Golden-Transform; Suchring aus **4 Punkten** im Abstand `DEFAULT_DOCK_SEARCH_OFFSET_CM` = 40 cm ums Dock, nur Punkte auf Live-Freifläche werden angefahren — nearest-first; natives `home` **nur** wenn Livekarte `charger_location` zeigt und Abstand ≤`DEFAULT_DOCK_HANDOFF_CM` = 2 m; nach allen Suchpunkten ohne Live-Dock → Session-Fail, kein weiteres Ziellosfahren), Cancel unterbricht auch Valetudo-`returning` (V1: Stop allein reicht oft nicht → Pause), Sensor `voice_status` mit sprechbarem deutschen Satz und Assist-Attributen. Soft-Alias für Raum-Label in `clean_rooms`. Modul-Helfer: `voice_dock_helpers.py`, Retry in `valetudo_api.py`.

### Gut-Fälle (10)

1. **F38-G01** `_request_json` bei einmaligem `TimeoutError` → Retry → Erfolg (1. Versuch fail, 2. ok).
2. **F38-G02** HTTP 500 Body mit `MiioTimeout` → Retry → Erfolg.
3. **F38-G03** HTTP 503 Body mit `temporarily` → Retry → Erfolg.
4. **F38-G04** `ClientError` einmalig → Retry → Erfolg.
5. **F38-G05** Dock-Ziel: live `charger_cm` wird bevorzugt. `should_native_dock_handoff` true nur bei Live-Dock und Abstand ≤2 m (200 cm); false ohne Live-Charger (auch wenn Golden-Ziel nah wäre).
6. **F38-G06** Kein live-Charger, golden+Transform → Dock-Ziel. `dock_search_ring_cm` liefert 4 Kardinalpunkte ±40 cm. Nur Freifläche-Punkte werden geplant (`plan_route` / Fusionskarte). Mid-route/`home` nur bei Live-Charger ≤2 m. Coordinator enthält Suchfahrt und Fail-Meldung ohne Live-Dock.
7. **F38-G07** Voice-Satz bei aktiver Mission mit Fertig/Offen-Räumen (Deutsch).
8. **F38-G08** Voice-Attribute enthalten `robot_state`, `mission_name`, `rooms_*`, `floor_hint`.
9. **F38-G09** Soft-Alias: Raum per Label (casefold) auflösen für clean_rooms.
10. **F38-G10** Retry-Klassifikation: 408 und 502+timeout als transient markiert.

### Schlecht-Fälle (25)

1. **F38-S01** Drei Timeouts hintereinander → `ValetudoApiError` mit Attempt-Count.
2. **F38-S02** HTTP 400 → kein Retry, sofort Fehler.
3. **F38-S03** HTTP 401 → kein Retry.
4. **F38-S04** HTTP 404 → kein Retry.
5. **F38-S05** HTTP 500 ohne timeout/MiioTimeout/temporarily im Body → kein Retry.
6. **F38-S06** Drei ClientErrors → Fehler mit Attempt-Count.
7. **F38-S07** Dock-Ziel: weder live noch golden Charger → `None` / Fail-Pfad. Suchring um `(0,0)` hat Länge 4; `DEFAULT_DOCK_SEARCH_OFFSET_CM == 40`.
8. **F38-S08** Transform fehlt bei nur-golden Charger → kein Ziel. Ohne Freifläche-Punkte ums Dock → leere Kandidatenliste (Fail vor Fahrt).
9. **F38-S09** Voice ohne Mission → Satz ohne Missions-Klausel, leere rooms_*.
10. **F38-S10** Voice mit leeren Listen → kein „Fertig:“/„Offen:“-Müll.
11. **F38-S11** rooms_failed erscheinen als „Fehlgeschlagen:“ im Satz.
12. **F38-S12** Unbekanntes Raum-Label → Resolve-Fehler / missing.
13. **F38-S13** Soft-Alias trifft nicht auf Teilstring (nur exakt casefold name/label).
14. **F38-S14** Retry-Backoff-Sequenz ist 0.4 / 0.8 / 1.6 (Konstante).
15. **F38-S15** Nach erschöpften Retries Message enthält Methodenpfad.
16. **F38-S16** `is_transient_http_error` false für 422.
17. **F38-S17** Mehrere live-Chargers: erster nutzbarer Eintrag.
18. **F38-S18** Voice `battery_percent` None bleibt Attribut None, Satz ohne Akku-Zwang.
19. **F38-S19** session_phase/session_label fließen in Attribute.
20. **F38-S20** Dock-Quelle `live_chargers` wenn nur `chargers_cm` gesetzt. Handoff false bei 201 cm / ohne Live-Charger; true bei 200 cm. Nach erschöpfter Suchfahrt ohne Live-Dock: Coordinator meldet Fail (`Dock nach Suchfahrt nicht`), kein blindes `home`.
21. **F38-S21** Klassifikation: Body „Timeout“ case-insensitive.
22. **F38-S22** Kein Retry bei HTTP 501 (nicht in 500/502/503).
23. **F38-S23** Voice-Satz beginnt mit „Staubsauger“ + floor_hint.
24. **F38-S24** Resolve: Name gewinnt vor Label bei Kollision zweier Räume (dokumentiert).
25. **F38-S25** Katalog 10+25 in Registry registriert.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F38-G01…G10 / S01…S25 | `tests/katalog/f38_voice_dock_status.py` |

---

## F39 — Sofort-Stop bei Abbruch + Routing-Neuplan bei Match-Drift

User-Cancel („Aktion abbrechen“) muss den Sauger **sofort** anhalten: erst `stop`, dann bei Bedarf `pause`, bis Status idle/paused/docked/error — auch wenn Valetudo noch `going` zum letzten GoTo-Ziel ist (V1). Parallel: wenn Live-Matching die Karten-Transformation (Verschiebung/Winkel) über Schwellen ändert, wird die gefahrene Fusionsroute neu geplant (Defaults **30 cm** XY, **4°** Winkel). Optional wird ein Golden-Ziel neu in Live projiziert.

### Gut-Fälle (10)

1. **F39-G01** `transform_delta_exceeds` false bei identischer Transform.
2. **F39-G02** XY-Drift ≥ 30 cm → true; unter 30 cm → false.
3. **F39-G03** Winkel-Drift ≥ 4° → true; 3° → false (kleinste Abweichung).
4. **F39-G04** Winkel-Wrap (359° vs 1° ≈ 2°) bleibt unter Schwelle.
5. **F39-G05** `None`→Transform oder Transform→`None` zählt als Drift.
6. **F39-G06** `clear_robot_motion`: Stubborn `going` nach Stop → Pause → `paused`.
7. **F39-G07** `navigation.cancel` sendet `stop` **vor** Task-Cancel (Reihenfolge).
8. **F39-G08** `update_planning_transform` setzt `planning_transform` ohne die laufende Route sofort zu löschen.
9. **F39-G09** Defaults: `DEFAULT_REROUTE_TRANSFORM_XY_CM == 30`, `THETA_DEG == 4`.
10. **F39-G10** `only_returning=True` lässt normales `going` unangetastet (Dock-Suppress).

### Schlecht-Fälle (25)

1. **F39-S01** Confidence-Änderung allein ohne Pose-Drift → kein Delta.
2. **F39-S02** Negatives XY-Threshold bei NavigationController → ValueError.
3. **F39-S03** Negatives Theta-Threshold → ValueError.
4. **F39-S04** Beide Transforms `None` → kein Drift.
5. **F39-S05** `clear_robot_motion` Timeout ohne Clear → endet ohne Exception (Deadline).
6. **F39-S06** `only_returning` bei `cleaning`/`zone` → kein Interrupt.
7. **F39-S07** Cancel-Pfad im Coordinator nutzt `clear_robot_motion(..., only_returning=False)`.
8. **F39-S08** Dock-Suppress-Pfad nutzt `only_returning=True`.
9. **F39-S09** Reroute-Message enthält „match drift“ nach Transform-Replan.
10. **F39-S10** `goal_golden_cm` + neue Transform → Live-Goal wird reprojiziert.
11. **F39-S11** Unter-Schwellen-Drift → kein erzwungenes Replan (Route bleibt).
12. **F39-S12** `enable_reroute=false` → trotz Drift kein Transform-Replan.
13. **F39-S13** Rematch während Nav ruft `update_planning_transform` auf.
14. **F39-S14** Pause-Escalation: zweiter Interrupt ist `pause` wenn Stop wirkungslos.
15. **F39-S15** Nach erfolgreichem Transform-Replan ist `_route_transform` = neue Planning-Transform.
16. **F39-S16** 180°-Sprung zählt als Drift (min(Δ, 360−Δ)).
17. **F39-S17** XY genau 30 cm → Drift (inkl. Gleichheit).
18. **F39-S18** Theta genau 4° → Drift.
19. **F39-S19** Fake stubborn Stop lässt `going` stehen bis Pause.
20. **F39-S20** Cancel setzt Progress auf `cancelled`.
21. **F39-S21** Services-Beschreibung erwähnt Pause bei Abbruch.
22. **F39-S22** Manifest-Version ≥ 0.9.70.
23. **F39-S23** Transform-Replan respektiert `reroute_min_interval_s`.
24. **F39-S24** Fehlender Golden-Goal: Live-Goal bleibt, Fusion wird trotzdem neu geplant.
25. **F39-S25** Katalog 10+25 in Registry registriert.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F39-G01…G10 / S01…S25 | `tests/katalog/f39_cancel_transform_reroute.py` |

---


## F40 — RobotIO (Domain-Roboter-Schnittstelle)

`RobotIO` ist die einzige Domain-Schnittstelle, über die `rsb_core` (Routing, Session-FSM, Scan, Match-Orchestrierung) mit dem Roboter spricht. Keine direkten Valetudo-HTTP-Calls aus dem Hirn. Methoden decken Map/State, GoTo, Basic-Control (stop/pause/home/start), Zone-Cleanup und Motion-Clear ab. Produktiv verdrahtet die Integration die IO über die Robot-Bridge; Tests nutzen Fake-IO.

### Gut-Fälle (10)

1. **F40-G01** `RobotIO`-Protokoll definiert `get_map`, `get_state`, `goto`, `basic_control`, `start_zone_cleanup`, `clear_motion`.
2. **F40-G02** Fake-`RobotIO` liefert eine Valetudo-ähnliche Map-Dict mit `layers` und `pixelSize`.
3. **F40-G03** Fake-`get_state` liefert Statusstring (`idle`/`going`/`docked`/…).
4. **F40-G04** `goto(x_cm, y_cm)` wird vom Fake aufgezeichnet (Aufrufliste).
5. **F40-G05** `basic_control('stop')` und `'pause'` sind gültige Ops und werden aufgezeichnet.
6. **F40-G06** `start_zone_cleanup(rects)` nimmt Live-Rechtecke `[[x1,y1,x2,y2], …]` entgegen.
7. **F40-G07** `clear_motion(only_returning=False)` stoppt/pausiert bis Idle (Fake kann stubborn `going` simulieren).
8. **F40-G08** Domain-Code (`plan_route` / Navigation) importiert Valetudo-HTTP **nicht** direkt — nur `RobotIO`.
9. **F40-G09** `RobotIOError` unterscheidet Timeout, Rejected und Unavailable.
10. **F40-G10** Gleichzeitige Ops: Fake serialisiert Aufrufe (kein verschachtelter Map-Fetch während GoTo ohne Queue).

### Schlecht-Fälle (25)

1. **F40-S01** Unbekannte `basic_control`-Aktion → `RobotIOError` / Rejected.
2. **F40-S02** `goto` mit NaN/Inf-Koordinaten → Rejected, kein Aufruf an Transport.
3. **F40-S03** `get_map` Timeout → `RobotIOError` Timeout, Domain sieht Exception.
4. **F40-S04** Leere Zone-Liste an `start_zone_cleanup` → Rejected.
5. **F40-S05** `clear_motion` Deadline überschritten → Timeout-Fehler oder dokumentierter Soft-Fail.
6. **F40-S06** Doppel-`goto` ohne Clear: Fake erlaubt Retarget (zweiter Call überschreibt Ziel).
7. **F40-S07** `only_returning=True` bei Status `going` (nicht returning) → No-Op.
8. **F40-S08** Fehlender State nach Disconnect → Unavailable.
9. **F40-S09** Map ohne `layers` → Domain bekommt Fehler, kein Crash mit KeyError ungefiltert.
10. **F40-S10** Negatives Timeout-Budget an Fake → ValueError bei Konstruktion.
11. **F40-S11** Protocol-Implementierung ohne `get_map` → nicht als RobotIO nutzbar (isinstance/runtime check).
12. **F40-S12** Zone-Rects mit x1>x2 werden abgelehnt oder normalisiert (dokumentiert, konsistent).
13. **F40-S13** Concurrent `clear_motion` während `goto` → Motion hat Vorrang, GoTo verworfen.
14. **F40-S14** Home über `basic_control('home')` ist erlaubt, Domain Dock-Route bevorzugt aber GoTo-first.
15. **F40-S15** Sehr große Map-Payload (>N MB) → Fake kann kappen/Fehler; kein Speicher-Explosionstest-Crash.
16. **F40-S16** Unicode in State-String → kein Decode-Crash.
17. **F40-S17** Wiederholter `get_map` ohne Change liefert stabile Struktur (gleiche Keys).
18. **F40-S18** `start` Basic-Control ohne Session → Fake akzeptiert, Domain entscheidet Policy.
19. **F40-S19** Closed Fake (nach `close()`) → weitere Ops Unavailable.
20. **F40-S20** Falscher Typ für Zone-Rects (dict statt list) → Rejected.
21. **F40-S21** Goto-Ziel (0,0) ist gültig (Koordinatenursprung).
22. **F40-S22** Pause ohne vorherige Bewegung → Fake No-Op ok.
23. **F40-S23** RobotIO darf keine Valetudo-Credentials enthalten (kein host/user/pass Attribut am Protocol).
24. **F40-S24** Import `rsb_core.robot_io` existiert und exportiert `RobotIO`, `RobotIOError`, `FakeRobotIO`.
25. **F40-S25** Katalog 10+25 in Registry registriert.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F40-G01…G10 / S01…S25 | `tests/katalog/f40_robot_io.py` |

---


## F41 — Robot-Bridge (Integration ↔ Addon)

Die Robot-Bridge ist der langlebige Kanal zwischen dünner HA-Integration und Addon-Hirn. HA sendet User-Commands und Antworten auf Robot-Ops; das Addon sendet Robot-Ops (`get_map`/`goto`/…) und State-/Editor-Feeds. Bevorzugt WebSocket, HTTP-Fallback möglich. Während einer Addon-Session serialisiert die Bridge parallele RSB-Befehle. Valetudo-Timeouts bleiben in der Integration (Executor).

### Gut-Fälle (10)

1. **F41-G01** Bridge verbindet Peer-A (Integration) und Peer-B (Addon) und meldet `connected`.
2. **F41-G02** Addon-Request `get_map` → Integration antwortet mit Map-Dict (Roundtrip).
3. **F41-G03** Addon-Request `goto` → Integration Executor wird genau einmal aufgerufen.
4. **F41-G04** HA-User-Command `navigate_to_point` erreicht Addon-Handler mit Koordinaten.
5. **F41-G05** State-Feed vom Addon aktualisiert Integration-Spiegel (`session`, `navigation_progress`).
6. **F41-G06** Editor-Feed / `GET editor` liefert Card-kompatibles Payload-Subset.
7. **F41-G07** Abbruch-Command vom User wird als Bridge-Message zugestellt und löst Addon-Cancel aus.
8. **F41-G08** Reconnect nach kurzem Drop stellt Ops wieder her (Queue oder Retry).
9. **F41-G09** Message-IDs korrelieren Request/Response (kein Cross-Talk zweier paralleler Gets).
10. **F41-G10** Bridge-Token-Auth: gültiges Token → Connect ok.

### Schlecht-Fälle (25)

1. **F41-S01** Ungültiges Token → Connect abgelehnt, kein Partial-State.
2. **F41-S02** Unbekannter Robot-Op-Typ → Fehlerantwort, Session bleibt stabil.
3. **F41-S03** Timeout auf Robot-Op → Addon sieht Timeout-Fehler, kann fail-safe stoppen.
4. **F41-S04** Doppelte Message-ID → zweite Response verworfen oder Fehler (kein falsches Matching).
5. **F41-S05** Malformiertes JSON → Peer disconnect oder Error-Frame, kein Crash.
6. **F41-S06** User-Command während fremder aktiver Session → serialisiert/queued, nicht parallel ausgeführt.
7. **F41-S07** Bridge down mit laufender Nav → Integration stoppt Valetudo fail-safe und setzt Entity-Status klar.
8. **F41-S08** HTTP-Fallback wenn WS fehlt: derselbe Op-Contract.
9. **F41-S09** Zu große Map-Antwort → Frame-Limit-Fehler, kein Hang.
10. **F41-S10** Addon sendet State ohne Pflichtfelder → Integration ignoriert/markiert error, kein Entity-Crash.
11. **F41-S11** Gleichzeitige `goto`-Ops: nur eine in-flight pro Asset (Serialisierung).
12. **F41-S12** Replay alter Frames nach Reconnect ohne Seq → verworfen.
13. **F41-S13** Clock-Skew: Timestamps optional, Logik nicht von Client-Uhr abhängig.
14. **F41-S14** Ping/Pong Keepalive hält Idle-Verbindung.
15. **F41-S15** Falsche Schema-Version → klare Version-Mismatch-Fehlermeldung.
16. **F41-S16** Leerer Command-Name → Rejected.
17. **F41-S17** Binary/Non-UTF8 Frame → Error, kein Decode-Crash der Integration.
18. **F41-S18** Executor wirft ValetudoApiError → Bridge mappt auf structured error an Addon.
19. **F41-S19** Cancel während in-flight get_map → Request abgebrochen oder Result verworfen.
20. **F41-S20** Mehrere Assets: Ops tragen `asset_id`, kein Cross-Asset-Goto.
21. **F41-S21** Rate-Limit: Flood von User-Commands wird gebremst/serialisiert.
22. **F41-S22** Editor-Poll ohne Addon → Integration liefert last-known oder Fehlerfeld.
23. **F41-S23** Bridge-Log enthält keine Passwörter/Tokens im Klartext.
24. **F41-S24** Modul `rsb_core.bridge` (oder Addon/Integration-Contract) exportiert Message-Typen.
25. **F41-S25** Katalog 10+25 in Registry registriert.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F41-G01…G10 / S01…S25 | `tests/katalog/f41_robot_bridge.py` |

---


## F42 — Addon Command-/State-/Editor-API

Das Supervisor-Addon exponiert die Hirn-API: User-Commands (Navigation, Missionen, Rooms, Match), State- und Editor-Endpoints sowie Match-Orchestrierung. `match_backend` ist `remote` (VSD) oder `embedded`. Keine Valetudo-Secrets in der Addon-Config. Persistenz (Golden/Räume/Missionen) liegt im Addon-Volume.

### Gut-Fälle (10)

1. **F42-G01** `POST /v1/commands/navigate_to_point` mit gültigen cm-Koordinaten startet Nav-Session.
2. **F42-G02** `POST /v1/commands/return_to_dock` startet Dock-Route über `plan_route`.
3. **F42-G03** `POST /v1/commands/cancel_navigation` bricht ab und fordert Motion-Clear über Bridge.
4. **F42-G04** `GET /v1/state` liefert session/navigation/match/voice-Felder.
5. **F42-G05** `GET /v1/editor` liefert Card-kompatibles Editor-Payload (Maps, Rooms, Progress).
6. **F42-G06** `match_backend=remote` ruft konfigurierte Match-URL per HTTP auf.
7. **F42-G07** Golden speichern über Command persistiert auf Addon-Volume atomar.
8. **F42-G08** Health/Ready-Endpoint meldet ok wenn Bridge connected und Storage writable.
9. **F42-G09** Option `match_mode` particle|grid wird an Match-Client durchgereicht.
10. **F42-G10** Mehrere sequentielle Commands: Cancel vor neuem Navigate (Retarget-Semantik).

### Schlecht-Fälle (25)

1. **F42-S01** Command ohne Bridge-Connection → 503/Fehler, keine stille No-Op-Nav.
2. **F42-S02** Ungültiger JSON-Body → 400.
3. **F42-S03** Unbekannter Command-Pfad → 404.
4. **F42-S04** Match-URL unerreichbar → State zeigt Match-Fehler, Session fail sichtbar.
5. **F42-S05** Valetudo-Secret in Addon-Config-Schema verboten (Config-Validierung).
6. **F42-S06** Atomic Golden-Save: Crash mid-write lässt Previous intakt (Temp+Replace).
7. **F42-S07** Editor ohne Live-Map (Bridge get_map fail) → Payload mit Fehlerfeld, HTTP 200 oder 502 dokumentiert.
8. **F42-S08** Doppel-Start Mission → zweite abgelehnt oder ersetzt, kein paralleler Doppel-Clean.
9. **F42-S09** Negatives refresh/interval in Config → Reject bei Start.
10. **F42-S10** Volume read-only → Ready fail, klarer Log.
11. **F42-S11** Embedded-Match ohne CUDA → Fallback CPU oder klarer Fehler (kein Hang).
12. **F42-S12** Command-Token fehlt/falsch → 401.
13. **F42-S13** Zu großer Room-Polygon-Payload → 413/400.
14. **F42-S14** State-Schema-Version im Payload für Integration-Kompatibilität.
15. **F42-S15** Cancel ohne aktive Session → 200 No-Op oder idle-ack.
16. **F42-S16** navigate_to_room unbekannter Raum → Fehler mit Raum-ID.
17. **F42-S17** Concurrent editor GET während Golden-Update → konsistenter Snapshot.
18. **F42-S18** Match remote Timeout → Retry-Policy dokumentiert, State aktualisiert.
19. **F42-S19** Addon startet ohne match_url bei remote → Config-Fehler beim Boot.
20. **F42-S20** HTTP-Methode GET auf Command-POST-Pfad → 405.
21. **F42-S21** CORS/Bind nur localhost/Supervisor-Netz — kein offenes 0.0.0.0 ohne Auth (Config-Test).
22. **F42-S22** Persistenz-Pfad Escape (`../`) in Asset-Namen → rejected.
23. **F42-S23** Voice-Status-Felder im State analog F38.
24. **F42-S24** Paket/Modul für Addon-API-Contract-Tests importierbar ohne Supervisor.
25. **F42-S25** Katalog 10+25 in Registry registriert.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F42-G01…G10 / S01…S25 | `tests/katalog/f42_addon_api.py` |

---


## F43 — Thin Integration Proxy (HA-Hände, hard cutover)

Die HA-Integration ist dünn und **ohne Hirn-Quelltext**: kein `brain_mode`, keine Dateien für Wegsuche, Matcher, Zonenplaner, Golden-Update, Editor-Rechnung oder Zonenabdeckung. Diese Rechnung ist `POST /v1/compute/…` ans Addon. Warten auf Valetudo (Fahrt, Mission, Suchfahrt) bleibt hier. Valetudo-HTTP bleibt ausschließlich hier. Fehlendes Addon: die Integration lädt nicht, ein späterer Compute-Aufruf bricht sichtbar ab. Die Card spricht weiter nur HA WS/Services.

### Gut-Fälle (10)

1. **F43-G01** `navigate_to_point` plant über Addon `POST /v1/compute/route` (kein A* in der Integration).
2. **F43-G02** Service `cancel_navigation` proxied Cancel an Addon.
3. **F43-G03** WS `get_editor` liefert Addon-Editor-Payload (ggf. gecacht).
4. **F43-G04** Sensor/Entity Session-Phase folgt Addon-State-Feed.
5. **F43-G05** Bridge Robot-Op `get_map` wird von Integration per ValetudoApi ausgeführt.
6. **F43-G06** Bridge Robot-Op `goto` → Valetudo GoTo; Ack zurück an Addon.
7. **F43-G07** `clear_motion` Executor nutzt stop→pause-Härtung (F39).
8. **F43-G08** Config behält Valetudo-Host/User/Pass + Vacuum-Entity; ergänzt Addon-URL/Token (kein `brain_mode`).
9. **F43-G09** Bei Addon unreachable: Entities `unavailable` oder Fehlerattribut, Services fail sichtbar.
10. **F43-G10** Card-Service-Namen bleiben stabil (keine Breaking Rename der öffentlichen Services).

### Schlecht-Fälle (25)

1. **F43-S01** Addon down beim Service-Call → HomeAssistantError/Service-Fehler, kein lokaler Silent-Fallback-Nav.
2. **F43-S02** Veraltete Option ohne Addon-URL → Config-Flow-Fehler oder Repair-Hinweis.
3. **F43-S03** Valetudo down, Addon up: Robot-Ops failen structured; User-Command kann trotzdem State zeigen.
4. **F43-S04** Parallele Service-Calls werden an Bridge serialisiert.
5. **F43-S05** Entity Update trotz ungültigem State-Feed → last-good oder unknown, kein Traceback-Loop.
6. **F43-S06** WS get_editor Timeout → Fehlerantwort an Card.
7. **F43-S07** Executor mappt unbekannte Op → Error an Bridge.
8. **F43-S08** Passwort landet nicht in Entity-Attributen/Logs (Redaction).
9. **F43-S09** Unload der Integration schließt Bridge sauber und stoppt fail-safe.
10. **F43-S10** Reload Optionen reconnectet Bridge mit neuem Token.
11. **F43-S11** Vacuum-Entity fehlt → Setup-Fehler wie bisher.
12. **F43-S12** Doppelte Integration-Instanz: Bridge-Token/Asset-Isolation.
13. **F43-S13** Service-Schema in services.yaml bleibt dokumentiert und proxied.
14. **F43-S14** Kein `brain_mode` / `CONF_BRAIN_MODE` in Integration-Const; Editor rematcht nicht mehr lokal.
15. **F43-S15** Live-Matching-Orchestrierung (Throttle/Warm) liegt im Addon (`MatchOrchestrator`), nicht in HA.
16. **F43-S16** HA-Test mit Fake-Addon + Fake-Valetudo deckt Proxy-Pfad ab.
17. **F43-S17** Frontend unveränderte custom_elements-Name `robots-second-brain-card`.
18. **F43-S18** return_to_dock Service proxied, führt nicht natives vacuum.return_to_base aus.
19. **F43-S19** pause/resume Services proxied oder lokal Valetudo — dokumentiert konsistent.
20. **F43-S20** Config-Entry Migration von Pre-Addon speichert Addon-URL Default.
21. **F43-S21** Supervisor-Discovery findet Addon-Port wenn URL leer (optional).
22. **F43-S22** Robot-Bridge reconnect backoff bounded.
23. **F43-S23** Thin-Proxy-Modul importierbar in HA-Tests.
24. **F43-S24** Manifest Version bump bei Cutover; Docs nennen Addon-Pflicht.
25. **F43-S25** Katalog 10+25 in Registry registriert.

### Abdeckung

| Katalog-ID | Test |
|------------|------|
| F43-G01…G10 / S01…S25 | `tests/katalog/f43_thin_integration.py` |

---

## F44 — Live-Match-Throttle / Warm-Start (Addon-Hirn)

Rematch nur bei X/Y/Z-Deltas (Pfad / neue Wände / neue Freifläche), nicht bei bloßer Live-`nonce`. Warm-Start mit `init_poses` (Eliten), Early-Stop, Eliten-Cache und Fingerprint leben in `rsb_core.match_throttle.MatchOrchestrator` (Addon). GPU liefert `elites` und akzeptiert `init_poses`. HA rematcht nie selbst. Schwere Particle-Tests → `$RSB_MATCH_URL`.

Defaults: X=150 cm, Y=200 cm, Z=10000 cm²; Warm N=200, n_min=40, max_rounds=8; Early-Stop Confidence ≥0.75 nach ≥2 Runden.

### Gut-Fälle (10)

1. **F44-G01** Pfadlänge aus flachen Path-Punkten korrekt (Polyline).
2. **F44-G02** Fingerprint aus Wall-/Floor-Pixeln × pixelSize (cm / cm²).
3. **F44-G03** ΔPfad ≥ X → Rematch mit Warm-Start wenn Eliten + Confidence ok.
4. **F44-G04** ΔWände ≥ Y → Rematch (Grund `walls`).
5. **F44-G05** ΔFreifläche ≥ Z → Rematch (Grund `floor`).
6. **F44-G06** Warm-Payload setzt `init_poses`, Warm-N, max_rounds.
7. **F44-G07** `elites_from_match_result` übernimmt GPU-`elites`.
8. **F44-G08** `commit_success` speichert Fingerprint, Confidence, Eliten.
9. **F44-G09** Defaults X/Y/Z und Early-Stop-Schwelle wie Plan.
10. **F44-G10** Kein `brain_mode` in HA-Const; AGENTS beschreibt Addon-only.

### Schlecht-Fälle (25)

1. **F44-S01** Unter Schwellen → kein Rematch (`below_thresholds`).
2. **F44-S02** Kein Prior-Fingerprint → Kaltstart.
3. **F44-S03** Vendor-Map-ID-Wechsel → `map_reset` Kaltstart.
4. **F44-S04** Live-Matching aus → kein Rematch.
5. **F44-S05** `force=True` umgeht Gate (explizites Match-Command).
6. **F44-S06** Ohne Eliten kein Warm-Start.
7. **F44-S07** Schwache Prior-Confidence → kein Warm-Start.
8. **F44-S08** Leerer/zu kurzer Path → Länge 0.
9. **F44-S09** Custom-Thresholds greifen.
10. **F44-S10** Match-Result ohne Pose/Eliten → leere Elite-Liste.
11. **F44-S11** Fallback: Best-Pose als einzelne Elite.
12. **F44-S12** `warm_payload_extras` leer wenn kein Rematch.
13. **F44-S13** Mehrere Trigger gleichzeitig → reason `path+walls+floor`.
14. **F44-S14** `path_length_override` ohne Path-Punkte.
15. **F44-S15** GPU `particle.py` kennt `init_poses` / `elites` / Early-Stop.
16. **F44-S16** `ha_proxy` ohne `brain_mode`, mit `addon_url`.
17. **F44-S17** Negatives ΔPfad wird auf 0 geklemmt (kein Rematch durch Schrumpfen).
18. **F44-S18** Orchestrator mit `live_matching_armed=False`.
19. **F44-S19** Exact-Boundary Path == 150 triggert.
20. **F44-S20** Path 149.9 triggert nicht.
21. **F44-S21** Gleiche Vendor-ID ist kein Reset.
22. **F44-S22** Große Wall-Delta → `init_scores_valid=False`.
23. **F44-S23** Addon-API verdrahtet MatchOrchestrator / Live-Ingest.
24. **F44-S24** AGENTS nennt Development-GPU `:8091`.
25. **F44-S25** Katalog 10+25 in Registry registriert.

### Abdeckung

```text
F44-G01…G10 / S01…S25 ← tests/katalog/f44_match_throttle.py
```

---

## F45 — Dynamische Zonenabdeckung auf der Fusionskarte

Abgeschlossene Zonen werden auf der Fusionskarte festgehalten, im Koordinatensystem der Referenzkarte. Der raumweise Planer bekommt diese Fläche als Sperre: sie ist kein Putz-Ziel, ein Rechteck darf nur einen schmalen Rand hineinragen. Während der letzten Zone prüft der Lauf, ob die jetzt erreichbare Sollfläche (Missionsräume plus die Lücken dazwischen, ohne Verbot) schon zu ist. Fehlt ein Kern in Planergröße, wird nachgeplant. Abbruch trägt nicht ein. Eine Einzelraum-Mission saugt nicht den Rest des Stockwerks.

### Gut-Fälle (10)

1. **F45-G01** Rechteck mit festgehaltener Transformation trägt nur befahrbare Zellen ein, deren Mitte im Rechteck liegt.
2. **F45-G02** Dasselbe Rechteck ein zweites Mal ändert die Maske nicht.
3. **F45-G03** Die Transformation vom Absendezeitpunkt bestimmt die Golden-Zellen, nicht ein späterer Match.
4. **F45-G04** Nur ein erfolgreiches Ende schreibt die Maske; Abbruch lässt sie unverändert.
5. **F45-G05** Ein einzelner Missionsraum ist die Sollfläche, auch wenn daneben noch erreichbarer Boden liegt.
6. **F45-G06** Zwei Missionsräume ziehen den Verbindungsweg zwischen ihren Kernen in die Sollfläche.
7. **F45-G07** Verbotsfläche (Treppe/Dusche) fällt aus der Sollfläche.
8. **F45-G08** Nach einer überlappenden Nachbarzone plant der Flur kein zweites großes Rechteck über die alte Fläche.
9. **F45-G09** Abschlussprüfung hängt den Raum mit dem Rest an und endet, wenn der Kern zu ist.
10. **F45-G10** Solange ein Restkern bliebe, bleibt „noch Arbeit“ gesetzt, auch wenn die Warteschlange leer wäre.

### Schlecht-Fälle (25)

1. **F45-S01** Abbruch vor dem Start trägt keine Zelle ein.
2. **F45-S02** Zellen außerhalb der befahrbaren Fläche bleiben frei, auch wenn sie geometrisch im Rechteck liegen.
3. **F45-S03** Doppel-Eintrag nach Erfolg liefert null neue Zellen.
4. **F45-S04** Eine nur vorgemerkte laufende Zone steht noch nicht in der echten Maske.
5. **F45-S05** Ein Raum ohne Weg vom Roboter fällt aus der Sollfläche.
6. **F45-S06** Ein Raum, der nicht zur Mission gehört, wird nicht mitgesaugt.
7. **F45-S07** Verbotszellen gehören keinem Raum und liegen nicht in der Sollfläche.
8. **F45-S08** Ein Restzipfel unter der Mindestkante zählt nicht als neuer Kern.
9. **F45-S09** Ein massiver Kern von 80 cm Kantenlänge zählt.
10. **F45-S10** Ist der Raum schon voll in der Abdeckung, liefert der Planer keine Rechtecke.
11. **F45-S11** Der erlaubte Überstand in alte Fläche bleibt in der Größenordnung des schmalen Randes.
12. **F45-S12** Schrumpft die offene Sollfläche nicht, endet der Lauf mit „kein Fortschritt“.
13. **F45-S13** Nach der festen Obergrenze an Nachplanungen endet der Lauf, auch wenn noch Fläche offen ist.
14. **F45-S14** Offene Fläche ohne zugeordneten Raum mit Kern erzeugt kein neues Rechteck.
15. **F45-S15** Eine Lückenzelle gehört dem Missionsraum, dessen Rand am nächsten liegt.
16. **F45-S16** Eine Zelle im Raumpolygon gehört diesem Raum, auch wenn ein anderer Rand näher scheint.
17. **F45-S17** Deckt die laufende Zone die Sollfläche, bleibt danach kein Restkern.
18. **F45-S18** Lässt die laufende Zone einen Kern frei, gilt danach noch Arbeit.
19. **F45-S19** Ohne weiteren Raum und ohne Restkern darf angedockt werden.
20. **F45-S20** Der Teilabschluss nennt Grund und betroffene Räume.
21. **F45-S21** Liegt die Roboterzelle knapp neben dem Boden, wird sie auf die nächste befahrbare Zelle gezogen.
22. **F45-S22** Ein Streifen, auf den der Körper nicht passt, ist nicht erreichbar und nicht Sollfläche.
23. **F45-S23** Ein späterer Match verschiebt bereits eingetragene Zellen nicht.
24. **F45-S24** Voller Raum: die Probenahme meldet „schon zu“ und keine Fahrt.
25. **F45-S25** Dieselbe Hirn-Datei liegt im Addon-Paket und in der Integration; der Missionslauf ruft sie auf.

### Abdeckung

```text
F45-G01…G10 / S01…S25 ← tests/katalog/f45_zone_coverage.py
```

---

## F46 — Golden-Backbone + Live-Tür-Probe

Golden plant den Wunschpfad (Live-Türwand auf Golden-Floor sperrt den Backbone nicht). Live prüft abschnittsweise: bei Blockade erst GoTo vor die Tür (`ProbeApproach`), dann GoTo hinter die Tür (`ProbePush`), damit Valetudo-Onboard anstupst. Scheitert die Probe → sticky nur für diesen Nav-Lauf, einmal Umweg; neue User-Aktion (GoTo/Dock) leert sticky.

### Gut-Fälle (10)

1. **F46-G01** Live-Türwand auf Golden-Floor: `plan_golden_backbone` / Route-Strategie `golden_probe` liefert Pfad (kein sofortiges NoPath).
2. **F46-G02** `first_live_block_on_path` liefert `approach_cm` vor der Wand und `beyond_cm` hinter der Blockade auf dem Golden-Pfad.
3. **F46-G03** Navigation: erst GoTo Approach, nach Ankunft ein Push-GoTo hinter die Tür.
4. **F46-G04** Nach Push und freiem Durchgang (Live-Clear / Pose hinter Tür) weiter Drive auf Golden-Pfad bis Ziel.
5. **F46-G05** Probe-Fail → sticky Zellen gesetzt; Sticky-Replan umgeht die Stelle.
6. **F46-G06** Dieselbe sticky-Geometrie wird im selben Lauf nicht erneut geprobt.
7. **F46-G07** Neuer User-Nav-Lauf (run_waypoints-Start) leert sticky; Pfad darf wieder durch den Durchgang.
8. **F46-G08** Progress meldet Phasen (`probe_approach` / `probe_push` / sticky replan); nach Fail zeigt die Card Session „Fehler“ + Detail (nicht „Keine Mission“ / nicht „(paused)“ als RSB-Pause).
9. **F46-G09** Live-Wand außerhalb Golden-Floor (echtes Hindernis) bleibt Backbone-Hartsperre bzw. zwingt Umweg.
10. **F46-G10** Ankunft am Originalziel nach erfolgreicher Probe oder Sticky-Umweg.

### Schlecht-Fälle (25)

1. **F46-S01** Push-Budget erschöpft und kein Alternativpfad → failed, keine Endlos-Replans.
2. **F46-S02** Mid-Lauf-Replan (F14/Match-Drift) löscht sticky nicht.
3. **F46-S03** Kein Dauer-Retarget auf dasselbe `beyond_cm` (Push-Spam).
4. **F46-S04** Cancel während ProbeApproach → cancelled, Stop.
5. **F46-S05** Cancel während ProbePush → cancelled, Stop.
6. **F46-S06** `max_duration_s` überschritten während Probe → fail mit Zeitmeldung.
7. **F46-S07** Sticky nicht in Addon-/Golden-Storage persistiert.
8. **F46-S08** `beyond_cm` liegt auf dem Golden-Pfad hinter der Blockade (nicht vor der Tür).
9. **F46-S09** `approach_cm` liegt auf Live-Clear vor der Wand.
10. **F46-S10** Leere sticky-Alternativroute → NoPath/failed.
11. **F46-S11** Footprint-Radius greift bei Approach/Beyond-Wahl.
12. **F46-S12** Verbotszonen bleiben aus Backbone und Probe-Zielen.
13. **F46-S13** Ohne Golden/Transform bleibt Live-only (kein fake golden_probe).
14. **F46-S14** Robot stuck/error **oder** Idle/Paused nach Push-GoTo ohne Tür-Clear (Onboard „can't reach“) → Probe-Budget/Fail, nicht silent loop und nicht als User-Pause.
15. **F46-S15** Doppelte sticky-Zellen werden dedupliziert.
16. **F46-S16** Probe bei freiem Live-Pfad: kein unnötiger Push.
17. **F46-S17** Negativer robot_radius → ValueError.
18. **F46-S18** path_golden leer → kein Probe-Objekt.
19. **F46-S19** Blockade nur hinter dem Roboter (schon passiert) → kein erneutes Probe dorthin.
20. **F46-S20** Parallel zweites run_waypoints → already running.
21. **F46-S21** GoTo-Dock als neuer Lauf leert sticky (wie Klick-GoTo).
22. **F46-S22** Strategie-String `golden_probe` dokumentiert.
23. **F46-S23** Sticky-Replan zählt als Reroute/Info, nicht als unbegrenzter Probe-Retry.
24. **F46-S24** approach und beyond nicht identisch (Standoff).
25. **F46-S25** Katalog 10+25 und Abdeckung verknüpft.

### Abdeckung

```text
F46-G01…G10 / S01…S25 ← tests/katalog/f46_golden_probe.py
```

---

## F47 — Session-Integrität nach manuellem Tragen

Wenn der Roboter getragen wurde (z. B. Schlafzimmer → Dock) und Valetudo die alte Live-Session behält, kann RSB eine **hohe** Match-Confidence wiederverwenden, obwohl Pose/Dock nicht mehr stimmen. GoTo-Ziele landen dann außerhalb der Wohnung.

Vor dem Fahren (Mission/`ensure_match(scan_if_needed=True)`): Integrity prüfen, bei Fail Transform+Nonce verwerfen und **bestehendes F11** (`async_scan_until_matchable`) nutzen — keine eigene Wipe-Warteschleife. Normale Nav-Fehler (Tür/Hindernis) triggern F47 **nicht**.

### Gut-Fälle (10)

1. **F47-G01** Docked + Roboter nahe Live-Charger + Transform mappt Live-Charger nahe Golden-Charger → Integrity ok.
2. **F47-G02** Forced-Rematch am Slice-Start liefert Confidence ≥ Schwellwert und Integrity ok → kein F11.
3. **F47-G03** Docked, Pose ≥80 cm vom Live-Charger → `docked_pose_away_from_charger`.
4. **F47-G04** Transform mappt Live-Charger ≥150 cm vom Golden-Charger → `dock_transform_disagree`.
5. **F47-G05** Integrity-Fail → Transform und matched_live_nonce werden geleert (Persistenz-Contract).
6. **F47-G06** Integrity-Fail mit `scan_if_needed=True` → Einstieg in bestehendes F11 (`async_scan_until_matchable` / Scan-Progress), nicht eine neue Wipe-API.
7. **F47-G07** Fehlender Live- oder Golden-Charger: Regeln 1/2 feuern nicht (kein False-Positive); nur Forced-Rematch zählt.
8. **F47-G08** Status nicht docked/charging → Regel 1 greift nicht, auch wenn Pose weit vom Charger.
9. **F47-G09** Compute-Op `session_integrity` liefert `ok`/`reason` als Contract.
10. **F47-G10** Nach erfolgreichem F11 ist die gespeicherte Transform die Scan-Match-Transform (≥ Schwellwert).

### Schlecht-Fälle (25)

1. **F47-S01** Negativer Dock-Away-Schwellwert → ValueError.
2. **F47-S02** Negativer Transform-Disagree-Schwellwert → ValueError.
3. **F47-S03** Integrity ohne Transform → nicht `dock_transform_disagree` (fehlende Transform ist anderer Pfad).
4. **F47-S04** Integrity ohne Roboterpose → Regel 1 nicht als Away feuern.
5. **F47-S05** Genau 80 cm Docked-Abstand → Away (inkl. Gleichheit).
6. **F47-S06** Genau 150 cm Charger-Disagree → Disagree (inkl. Gleichheit).
7. **F47-S07** 79 cm Docked-Abstand → ok für Regel 1.
8. **F47-S08** 149 cm Charger-Disagree → ok für Regel 2.
9. **F47-S09** Mehrere Live-Charger: nächster zählt für Regel 1.
10. **F47-S10** Weak Forced-Rematch (`confidence` &lt; Schwellwert) → Recovery wie Integrity-Fail (F11-Einstieg).
11. **F47-S11** `scan_if_needed=False` + cached gute Confidence → kein Zwangs-F11 allein wegen F47 (Anfahren ohne Scan bleibt leichtgewichtig).
12. **F47-S12** Nav-Timeout allein → kein F47-Scan (Policy).
13. **F47-S13** F46 Probe-Fail allein → kein F47-Scan (Policy).
14. **F47-S14** Cancel während F11 nach Integrity-Fail → cancelled, Stop (F11-Verhalten).
15. **F47-S15** F11-Timeout nach Integrity-Fail → fail, alte Transform bleibt leer/nicht wiederhergestellt.
16. **F47-S16** Unbekannter Robot-Status-String → Regel 1 nicht docked.
17. **F47-S17** Identity-Transform + gleiche Charger-Position → ok.
18. **F47-S18** Charging-Flag zählt wie docked für Regel 1.
19. **F47-S19** Compute ohne Live-Map → bad_request/ComputeError.
20. **F47-S20** Compute ohne Golden bei Transform-Check → Regel 2 übersprungen, kein Crash.
21. **F47-S21** Parallel zweites ensure_match während F11 → serialisiert/abgelehnt wie F11.
22. **F47-S22** Konstanten `DEFAULT_SESSION_DOCKED_AWAY_CM==80`, `DEFAULT_SESSION_DOCK_DISAGREE_CM==150`.
23. **F47-S23** Reason-Strings stabil: `docked_pose_away_from_charger`, `dock_transform_disagree`, `weak_after_forced_rematch`.
24. **F47-S24** Integrity ok ersetzt keine niedrige Confidence (Rematch-Ergebnis bleibt maßgeblich).
25. **F47-S25** Katalog 10+25 und Abdeckung verknüpft.

### Abdeckung

```text
F47-G01…G10 / S01…S25 ← tests/katalog/f47_session_integrity.py
```

---

## Zählung (Soll)

| Feature | Gut | Schlecht | Summe |
|---------|-----|----------|-------|
| F01 Golden Map | 10 | 25 | 35 |
| F02 Räume | 10 | 25 | 35 |
| F03 Shape→Rechteck | 10 | 25 | 35 |
| F04 Matching | 10 | 25 | 35 |
| F05 Live-Pose | 10 | 25 | 35 |
| F06 Zone anfahren | 10 | 25 | 35 |
| F07 Punkt anfahren | 10 | 25 | 35 |
| F08 Anfahren+Putzen | 10 | 25 | 35 |
| F09 Workflows | 10 | 25 | 35 |
| F10 HA-Anbindung | 10 | 25 | 35 |
| F11 Scan-bis-matchbar | 10 | 25 | 35 |
| F12 Live-Ansicht/Overlay | 10 | 25 | 35 |
| F13 Klick-GoTo | 10 | 25 | 35 |
| F14 Live-Rerouting | 10 | 25 | 35 |
| F15 Roboter-Footprint | 10 | 25 | 35 |
| F16 Waypoint-Spacing | 10 | 25 | 35 |
| F17 Rolling-Carrot | 10 | 25 | 35 |
| F18 Previous Golden / Revert | 10 | 25 | 35 |
| F19 Verschiebung und Missionen | 10 | 25 | 35 |
| F20 Polygonpunkte und Edit-Hold | 10 | 25 | 35 |
| F24 Raum-Zonen-Heuristik | 10 | 25 | 35 |
| F25 Verbotszonen | 10 | 25 | 35 |
| F26 GPU-Match (optional HTTP) | 10 | 25 | 35 |
| F27 GPU-Partikelfilter | 10 | 25 | 35 |
| F28 Partikelfilter-Interna | 10 | 25 | 35 |
| F29 Ground-Truth-Scorer | 10 | 25 | 35 |
| F30 Bedroom-Partial-GT | 10 | 25 | 35 |
| F31 Live+Golden-Routing-Fusion | 10 | 25 | 35 |
| F32 Golden-Update-Reiter | 10 | 25 | 35 |
| F33 Mission-Track / Card-UX | 10 | 25 | 35 |
| F34 Card-Hauptbereiche / Pause | 10 | 25 | 35 |
| F35 Busy-Spinner / Aktionsstatus | 10 | 25 | 35 |
| F36 Asset-Session-FSM | 10 | 25 | 35 |
| F37 Mission-Controller-FSM | 10 | 25 | 35 |
| F38 Voice / Dock / Valetudo-Retry | 10 | 25 | 35 |
| F39 Sofort-Stop / Match-Drift-Reroute | 10 | 25 | 35 |
| F40 RobotIO | 10 | 25 | 35 |
| F41 Robot-Bridge | 10 | 25 | 35 |
| F42 Addon-API | 10 | 25 | 35 |
| F43 Thin Integration Proxy | 10 | 25 | 35 |
| F44 Live-Match-Throttle | 10 | 25 | 35 |
| F45 Zonenabdeckung | 10 | 25 | 35 |
| F46 Golden-Probe / Sticky | 10 | 25 | 35 |
| F47 Session-Integrität / F11-Einstieg | 10 | 25 | 35 |
| **Gesamt** | **440** | **1100** | **1540** |

---

## Beispiele im gewünschten Stil

### Feature Zone Anfahren (F06)
- **Gut:** Eine existierende Zone soll als Zielkoordinate angefahren werden. → `F06-G01`
- **Schlecht:** Die Zone existiert nicht in den Golden-/Room-Daten. → `F06-S01`
- **Gut:** Wir können einen Pfad zu der Zone finden. → `F06-G02`
- **Schlecht:** Es ist kein Pfad zu finden. → `F06-S02`

### Feature Punkt anfahren (F07)
- **Gut:** Punkt liegt in der erreichbaren Area. → `F07-G01`
- **Schlecht:** Punkt liegt nicht in der erreichbaren Area. → `F07-S01`

---

## Umsetzungshinweise

1. Testnamen an IDs koppeln, z. B. `test_f06_g01_navigate_existing_room`, `test_f06_s01_unknown_room`.
2. Reine Geometrie/Match/Pfad zuerst als Unit-Tests; HA-Flows als Integrationstests.
3. Policy-Fälle (Fallback-Pfad, Soft-Warnungen) im Code festlegen und den Katalog-Eintrag nachziehen.
4. Fortschritt: Checkliste pro ID abhaken, bis 350 abgedeckt sind.
