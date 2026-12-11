# Test catalog — RobotsSecondBrain

Status: Integration v0.10.0 (+ F18 previous-golden / revert; Docker brain)

**Rule (mandatory; see also repo-root `AGENTS.md`):** Every feature — including future ones — needs **at least 10 good cases** and **25 bad cases** that plausibly exercise it. Existing tests may cover IDs (link test name + ID).

Overall target: 18 classic features × 35 = **630 catalog cases** (later features add more rows in the count table).

ID scheme: `F{nn}-G{01..10}` / `F{nn}-S{01..25}`  
Example: `F06-G01` = feature 06 zone approach, first good case.

---

## Feature inventory

| ID | Feature |
|----|---------|
| F01 | Save and update golden map |
| F02 | Define and update rooms on the golden map |
| F03 | Convert shape → robot rectangle |
| F04 | Match live map ↔ golden map |
| F05 | Project live pose onto the golden map |
| F06 | Approach zone (GoTo chain into the room) |
| F07 | Approach point (single GoTo / waypoint) |
| F08 | Drive and clean (navigation + zone cleaning) |
| F09 | Workflows (post-map / early-match) |
| F10 | Home Assistant wiring (config, services, WebSocket, UI) |
| F11 | Scan until matchable (2 min cleaning, then GoTo freespace, max 10 min) |
| F12 | Live map view and overlay (preview before golden save; overlay after match) |
| F13 | Click-GoTo on the map (mode, immediate drive, retarget, section fallback, path in all views) |
| F14 | Live rerouting: replan remaining route when new walls/obstacles appear on the live map |
| F15 | Robot width / footprint: keep body clearance from walls (floor erosion) |
| F16 | Waypoint spacing: segments ≥70 cm, line simplification (string-pull / Douglas-Peucker) |
| F17 | Rolling carrot: far live target, advance while driving, use robot planner |
| F18 | Previous golden: keep one generation and revert when needed (swap-revert) |
| … | F19–F32 — see sections below |
| F33 | Mission track, history times, hide goal, card button UX, default overlay |
| F34 | Card main areas (map/rooms/missions), status box, pause/resume, deferred room save, debug transform |
| F35 | Busy spinner and action status in the status box |
| F36 | Asset session FSM (phase, transitions, session_view, reconcile) |
| F37 | Mission controller FSM (work-set, replan, defer, unavailable, finalize) |
| F38 | Voice status, dock return, Valetudo timeout hardening |
| F39 | Immediate stop on cancel + routing replan on match drift |
| F40 | RobotIO (domain robot interface for `rsb_core`) |
| F41 | Robot bridge integration ↔ addon/brain |
| F42 | Brain command/state/editor API + match backend |
| F43 | Thin integration proxy (services/WS → Docker brain, Valetudo executor; no local brain) |
| F44 | Live match throttle / warm-start (X/Y/Z gate, elites, early-stop; Docker brain) |
| F45 | Dynamic zone coverage (fusion map, per-room planner, completion check) |
| F46 | Golden backbone + live door probe (approach/push, sticky, no plan↔fail loop) |
| F47 | Session integrity after manual carry (dock/pose check → clear transform → F11) |

Implementation notes: see sections below and the integration README.

### Feature E2E (local)

Local end-to-end journeys (FakeValetudoApi + Playwright harness, no live robot):
see `tests/FEATURE_E2E.md` and `./scripts/run_feature_e2e.sh`.

```text
F01-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f01_golden_save_and_rollover
F02-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f02_rooms_upsert_remove_set
F02-G01 / F02-G08 (card click→map CSS/DPR math) ← frontend/tests/unit/card-coords.test.js
F02-G01 ← frontend/tests/e2e/card-clicks.spec.js::polygon_click_maps_to_golden_cm
F02-G01 ← frontend/tests/e2e/card-clicks.spec.js::polygon_click_dpr2_roundtrip
F02-G08 ← frontend/tests/e2e/card-clicks.spec.js::vertex_drag_updates_polygon
F02-S22 / F12 ← frontend/tests/e2e/card-clicks.spec.js::draw_ignored_in_live_mode
F02-G04 ← tests/katalog/f02_rooms.py (label/rename) + frontend/tests/e2e/card-rename.spec.js::rename_display_name_keeps_id
F02-S11 (rename collision) ← tests/katalog/f02_rooms.py + frontend/tests/e2e/card-rename.spec.js::rename_id_collision_rejected_via_service
F03-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f03_shape_to_live_rectangles
F04-G01 ← tests/ha/e2e/test_feature_journeys.py::test_e2e_f04_match_live_to_golden
F04-G02 / G03 / G05 ← tests/katalog/f04_match.py
F04-G04 ← tests/katalog/f04_match.py
F04-G05 ← tests/katalog/f04_match.py + tests/test_golden_update.py::test_match_reports_honest_confidence_on_shifted_walls
F04-S10 ← tests/katalog/f04_match.py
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
F12-G02 / G03 (colors) ← frontend/tests/unit/card-helpers.test.js::keeps golden and live map colors distinct
F12-G03 ← frontend/tests/e2e/live-view.spec.js::overlay_enabled_after_match
F12-S05 ← frontend/tests/e2e/live-view.spec.js::overlay_disabled_without_transform
F01-G01 (UI share) ← frontend/tests/e2e/live-view.spec.js::save_golden_from_live_preview
F13-G01 ← frontend/tests/e2e/card-goto.spec.js::goto_mode_click_starts_nav
F13-G04 ← frontend/tests/e2e/card-goto.spec.js::retarget_on_second_click
F13-G08 / G09 / G10 ← frontend/tests/e2e/card-goto.spec.js::path_visible_all_view_modes
F13-G02 / G05 / G06 / S01 / S05 ← tests/katalog/f13_click_goto.py
F14-G01 / G02 / G03 / G05 / S01 / S02 / S05 / S14 ← tests/katalog/f14_live_reroute.py
```

---

## F01 — Save and update golden map

Initial save and **atomic update**: match old→new golden, transform rooms/golden assets, commit only on success — otherwise keep the previous data.

### Good cases (10)

1. **F01-G01** Save the current Valetudo map after a mapping run as golden (initial save).
2. **F01-G02** Update: match old→new golden and commit a **fusion map** (add live walls; live free space clears golden occupancy; prune ghost walls on former free floor first; newly explored areas remain).
3. **F01-G03** Update with `keep_rooms: true` transforms room polygons into the new golden frame.
4. **F01-G04** Update with `keep_rooms: false` commits the new map with an empty room list.
5. **F01-G05** After a successful commit the “golden present” sensor is yes.
6. **F01-G06** `golden_updated_at` is set only after a successful atomic commit; match/fusion run in the executor (HA event loop stays responsive).
7. **F01-G07** Stored map contains fusion floor and wall layers; wall layer has no clutter on former free floor.
8. **F01-G08** Other golden assets (e.g. nav path on golden) are transformed with the update (or cleared per policy).
9. **F01-G09** Abort before commit leaves storage and memory on the previous state (atomicity).
10. **F01-G10** After a successful update the live transform to the new golden is identity — bound to the live `metaData.nonce`; a new nonce requires a fresh match (no frozen 100% score).

### Bad cases (25)

1. **F01-S01** Valetudo host unreachable — previous golden remains.
2. **F01-S02** Wrong password / 401 — previous golden remains.
3. **F01-S03** Timeout fetching the map — previous golden remains.
4. **F01-S04** Non-JSON response — previous golden remains.
5. **F01-S05** JSON without `layers` — previous golden remains.
6. **F01-S06** Empty layer list — previous golden remains.
7. **F01-S07** Old→new match confidence below threshold — **no commit**, previous data stays.
8. **F01-S08** Storage write error after a successful match — memory unchanged, previous data stays.
9. **F01-S09** Parallel second update — no half-migrated room mix.
10. **F01-S10** Corrupt room polygon during transform → abort, previous data.
11. **F01-S11** Call without a configured integration.
12. **F01-S12** Unknown `entry_id`.
13. **F01-S13** New map very different (other floor) → match fails → abort.
14. **F01-S14** Exception mid room migration → abort without partial write.
15. **F01-S15** Robot returns a map while status is `error` — abort on bad match.
16. **F01-S16** HTTP aborted mid-response — previous golden remains.
17. **F01-S17** Extremely large map — no crash; otherwise abort without commit.
18. **F01-S18** Update without usable floor → match/abort.
19. **F01-S19** WebSocket `save_golden` with invalid `keep_rooms` type.
20. **F01-S20** HA restart just before `async_save` — after restart still previous golden.
21. **F01-S21** Diagnostics without password leak.
22. **F01-S22** Editor without golden → clear message, no crash.
23. **F01-S23** Duplicate config entry for the same vacuum is prevented.
24. **F01-S24** Empty host in the config flow.
25. **F01-S25** After abort, room coordinates are still those of the **previous** golden map.

### Coverage by existing tests (excerpt)

| Catalog ID | Automated test |
|------------|----------------|
| F01-G02 / F01-G03 (match + room transform share) | `tests/test_golden_update.py::test_plan_rollover_translates_rooms_with_shifted_map` |
| F01-G02 / F01-G07 (clutter prune) | `tests/test_golden_update.py::test_prune_drops_walls_on_former_floor` |
| F01-G03 / F01-G08 (share) | `tests/test_golden_update.py::test_plan_rollover_identity_keeps_room_geometry` |
| F01-G04 | `tests/test_golden_update.py::test_plan_rollover_keep_rooms_false_clears_assets` |
| F01-S07 / F01-S13 (share) | `tests/test_golden_update.py::test_plan_rollover_aborts_on_low_confidence` |
| F01-G03 (polygon transform building block) | `tests/test_golden_update.py::test_transform_room_applies_translation` |

Still open for F01: atomic storage commit/rollback in HA (`F01-G06`, `F01-G09`, `F01-S08`, `F01-S20`, `F01-S25`), HTTP/config error paths, sensors.

---

## F02 — Define and update rooms on the golden map

Create, change, replace, delete polygons/rectangles; editor UI.

### Good cases (10)

1. **F02-G01** Create a room as a polygon (≥3 points); click points land on the golden map exactly where clicked (CSS coordinate space, independent of `devicePixelRatio` / canvas backing store).
2. **F02-G02** Create a room via rectangle shorthand.
3. **F02-G03** Change an existing room geometrically via `upsert_room`.
4. **F02-G04** Save/change label and iteration count; in the card rename only the visible **room name** (`label`) — technical room id (`name`) stays stable, geometry stays; the service may optionally change the id when unique.
5. **F02-G05** `set_rooms` replaces the entire room list atomically.
6. **F02-G06** Deleting a room removes it from storage and editor.
7. **F02-G07** Create several rooms at once and find them again.
8. **F02-G08** Dragging a room vertex on the map and saving persists new coordinates; hit-test and drag use the same CSS coordinate space as drawing.
9. **F02-G09** After a golden update with `keep_rooms: true`, room ids stay stable.
10. **F02-G10** Legacy rectangle lists migrate into polygon(+extras) in a readable way.

### Bad cases (25)

1. **F02-S01** Polygon with 0 points.
2. **F02-S02** Polygon with 1 point.
3. **F02-S03** Polygon with 2 points.
4. **F02-S04** Neither polygon nor rectangle nor rectangles.
5. **F02-S05** Missing room `name`.
6. **F02-S06** Empty name.
7. **F02-S07** Invalid coordinates (NaN / non-numeric).
8. **F02-S08** Rectangle with ≠4 values.
9. **F02-S09** `remove_room` for an unknown name.
10. **F02-S10** `set_rooms` with an empty list clears everything — afterwards clean without rooms fails (expected).
11. **F02-S11** Duplicate name in one `set_rooms` payload (last wins or reject — test the policy); rename onto an already used room id → reject, previous state remains.
12. **F02-S12** Iteration value 0 or >3 → validation error.
13. **F02-S13** `slack_cm` > 50 on room definition → reject.
14. **F02-S14** `snap_cm` > 50 → reject.
15. **F02-S15** Extremely self-intersecting polygon — save allowed, conversion stays robust (one AABB).
16. **F02-S16** Room polygon entirely outside golden bbox — storable; navigation later suffers (coupling).
17. **F02-S17** Upsert without shape fields.
18. **F02-S18** WebSocket room with only `polygon_cm` without mapping onto `polygon` — must be accepted/normalized; failure without normalization is a bug case.
19. **F02-S19** Concurrent delete and upsert of the same name — deterministic end state.
20. **F02-S20** Very many vertices (DoS-like) — limit or acceptable performance.
21. **F02-S21** Editor save without golden map — clear message.
22. **F02-S22** Cancelling draw leaves no half-room; drawing in live/overlay mode creates no draft points on live coordinates (coupling F12).
23. **F02-S23** Inconsistent `zones` / `rooms` aliases → validation.
24. **F02-S24** Old storage version without `rooms` key — migrate from `zones`.
25. **F02-S25** Invalid YAML/object in the service selector (wrong type).

---

## F03 — Convert shape → robot rectangle

Golden polygon → live → loose rectangle (slack ≤50 cm, snap).

### Good cases (10)

1. **F03-G01** Axis-aligned rectangle polygon → one live rectangle.
2. **F03-G02** Arbitrary polygon → exactly one AABB (default mode).
3. **F03-G03** Slack 50 cm expands the tight hull outward.
4. **F03-G04** Snap 25 cm snaps edges outward.
5. **F03-G05** Slack 0 + snap 0 yields a tight hull (test/debug).
6. **F03-G06** After a translation transform, rectangle corners are shifted correctly.
7. **F03-G07** Overshoot of the robot zone vs the tight hull stays within slack+snap.
8. **F03-G08** Several legacy polygons of one room produce several rectangles.
9. **F03-G09** An L-shape is intentionally covered by one loose rectangle (over-cleaning OK).
10. **F03-G10** Result is Valetudo-ready (4 corners / pA–pD).

### Bad cases (25)

1. **F03-S01** Missing transform → conversion for clean/nav rejected.
2. **F03-S02** Empty polygon.
3. **F03-S03** All points identical (degenerate).
4. **F03-S04** Slack > 50.
5. **F03-S05** Negative slack.
6. **F03-S06** Negative snap.
7. **F03-S07** Confidence too low — rectangles are not sent to the robot.
8. **F03-S08** Live coordinates after a broken transform (NaN).
9. **F03-S09** Rectangle with x1>x2 after a bug — normalize or error.
10. **F03-S10** Extremely large rectangle (whole map + slack) — still valid but documented.
11. **F03-S11** Grid mode with `grid_cm` ≤ 0.
12. **F03-S12** Grid mode without floor reference yields empty cover → fallback to loose rectangle.
13. **F03-S13** Polygon is only a 2D line (area 0) — robust behavior.
14. **F03-S14** Very large coordinates (overflow risk).
15. **F03-S15** Mixed int/float points — accepted.
16. **F03-S16** Wrong point structure `[[x],[y]]`.
17. **F03-S17** Room without `polygon_cm` in storage.
18. **F03-S18** Double conversion without a new match yields stable rectangles (determinism).
19. **F03-S19** Slack+snap combined exceeds a “felt” 50 cm strongly because of snap grain — policy: snap ≤50, document and test.
20. **F03-S20** Zone API gets an empty `rectangles` list → error before PUT.
21. **F03-S21** Invalid iteration value on the zone payload.
22. **F03-S22** Rectangles in golden cm sent to the robot without transform — must not happen.
23. **F03-S23** Transform rotation enlarges the AABB — still bound/log overshoot.
24. **F03-S24** Concurrent clean of two rooms with overlapping rectangles — sequential policy.
25. **F03-S25** Valetudo rejects the zone payload → error surfaced.

---
## F04 — Match live map ↔ golden map

Dock anchors, wall score, transform, thresholds.

### Good cases (10)

1. **F04-G01** Identity match golden↔golden → dx/dy≈0, high confidence.
2. **F04-G02** Pure live-map translation is recovered as dx/dy (grid + ICP refine, not silently 0).
3. **F04-G03** Dock rotation: small deviation (±~2°) **and** wall alignment (±90°/180°) are found (cardinal hotspots + fine search 0.3°, then ICP); transform stores `theta`.
4. **F04-G04** Confidence = **live→golden** likelihood field (Olson, σ≈1 px): all live wall points against one smeared golden field; 100% when live sits exactly on golden. No hard zeroing for partial maps/without dock. Tiny scribble maps are only softly down-weighted by wall length (floor ≥0.15), not forced to 0.
5. **F04-G05** dx/dy/theta sensors update; no fake 100% on shifted walls; 1-pixel offset without corrective transform scores softly (field > 0); residual far from dock after match is smaller than dock-anchor-only. Multiple dock stations are particle init anchors.
6. **F04-G06** Match after a successful mapping run exceeds `min_confidence_post`.
7. **F04-G07** Workflow status becomes `matched`.
8. **F04-G08** Charger present on both maps → anchor match.
9. **F04-G09** A new match updates `last_match_at`. Editor auto-rematch on a new live `nonce` is temporarily **off** (`EDITOR_AUTO_REMATCH=False`) because the fine match made the card/HA too sluggish; explicit match/scan/`ensure_match` still rematches.
10. **F04-G10** After match the editor shows a projectable robot pose.

### Bad cases (25)

1. **F04-S01** No golden map.
2. **F04-S02** Live map HTTP error.
3. **F04-S03** Live map without walls.
4. **F04-S04** Live map without floor.
5. **F04-S05** No charger on golden and live → fallback path, confidence may be low.
6. **F04-S06** Confidence below `min_confidence_post`.
7. **F04-S07** Confidence below `min_confidence_early` (workflow 2).
8. **F04-S08** Completely different floor / silhouette.
9. **F04-S09** Empty live map after restart.
10. **F04-S10** Match while the robot is still moving and the map is incomplete — low confidence; ICP aborts / does not raise the score when too few wall associations (no fake match).
11. **F04-S11** Corrupt compressedPixels.
12. **F04-S12** Different pixelSize golden vs live — documented behavior.
13. **F04-S13** Translation candidates around θ≈0 stay in the search window; cardinal rotations may shift dx/dy.
14. **F04-S14** Negative/nonsensical threshold in options — validation.
15. **F04-S15** Threshold > 1.
16. **F04-S16** Two parallel match calls — no inconsistent transform mix.
17. **F04-S17** Storage does not persist transform → lost after reload (bug case).
18. **F04-S18** Workflow stays `matched` wrongly at score 0; or a stored identity with confidence 1.0 after golden save is not shown as a fresh 100% match after a live-nonce change.
19. **F04-S19** Auth error fetching live.
20. **F04-S20** Timeout fetching live.
21. **F04-S21** Unexpected map class / vendor format change.
22. **F04-S22** Match without wall-overlap score computation (exception) → failed.
23. **F04-S23** Options reload mid-match.
24. **F04-S24** Entry unload during match.
25. **F04-S25** Diagnostics show score but no secrets.

---

## F05 — Project live pose onto the golden map

### Good cases (10)

1. **F05-G01** With a valid transform, live robot pose is drawn on the golden map.
2. **F05-G02** Pose updates when the robot moves.
3. **F05-G03** Angle follows `theta` of the transform.
4. **F05-G04** Editor payload contains projected pose fields.
5. **F05-G05** Sensors / attributes expose the projected pose.
6. **F05-G06** Pose remains consistent after rematch (new transform).
7. **F05-G07** Overlay and golden view use the same projected pose.
8. **F05-G08** Missing live pose → clear “no pose” state, no crash.
9. **F05-G09** Pose projection uses the same transform as room conversion.
10. **F05-G10** After golden update + identity transform, pose still projects.

### Bad cases (25)

1. **F05-S01** No transform → no projection onto golden.
2. **F05-S02** Corrupt pose numbers (NaN).
3. **F05-S03** Pose outside map bounds — clamped or marked invalid per policy.
4. **F05-S04** Stale pose after map nonce change without rematch.
5. **F05-S05** Live pose present but golden missing.
6. **F05-S06** Invertible transform edge cases (near-singular) — no crash.
7. **F05-S07** Rapid pose updates do not stall the card poll.
8. **F05-S08** Editor fetch with `fetch_live: false` omits robot.
9. **F05-S09** Wrong coordinate units mixed (px vs cm) — detected/rejected.
10. **F05-S10** Pose attribute missing in Valetudo map JSON.
11. **F05-S11** Multiple robot entities — projection bound to the entry’s vacuum.
12. **F05-S12** Transform confidence low — still project but UI may warn.
13. **F05-S13** Concurrent rematch while projecting — no torn pose.
14. **F05-S14** HA unload mid-projection.
15. **F05-S15** Huge coordinates — no overflow crash.
16. **F05-S16** Negative pixelSize — rejected upstream.
17. **F05-S17** Pose only in legacy field names — accepted or clearly unsupported.
18. **F05-S18** Card shows pose on live view without transform (live-native).
19. **F05-S19** Card must not show golden-projected pose without transform.
20. **F05-S20** Diagnostics include pose but no secrets.
21. **F05-S21** Websocket editor without pose keys — graceful.
22. **F05-S22** Race: save golden while projecting.
23. **F05-S23** Timezone / `last_match_at` irrelevant for pose; not a blocker.
24. **F05-S24** Docked robot still has a valid pose projection.
25. **F05-S25** Pose updates must not flood storage with map junk.

---

## F06 — Approach zone (GoTo chain into the room)

### Good cases (10)

1. **F06-G01** Navigate to an existing room / zone target.
2. **F06-G02** Find a path on traversable live floor to the zone — route stays on floor cells.
3. **F06-G03** Multi-waypoint GoTo chain progresses hop by hop.
4. **F06-G04** Cancel stops the chain and the vacuum.
5. **F06-G05** Retarget replaces the remaining plan.
6. **F06-G06** Complete the chain to the room target (`arrived`).
7. **F06-G07** Section fallback when the direct path is blocked.
8. **F06-G08** Path is visible in the card while navigating.
9. **F06-G09** Target is the geometric/walkable room center in the room polygon (live coordinates; `goal_inside_room`).
10. **F06-G10** `ensure_match` gate runs before nav when configured.

### Bad cases (25)

1. **F06-S01** Unknown room / zone.
2. **F06-S02** No path to the zone.
3. **F06-S03** No transform for golden→live conversion.
4. **F06-S04** Empty floor map.
5. **F06-S05** Weak match without scan permission → fail visible.
6. **F06-S06** Valetudo GoTo rejected.
7. **F06-S07** Robot status `error` mid-chain.
8. **F06-S08** Dock-return interrupts the chain unless suppressed.
9. **F06-S09** Goal in a no-go zone → rejected with a clear message.
10. **F06-S10** Goal off the map.
11. **F06-S11** Strict helper `require_floor=True`: room polygon without a live-floor interior point → ValueError. Nav/mission do not start.
12. **F06-S12** Timeout waiting for arrival.
13. **F06-S13** Auth failure talking to Valetudo.
14. **F06-S14** Map fetch fails mid-nav.
15. **F06-S15** Entry unloaded mid-nav.
16. **F06-S16** Parallel second navigate — cancel/queue policy.
17. **F06-S17** Second navigate while one is running — cancel/queue policy.
18. **F06-S18** HA unload during navigation.
19. **F06-S19** Degenerate room polygon.
20. **F06-S20** Path planner exception → surfaced error.
21. **F06-S21** Waypoints too dense or too sparse — spacing policy.
22. **F06-S22** Path must not cut walls (no downsample bridge across thin walls, no chord thinning, no straight shortcut through walls).
23. **F06-S23** Live reroute interaction (see F14) does not drop the goal.
24. **F06-S24** Robot status `error` during GoTo.
25. **F06-S25** Diagnostics show nav state without secrets.

---

## F07 — Approach point (single GoTo / waypoint)

### Good cases (10)

1. **F07-G01** Point on reachable floor → GoTo allowed.
2. **F07-G02** Point near floor (snap to nearest floor cell) → GoTo allowed.
3. **F07-G03** Click-GoTo from the card starts navigation immediately.
4. **F07-G04** Single waypoint arrives and reports success.
5. **F07-G05** Retarget on a second click.
6. **F07-G06** Cancel ends the GoTo.
7. **F07-G07** Path drawn for the single hop.
8. **F07-G08** Works with an existing transform.
9. **F07-G09** Progress includes `target_cm` and `robot_cm`.
10. **F07-G10** Section fallback when the direct cell is blocked.

### Bad cases (25)

1. **F07-S01** Point not in reachable area.
2. **F07-S02** Point outside map bbox.
3. **F07-S03** Point in a wall cell.
4. **F07-S04** Point in a no-go zone.
5. **F07-S05** No transform when the click is interpreted in golden space.
6. **F07-S06** Valetudo rejects GoTo.
7. **F07-S07** Timeout waiting for arrival.
8. **F07-S08** Auth/HTTP errors.
9. **F07-S09** Empty live map.
10. **F07-S10** NaN coordinates.
11. **F07-S11** Click while draw mode is active — ignored or mode ends per policy.
12. **F07-S12** Click in live mode without transform uses live coordinates.
13. **F07-S13** Point in golden cm wrongly sent as live without transform — must not happen.
14. **F07-S14** Concurrent GoTo calls.
15. **F07-S15** Entry unload mid-GoTo.
16. **F07-S16** Robot paused / docked unexpectedly.
17. **F07-S17** Map API errors while waiting.
18. **F07-S18** Goal jumps (room changed) mid-approach.
19. **F07-S19** Path planner failure.
20. **F07-S20** GoTo while cleaning mission owns the robot — deferred/rejected per policy.
21. **F07-S21** Extremely far point — still plans or fails clearly.
22. **F07-S22** Pixel vs cm mix-up.
23. **F07-S23** Card GoTo off → click selects room instead of navigating.
24. **F07-S24** Diagnostics without secrets.
25. **F07-S25** Cancel after arrival is a no-op.

---

## F08 — Drive and clean (navigation + zone cleaning)

`clean_rooms` with `navigate: true/false`, sequence of several rooms.

### Good cases (10)

1. **F08-G01** One room as an ad-hoc mission (`async_start_room_clean`): `_ensure_match(scan_if_needed=True)` (weak → F11 scan), then approach room center and start zone clean.
2. **F08-G02** `navigate: false` sends zone rectangles only.
3. **F08-G03** Several rooms run sequentially.
4. **F08-G04** Cancel stops nav/clean and the vacuum.
5. **F08-G05** Room iteration count is passed to Valetudo.
6. **F08-G06** Mission phases: (1) once `_ensure_match`, (2) sample zones, (3) nav with `ensure_match=False` to the **room center** on traversable floor (F08-G06).
7. **F08-G07** After zone/batch clean: status from `StatusStateAttribute` (HA often shows “Returning to dock” = Valetudo `returning`). While more batches/rooms remain, automatic dock return (`returning`/`docking`/`docked`/…) is broken with repeated `stop` and the next work starts immediately. Brief `cleaning→idle→returning` must not finish the wait early (grace + tighter polling with `suppress_dock_return`). After the **last** work, `returning` may count as done.
8. **F08-G08** Zone clean runs onboard: after `clean` the robot is left alone until the batch finishes — no `stop`, no new zone points *during* that batch.
9. **F08-G09** Pause/resume around clean/nav.
10. **F08-G10** Mission history records rooms done/failed/blocked.

### Bad cases (25)

1. **F08-S01** No rooms configured.
2. **F08-S02** Unknown room id.
3. **F08-S03** No transform.
4. **F08-S04** Empty rectangles after conversion.
5. **F08-S05** Weak match / scan timeout fails visibly when scan is required.
6. **F08-S06** Valetudo zone clean rejected.
7. **F08-S07** Auth errors.
8. **F08-S08** Map fetch fails.
9. **F08-S09** Robot `error` mid-clean.
10. **F08-S10** Dock return not suppressible → mission stuck — detect and fail.
11. **F08-S11** Goal in no-go zone.
12. **F08-S12** Parallel cleans of overlapping rooms — sequential policy.
13. **F08-S13** Invalid iterations on payload.
14. **F08-S14** Entry unload mid-mission.
15. **F08-S15** Transform changes strongly during a running zone (rematch) — running zone is not aborted/resent; new transform applies to later rooms.
16. **F08-S16** Cancel during zone clean.
17. **F08-S17** More zones than vendor `zoneCount.max` (5): split into batches of ≤5 via `async_run_zone` / `iter_zone_batches`; no unlimited single PUT.
18. **F08-S18** Empty room list after filter.
19. **F08-S19** Clean while mapping session forbids it.
20. **F08-S20** Timeout on a single room.
21. **F08-S21** Partial success recorded in history.
22. **F08-S22** Forbidden rooms skipped/blocked with reason.
23. **F08-S23** Service selector wrong types.
24. **F08-S24** Diagnostics without secrets.
25. **F08-S25** After abort, no half-applied zone list remains active on the robot (best-effort stop).

---

## F09 — Workflows (post-map / early-match)

### Good cases (10)

1. **F09-G01** Post-map workflow starts after mapping when confidence is high enough.
2. **F09-G02** Early-match workflow triggers when early threshold is met.
3. **F09-G03** Workflow status transitions are visible on sensors.
4. **F09-G04** Afterwards clean/nav per workflow 1 is possible.
5. **F09-G05** Cancel aborts the workflow cleanly.
6. **F09-G06** Successful match sets `matched`.
7. **F09-G07** Scan sub-step uses F11 when needed.
8. **F09-G08** Options `enable_early_match` respected.
9. **F09-G09** Thresholds `min_confidence_post` / `min_confidence_early` respected.
10. **F09-G10** Workflow can complete without starting clean when only match was requested.

### Bad cases (25)

1. **F09-S01** No golden for post-map.
2. **F09-S02** Confidence never reaches threshold → fail/timeout.
3. **F09-S03** Valetudo errors mid-workflow.
4. **F09-S04** Auth failures.
5. **F09-S05** Disabled early-match still allows post path.
6. **F09-S06** Invalid thresholds in options.
7. **F09-S07** Parallel workflow starts — single-flight policy.
8. **F09-S08** Entry unload mid-workflow.
9. **F09-S09** Map nonce thrash — rematch gating.
10. **F09-S10** Robot docked/unavailable.
11. **F09-S11** Scan timeout inside workflow.
12. **F09-S12** Clean step fails after match — workflow records failure.
13. **F09-S13** Cancel during scan phase.
14. **F09-S14** Cancel during clean phase.
15. **F09-S15** Wrong vacuum entity on entry.
16. **F09-S16** Empty live map.
17. **F09-S17** Other floor silhouette.
18. **F09-S18** HA restart mid-workflow — no corrupt storage.
19. **F09-S19** Service called twice quickly.
20. **F09-S20** Missing bridge/brain — fail ready.
21. **F09-S21** Diagnostics without secrets.
22. **F09-S22** Sensor remains `scanning` after failure — must clear.
23. **F09-S23** Early threshold ≥ post threshold oddity — documented/validated.
24. **F09-S24** Workflow status unknown enum — handled.
25. **F09-S25** UI does not claim success on failure.

---

## F10 — Home Assistant wiring (config, services, WebSocket, UI)

### Good cases (10)

1. **F10-G01** Config flow completes with brain URL + tokens + vacuum.
2. **F10-G02** Options flow updates brain URL.
3. **F10-G03** Services are registered and callable.
4. **F10-G04** Sensors update from coordinator data.
5. **F10-G05** WebSocket editor API returns a payload.
6. **F10-G06** Card loads and polls.
7. **F10-G07** Unload removes services/listeners cleanly.
8. **F10-G08** Reload entry reconnects to the brain.
9. **F10-G09** Translations/strings resolve for the active language.
10. **F10-G10** HACS/hassfest manifest fields validate.

### Bad cases (25)

1. **F10-S01** Missing brain URL → not ready.
2. **F10-S02** Unreachable brain → not ready.
3. **F10-S03** Short tokens rejected.
4. **F10-S04** HTTP (non-TLS) brain URL rejected except loopback policy.
5. **F10-S05** Vacuum already configured → abort `already_configured`.
6. **F10-S06** Invalid vacuum entity.
7. **F10-S07** Service call with unknown entry id.
8. **F10-S08** Service call missing required fields.
9. **F10-S09** WebSocket command unknown.
10. **F10-S10** WebSocket without auth context.
11. **F10-S11** Card with wrong entry id.
12. **F10-S12** SSL verify true against self-signed without trust → fail.
13. **F10-S13** Options save with empty token clears auth — rejected or requires reauth.
14. **F10-S14** Duplicate domain data keys.
15. **F10-S15** Migration from legacy options.
16. **F10-S16** HA restart restores entry.
17. **F10-S17** Disabled entry does not poll.
18. **F10-S18** Coordinator exception → sensors unavailable, not crash.
19. **F10-S19** Frontend resource missing — card errors gracefully.
20. **F10-S20** Service exceptions become HomeAssistantError.
21. **F10-S21** Diagnostics redact tokens/passwords.
22. **F10-S22** YAML config for this integration is not supported (config-entry only).
23. **F10-S23** Multiple entries select via `config_entry_id`.
24. **F10-S24** Stale websocket subscriptions closed on unload.
25. **F10-S25** Log spam bounded on repeated brain failures.

---

## F11 — Scan until matchable (hybrid: 2 min cleaning, then GoTo, max 10 min)

When the live map does **not** match golden well enough, the scan run first starts a normal **clean** (BasicControl `start`, default **120 s**). The V1 finds free space itself — without GoTo targets that often fail with "cannot reach the target point". If confidence is still too low, phase 2 follows: **GoTo toward new freespace** — goals on the border to **unknown** map area (not only wall edges), preferably far from the known floor centroid and from already visited hops. Planned paths/`target_cm` are reported for the card (`path_cm` → `last_nav_path_*`). Goal: grow reachable area quickly, then confidence ≥ threshold. Hard cap: **10 minutes**. On exit, a running clean is stopped.

Confidence = **min**(wall hit rate golden→live, live→golden). Walls only; floor/rooms do not count. See matcher `match_confidence`.

### Good cases (10)

1. **F11-G01** Live already ≥ threshold → immediate success, **no** `start`, no GoTo.
2. **F11-G02** Below threshold; after clean start and a grown live map → match ≥ threshold; `stop` at the end.
3. **F11-G03** Phase-2 GoTo goals lie on floor, not in wall cells; true frontier = unknown neighbor (not only wall).
4. **F11-G04** Early success ends the scan without clean/GoTo.
5. **F11-G05** Custom threshold is respected.
6. **F11-G06** Progress: attempt counter, confidence, `mode=cleaning`/`goto`, interim transform; in GoTo phase `path_cm` + `target_cm` set.
7. **F11-G07** GoTo goals: separation from visited; bathroom+corridor prefers a target toward unexplored corridor (not wall oscillation).
8. **F11-G08** After success the stored transform is the last measured match transform.
9. **F11-G09** Service `scan_until_matchable` sets workflow to `scanning` until done.
10. **F11-G10** Cancel during cleaning phase → `CancelledError`, `stop` sent, not `matched`.

### Bad cases (25)

1. **F11-S01** Unusable/empty map → abort.
2. **F11-S02** Permanently no floor in the cleaning phase → timeout, no endless loop.
3. **F11-S03** Timeout at permanently low confidence.
4. **F11-S04** Clean `start` fails → abort.
5. **F11-S05** Auth/401 on map fetch → abort.
6. **F11-S06** Map fetch fails → abort.
7. **F11-S07** Missing robot pose: cleaning phase still runs; short budget → timeout (no pose abort).
8. **F11-S08** `max_seconds` ≤ 0 → validation.
9. **F11-S09** `min_confidence` outside 0…1 → validation.
10. **F11-S10** Cancel after success is a no-op.
11. **F11-S11** GoTo phase with no frontier → timeout.
12. **F11-S12** Valetudo GoTo rejected in phase 2 — retry/other frontier or fail.
13. **F11-S13** Wall-only layer → like S02 (timeout in cleaning phase).
14. **F11-S14** Entry unload mid-scan.
15. **F11-S15** Other floor → timeout, no false `matched`.
16. **F11-S16** Parallel scan starts — single-flight.
17. **F11-S17** Brain/match unreachable during score → fail.
18. **F11-S18** Huge map — no crash.
19. **F11-S19** Dock return during scan — suppress or handle.
20. **F11-S20** Clean already running from elsewhere — policy.
21. **F11-S21** Progress callback throws — scan still ends cleanly.
22. **F11-S22** Threshold exactly at boundary — inclusive policy documented.
23. **F11-S23** Clock skew / long pause — still respects max seconds.
24. **F11-S24** Diagnostics without secrets.
25. **F11-S25** After timeout workflow is not left as `matched`.

### Coverage (excerpt)

| Catalog ID | Automated test |
|------------|----------------|
| F11-G01 / G02 + F08-G01 / S05 (scan before clean) | `tests/ha/e2e/test_ensure_match_scan.py` |

---

## F12 — Live map view and overlay

Without golden, show the live map in the card (no blind save). With golden, switch Live / Golden / Overlay. Overlay only after match (transform): live walls in the golden frame. Room drawing only in golden mode.

### Good cases (10)

1. **F12-G01** Live preview without golden.
2. **F12-G02** Toggle live / golden.
3. **F12-G03** After a successful match with transform: overlay shows golden + live walls (`live_on_golden`) in fixed distinct colors; rooms have their own shades with contrast to both wall colors. **Selected room** uses active orange (`#ef6c00` / `roomFillSelected`) with denser fill and orange outline — not only a thin white line. Draw order floor → room fills → walls (golden, then live) → room outlines so wall occlusion in overlay stays visible and room fills do not fake a “map delta”.
4. **F12-G04** Save golden from live preview.
5. **F12-G05** Overlay disabled without transform.
6. **F12-G06** Colors for golden vs live stay distinct in unit tests.
7. **F12-G07** View preference survives refresh where designed.
8. **F12-G08** Robot pose on the correct layer per view.
9. **F12-G09** Path/track rendering rules per view mode.
10. **F12-G10** Integration refresh/cancel controls wired on the live view.

### Bad cases (25)

1. **F12-S01** Overlay requested without transform → falls back / disabled.
2. **F12-S02** Missing live map → clear empty state.
3. **F12-S03** Missing golden in golden view → message.
4. **F12-S04** Corrupt editor payload — no crash.
5. **F12-S05** Overlay disabled without transform (card test).
6. **F12-S06** Drawing in live mode ignored (coupling F02-S22).
7. **F12-S07** Wrong entry id on the card.
8. **F12-S08** Extremely large map in canvas — performance bound.
9. **F12-S09** DPR ≠ 1 click mapping still correct (with F02).
10. **F12-S10** Rapid view toggles — no torn frame.
11. **F12-S11** Websocket error — error chrome, no fake success.
12. **F12-S12** `fetch_live: false` omits robot.
13. **F12-S13** History track must not replace the base map unexpectedly.
14. **F12-S14** Fusion preview is under Rooms, not the map viewbar.
15. **F12-S15** Mission view greys live/reference per F34.
16. **F12-S16** Colorblind-unfriendly collision — keep documented palette.
17. **F12-S17** Empty rooms list still renders maps.
18. **F12-S18** Transform identity still allows overlay.
19. **F12-S19** Nonce change clears overlay until rematch.
20. **F12-S20** Card refresh interval 0 / negative — validated.
21. **F12-S21** Multiple cards on one dashboard — independent state.
22. **F12-S22** Browser zoom — CSS coordinates remain correct.
23. **F12-S23** Offline brain — editor error.
24. **F12-S24** Diagnostics without secrets.
25. **F12-S25** Unload destroys listeners.

---

## F13 — Click-GoTo on the map

The **GoTo** button enables click mode: mouse click sets a target, the robot drives immediately; a new click retargets. If the target is not on the current live map, the integration plans via golden-floor **sections** and drives the prefix reachable on the live map. Planned sections/`last_nav_path_*` are drawn in **live, golden, and overlay**.

### Good cases (10)

1. **F13-G01** GoTo mode click starts navigation.
2. **F13-G02** Target on live floor uses live coordinates.
3. **F13-G03** Target only on golden uses section fallback.
4. **F13-G04** Second click retargets.
5. **F13-G05** Path visible while driving.
6. **F13-G06** Cancel ends GoTo mode drive.
7. **F13-G07** Ending GoTo mode returns to normal click-select.
8. **F13-G08** Path visible in live view.
9. **F13-G09** Path visible in golden view.
10. **F13-G10** Path visible in overlay view.

### Bad cases (25)

1. **F13-S01** Click with GoTo off selects a room, does not navigate.
2. **F13-S02** Click in a wall.
3. **F13-S03** Click in a no-go zone.
4. **F13-S04** No transform for golden-space click.
5. **F13-S05** Valetudo GoTo failure surfaced.
6. **F13-S06** GoTo off click selects room not nav.
7. **F13-S07** GoTo ends draw mode.
8. **F13-S08** Click during mission ownership — policy.
9. **F13-S09** Empty map.
10. **F13-S10** Brain down.
11. **F13-S11** Rapid clicks debounced/retargeted cleanly.
12. **F13-S12** Section fallback finds no prefix → error.
13. **F13-S13** Path drawing with missing path fields — graceful.
14. **F13-S14** Overlay without transform — GoTo still works in live.
15. **F13-S15** Entry unload.
16. **F13-S16** Wrong coordinate space bug — test guards.
17. **F13-S17** GoTo while cleaning.
18. **F13-S18** GoTo while scanning.
19. **F13-S19** Auth errors.
20. **F13-S20** Timeout.
21. **F13-S21** Card without canvas — no throw.
22. **F13-S22** Accessibility: button state reflected.
23. **F13-S23** History view does not steal GoTo clicks wrongly.
24. **F13-S24** Diagnostics without secrets.
25. **F13-S25** Mode flag resets on navigation end.

---

## F14 — Live rerouting on new obstacles

While a GoTo chain runs, the live map is read further. If new walls/obstacles appear (floor hole or wall on the remaining path), the integration replans the remaining route from the current robot pose to the goal — without cutting walls. If replanning fails, that is a normal error.

### Good cases (10)

1. **F14-G01** New wall on remaining path → replan succeeds.
2. **F14-G02** Floor hole on remaining path → replan.
3. **F14-G03** Replan keeps the same goal.
4. **F14-G04** No change on path → no spurious replan.
5. **F14-G05** After replan, path updates in the card.
6. **F14-G06** Multiple sequential obstacles → any number of reroutes until arrival (replan is normal; count is not an error).
7. **F14-G07** Several one-after-another obstacles → many reroutes until arrival.
8. **F14-G08** Room navigate and point navigate share the same reroute (`goal_cm` set).
9. **F14-G09** Cancel during reroute stops cleanly.
10. **F14-G10** Arrival after reroute still counts as success.

### Bad cases (25)

1. **F14-S01** Replan finds no path → fail.
2. **F14-S02** Map fetch fails during watch → fail/retry policy.
3. **F14-S03** Goal becomes unreachable.
4. **F14-S04** Transform lost mid-nav.
5. **F14-S05** Oscillating map noise does not infinite-replan (threshold/debounce).
6. **F14-S06** Replan exception surfaced.
7. **F14-S07** Entry unload.
8. **F14-S08** Robot error status.
9. **F14-S09** Auth errors.
10. **F14-S10** Empty floor after map glitch.
11. **F14-S11** Goal inside new wall.
12. **F14-S12** Path cutting walls after “replan” — forbidden (test).
13. **F14-S13** Concurrent rematch interaction.
14. **F14-S14** Reroute while paused — policy.
15. **F14-S15** Huge replans — performance bound.
16. **F14-S16** Missing robot pose — cannot replan.
17. **F14-S17** Dock return interrupts.
18. **F14-S18** Brain match flake mid-reroute.
19. **F14-S19** Invalid path payload.
20. **F14-S20** Double cancel.
21. **F14-S21** Clock / poll interval edge cases.
22. **F14-S22** Section-fallback interaction.
23. **F14-S23** Rolling-carrot interaction (F17).
24. **F14-S24** Diagnostics without secrets.
25. **F14-S25** After fail, no zombie nav task.

---

## F15 — Robot width / footprint

Route planning is not for an infinitely thin point but for the robot body. Walkable floor is eroded inward by the robot radius (default `DEFAULT_ROBOT_RADIUS_CM`, typically ~15 cm). A* runs on that cleared area so the body does not clip walls or tight gaps. `robot_radius_cm=0` disables footprint (geometry tests only).

### Good cases (10)

1. **F15-G01** Path keeps clearance ≈ radius from walls.
2. **F15-G02** Narrow corridor narrower than footprint → no path.
3. **F15-G03** Radius 0 matches point planning.
4. **F15-G04** Doorway wide enough remains passable.
5. **F15-G05** Erosion does not invent floor.
6. **F15-G06** Goal snapped to eroded floor when needed.
7. **F15-G07** Start pose in eroded-invalid cell handled.
8. **F15-G08** Diagonal gaps that a body cannot fit → blocked.
9. **F15-G09** Same goals with/without footprint differ when expected.
10. **F15-G10** Works with live+golden fusion routing (F31).

### Bad cases (25)

1. **F15-S01** Negative radius → validation.
2. **F15-S02** Huge radius → no path / clear fail.
3. **F15-S03** Empty floor.
4. **F15-S04** Only walls.
5. **F15-S05** Goal only reachable without footprint — fail with footprint on.
6. **F15-S06** Planner exception.
7. **F15-S07** Non-finite radius.
8. **F15-S08** Map size 0.
9. **F15-S09** Path still clips wall in bug regression tests.
10. **F15-S10** Performance on large maps.
11. **F15-S11** Radius change mid-nav — policy.
12. **F15-S12** Interaction with no-go zones.
13. **F15-S13** Interaction with waypoint spacing.
14. **F15-S14** Interaction with rolling carrot.
15. **F15-S15** Start==goal.
16. **F15-S16** Checkerboard floor noise.
17. **F15-S17** One-pixel corridors.
18. **F15-S18** Off-map start/goal.
19. **F15-S19** NaN map cells.
20. **F15-S20** Concurrent planners.
21. **F15-S21** Entry unload.
22. **F15-S22** Diagnostics.
23. **F15-S23** Only diagonal stepping stones → footprint planning fails.
24. **F15-S24** Asymmetric body not modeled — document circular assumption.
25. **F15-S25** Unit mismatch cm/px.

---

## F16 — Waypoint spacing and line simplification

GoTo chains must not be many tiny segments. The pixel route is simplified (near-colinear A* stairs removed), string-pulled to true corners, then densified to about `DEFAULT_GOTO_SPACING_CM` (120 cm) — but never denser than `DEFAULT_GOTO_MIN_SPACING_CM` (70 cm) when floor allows. Navigation also trims already reached head waypoints so after “reached target” the next sensible goal follows.

### Good cases (10)

1. **F16-G01** Long straight hallway → few waypoints, spacing ≥ min.
2. **F16-G02** Real corner kept by string-pull.
3. **F16-G03** Spacing ~120 cm where possible.
4. **F16-G04** Min spacing 70 cm enforced.
5. **F16-G05** Head waypoint trim after reach.
6. **F16-G06** Deterministic simplification.
7. **F16-G07** Works with footprint erosion.
8. **F16-G08** Works with section fallback paths.
9. **F16-G09** Short paths (< min) still valid with 1–2 points.
10. **F16-G10** Card path matches planner output.

### Bad cases (25)

1. **F16-S01** Empty path in.
2. **F16-S02** Single point path.
3. **F16-S03** Spacing config ≤ 0.
4. **F16-S04** Min spacing > spacing — validation/order.
5. **F16-S05** Path with duplicates.
6. **F16-S06** Path cutting walls after simplify — forbidden.
7. **F16-S07** Huge path performance.
8. **F16-S08** NaN points.
9. **F16-S09** Non-monotonic progress after trim bug.
10. **F16-S10** Interaction with reroute.
11. **F16-S11** Interaction with rolling carrot.
12. **F16-S12** Floating point jitter corners.
13. **F16-S13** Open space diagonal staircases simplified.
14. **F16-S14** Goal removed by over-aggressive trim — forbidden.
15. **F16-S15** Start removed wrongly — forbidden.
16. **F16-S16** Empty floor under densify.
17. **F16-S17** Config extremes.
18. **F16-S18** Concurrent simplify calls.
19. **F16-S19** Entry unload.
20. **F16-S20** Diagnostics.
21. **F16-S21** Path not in cm — unit bug.
22. **F16-S22** Self-overlapping loops.
23. **F16-S23** Very sharp U-turn kept.
24. **F16-S24** Map border clipping.
25. **F16-S25** Regression: minisegment spam returns.

---

## F17 — Rolling carrot / continuous route following

The integration still plans the desired path itself, but steers the robot with **one** far GoTo on the **current live map**. Intermediate GoTos must be **hard** at least `DEFAULT_ROLLING_MIN_LEAD_CM` (2 m) from the robot — shorter live-frontier points are **not** sent to Valetudo; navigation waits until the map grew enough, or keeps the current far target. Exception: the **true end goal** may be closer (final approach). When the robot nears the carrot (advance window), the next lookahead goal is pushed without a settle pause — but only if lead ≥ min-lead. Retarget needs at least `rolling_retarget_min_cm` movement (no 1 cm spam).

### Good cases (10)

1. **F17-G01** Far carrot issued on sufficient live coverage.
2. **F17-G02** Short frontier withheld until min-lead.
3. **F17-G03** Advance window pushes next carrot.
4. **F17-G04** Final goal may be closer than min-lead.
5. **F17-G05** Retarget respects min shift.
6. **F17-G06** Full live coverage → first GoTo aims far / to goal; arrival.
7. **F17-G07** Map grows while driving → retarget further ahead, several GoTos, arrival. Also under min-lead: if live coverage grows along the route, the held frontier GoTo is pushed forward. Drive route comes from `NavigationController.plan_route` (full fusion polyline in live).
8. **F17-G08** Cancel stops the carrot loop.
9. **F17-G09** Pause/resume interaction.
10. **F17-G10** Works with footprint + spacing.

### Bad cases (25)

1. **F17-S01** Empty live map.
2. **F17-S02** No path.
3. **F17-S03** Min-lead config ≤ 0.
4. **F17-S04** Spam retarget < min shift — suppressed.
5. **F17-S05** Valetudo GoTo fail.
6. **F17-S06** Map never grows — timeout/fail.
7. **F17-S07** Goal unreachable.
8. **F17-S08** Oscillation left/right — damped.
9. **F17-S09** Entry unload.
10. **F17-S10** Robot error.
11. **F17-S11** Arrival only at the real goal; intermediate idle continues the drive.
12. **F17-S12** Auth errors.
13. **F17-S13** Concurrent missions.
14. **F17-S14** Transform loss.
15. **F17-S15** Cancel during rolling → cancelled + stop. If the waiting job is aborted, the carrot loop dies too and sends stop.
16. **F17-S16** Pause forever — watchdog policy.
17. **F17-S17** Huge lookahead index bug.
18. **F17-S18** Path shorter than min-lead.
19. **F17-S19** Dock return.
20. **F17-S20** Reroute interaction.
21. **F17-S21** Door probe interaction (F46).
22. **F17-S22** Diagnostics.
23. **F17-S23** Non-finite poses.
24. **F17-S24** Double start.
25. **F17-S25** After success no leftover GoTo.

---

## F18 — Keep previous golden and revert

After a successful golden update exactly **one** older generation (map + rooms + nav path) stays stored. The user can revert to it. Revert is a **swap**: the current golden becomes the new previous so the revert itself can be undone. After revert the live transform is cleared until a new match.

### Good cases (10)

1. **F18-G01** Successful update stores previous.
2. **F18-G02** Revert restores previous map.
3. **F18-G03** Update→revert logic restores old rooms; displaced map remains as new previous.
4. **F18-G04** Second revert swaps again.
5. **F18-G05** Transform cleared after revert.
6. **F18-G06** Sensors reflect previous availability.
7. **F18-G07** Initial save without rooms: empty room list in snapshot allowed.
8. **F18-G08** Nav path included in snapshot when present.
9. **F18-G09** Service/UI revert entry points work.
10. **F18-G10** After revert, rematch works against restored golden.

### Bad cases (25)

1. **F18-S01** Revert with no previous → clear error.
2. **F18-S02** Corrupt snapshot → reject, keep current.
3. **F18-S03** Storage write fail on update — no previous clobber.
4. **F18-S04** Storage write fail on revert.
5. **F18-S05** Parallel update/revert.
6. **F18-S06** Missing rooms key in snapshot — migrate.
7. **F18-S07** Legacy zones-only snapshot loads rooms.
8. **F18-S08** Pack does not mutate caller rooms.
9. **F18-S09** Huge snapshot performance.
10. **F18-S10** Entry unload mid-revert.
11. **F18-S11** Auth irrelevant (local store) — still safe.
12. **F18-S12** Diagnostics redact nothing sensitive from maps beyond policy.
13. **F18-S13** Revert during navigation — cancel nav first/policy.
14. **F18-S14** Revert during clean.
15. **F18-S15** Several rooms in snapshot keep order.
16. **F18-S16** Empty previous after initial save only — unavailable sensor.
17. **F18-S17** Version field mismatch.
18. **F18-S18** Partial snapshot missing map layers.
19. **F18-S19** Double revert click.
20. **F18-S20** HA restart between update and revert — previous persists.
21. **F18-S21** Wrong entry id.
22. **F18-S22** Service selector types.
23. **F18-S23** Transform sensors after revert are empty/identity per policy.
24. **F18-S24** Card buttons disabled when no previous.
25. **F18-S25** No password/token in snapshot.

---
## F19 — Offset per robot and cleaning plans in the card

Each robot (asset) shows its own map offset: dx, dy, rotation dφ, plus the match. The card has a Missions tab: pick rooms, suction level, weekdays and time, start once now or only save. One-shot plans disappear after the run; history remains. Under each room the mission keeps the 50 cm zones internally. The card and the public mission list only show the rooms.

### Good cases (10)

1. **F19-G01** An asset with a transform shows dx, dy, dφ and match percent.
2. **F19-G02** Two assets yield two separate maps, not one shared offset.
3. **F19-G03** A missing transform shows dashes, not a made-up zero match.
4. **F19-G04** A plan with name, rooms and Mon–Fri 13:15 is saved and shown in the list.
5. **F19-G05** “Start once now” without weekdays sends `start_now: true`.
6. **F19-G06** A saved plan with weekdays sends `start_now: false` and the time only on the chosen days.
7. **F19-G07** The start button calls `start_mission` with the plan id.
8. **F19-G08** A running plan offers Cancel instead of Delete.
9. **F19-G09** History shows name, status and planned rooms; on partial/failure also OK/fail/blocked rooms and an error text.
10. **F19-G10** Suction level is only sent when the user picked one.

### Bad cases (25)

1. **F19-S01** A plan without a name is not sent; the error text stays visible.
2. **F19-S02** A plan without a room is not sent.
3. **F19-S03** Empty fleet and no transform: a hint instead of an empty table of zeros.
4. **F19-S04** `confidence: null` is not painted as 0%.
5. **F19-S05** An unknown room id in the list falls back to the id; no crash.
6. **F19-S06** `schedule: null` is described as “one-shot”.
7. **F19-S07** Running plan: the start button is disabled.
8. **F19-S08** Deleting a running plan goes through Cancel, not delete.
9. **F19-S09** A WebSocket error on save lands in the error text; the list is not cleared as if success.
10. **F19-S10** An empty suction level is not sent as `""` to the API.
11. **F19-S11** Only Saturday checked: the other days are `null`, not the time.
12. **F19-S12** No weekday and no start-now: `start_now: false`, the plan stays stored.
13. **F19-S13** Empty history: no crash; the section is omitted.
14. **F19-S14** `missions` missing from the payload: empty list, form still present.
15. **F19-S15** Positive dx gets a plus sign; negative does not get an extra one.
16. **F19-S16** dφ uses `theta_deg`, not radians.
17. **F19-S17** An asset without a title falls back to the vacuum entity.
18. **F19-S18** A second save clears the form name, not the already saved list.
19. **F19-S19** Cancel refreshes the overview from the response, not from an old cache.
20. **F19-S20** Unchecking a room removes the id from the draft.
21. **F19-S21** The draft survives a Chrome rebuild (name and rooms come from `_missionDraft`).
22. **F19-S22** An unknown mission status is shown as text, not swallowed.
23. **F19-S23** More than eight history entries: the card shows only the first eight.
24. **F19-S24** The fleet list wins over the single legacy `transform`.
25. **F19-S25** The Missions tab stays in the DOM even when another tab is visible.

### Coverage

| Catalog ID | Automated test |
|------------|----------------|
| F19-G01 / G03 / S03 / S04 / S15 / S16 / S24 | Card `_renderAssets` from `fleet` / `asset` / `transform` |
| F19-G04…G10 / S01 / S02 / S06…S14 / S17…S23 / S25 | Card `_renderMissions` |

---

## F20 — Select, insert, delete polygon points; edits survive refresh

In edit mode, a click near a vertex selects that point. A click near an edge inserts a point there. “Remove point” deletes the selected point as long as at least three remain. Unsaved points are not reset by the 5-second poll.

### Good cases (10)

1. **F20-G01** A click within grab distance selects the nearest vertex.
2. **F20-G02** A click on an edge yields `kind: edge` and the insert index after it.
3. **F20-G03** Insert sets `_unsavedRoomEdit` and the new index as the selection.
4. **F20-G04** Dragging a point marks the shape as unsaved.
5. **F20-G05** Delete with four points leaves three and does not change the original.
6. **F20-G06** A silent refresh with `_unsavedRoomEdit` keeps the local `rooms`.
7. **F20-G07** “Save room” sends the local polygon and clears the dirty flag.
8. **F20-G08** “Discard changes” reloads the server rooms.
9. **F20-G09** The selected point is drawn larger and in the golden color.
10. **F20-G10** Picking a room outside edit mode jumps to the Room tab.

### Bad cases (25)

1. **F20-S01** Click in the room center, far from every edge: no hit.
2. **F20-S02** `maxDist <= 0` or empty polygon: no hit.
3. **F20-S03** Delete with exactly three points returns `null`.
4. **F20-S04** Delete with index `-1` or past the end returns `null`.
5. **F20-S05** Delete without a selection is disabled on the button.
6. **F20-S06** An edit click outside point and edge does not change the room.
7. **F20-S07** Silent refresh in draw mode does not rebuild the bar (draft stays).
8. **F20-S08** Silent refresh during keyboard input does not rebuild the bar.
9. **F20-S09** Refresh without a dirty flag takes the server rooms.
10. **F20-S10** A GoTo click does not insert polygon points.
11. **F20-S11** Live view does not start point editing.
12. **F20-S12** The point draft in draw mode and the room polygon are separate lists.
13. **F20-S13** The insert point lies on the segment, not at the click beside the edge.
14. **F20-S14** A vertex wins over the edge when both are in range.
15. **F20-S15** After delete, the selection index stays within the new length.
16. **F20-S16** “Delete room” clears dirty flag and selection.
17. **F20-S17** Save reads `this._payload.rooms`, not an old copy from the button.
18. **F20-S18** Moved coordinates are rounded to whole centimeters.
19. **F20-S19** `removePolygonVertex` returns a new array.
20. **F20-S20** A two-point polygon has no useful insert hit under normal distance only when `length < 2` — length 2 may still hit an edge.
21. **F20-S21** No golden: edit clicks are aborted first.
22. **F20-S22** Double-click in edit does not close a new polygon.
23. **F20-S23** Switching to live ends draw/edit only via view logic, not mid-drag without a view change.
24. **F20-S24** The “at least 3 points” error appears; the point stays.
25. **F20-S25** Discard after a failed refresh leaves the error text and does not silently clear local points as success.

### Coverage

| Catalog ID | Automated test |
|------------|----------------|
| F20-G01 / G02 / G05 / S01…S04 / S13 / S14 / S19 | `frontend/tests/unit/polygon-edit.test.js` |
| F20-G03 / G04 / G06…G10 / S05…S12 / S15…S18 / S20…S25 | Card: edit handlers, `_refresh`, draw logic |

---

## F24 — Room zone heuristic (live frame, generous overshoot, forbids)

A room is split, in the assigned robot’s coordinate system, into as few axis-aligned rectangles as practical. Edge ≥ 80 cm. Overshoot may grow up to **5 m** as long as foreign rooms (unselected or assigned to another robot) are crossed by at most **50 cm** and no-go rooms by at most **10 cm**. Soft overlap between own zones at most ~50 cm (hard cap on the smaller intersection axis). No exact solver. The mission stores live rectangles; `to_public()` does not show them. Debug overlay on the card.

### Good cases (10)

1. **F24-G01** Rectangle 200×160 cm, identity: exactly one live rectangle, edges ≥ 80 cm.
2. **F24-G02** L-shape with legs ≥ 80 cm: two rectangles (or fewer if 5 m expand helps), edges ≥ 80; interior largely covered (`uncovered_cells` small / 0 when navigable).
3. **F24-G03** Narrow 40 cm strip: one rectangle with edge ≥ 80 cm thanks to expand into free space (≤ 5 m).
4. **F24-G04** The same input twice yields the same rectangle list (deterministic).
5. **F24-G05** Transform with shift and 90° rotation: rectangles are axis-aligned in the live system.
6. **F24-G06** Mission `to_public()` contains no `rect_cm` / no `room_details`.
7. **F24-G07** A mission run stores `frame: "live"` and sends live rectangles without a second `rect_golden_to_live` conversion.
8. **F24-G08** Preview WS returns live rectangles and golden overlay hulls for a room.
9. **F24-G09** Dashboard switch `input_boolean.robotssecondbrain_zonen_debug` off: no zone overlay drawing.
10. **F24-G10** Switch on + room selected: overlay rectangles with numbers on golden/overlay.

### Bad cases (25)

1. **F24-S01** No rectangle has an edge under 80 cm.
2. **F24-S02** No expand cell lies farther than 5 m from the target shape.
3. **F24-S03** Expand into a foreign room deeper than 50 cm is not allowed.
4. **F24-S04** Empty / invalid polygon (< 3 points): error or empty list, no crash.
5. **F24-S05** Without a transform: mission samples only after match; preview reports the missing transform clearly.
6. **F24-S06** Old golden zones (`frame` missing/`golden`) are still converted once; live zones are not converted again.
7. **F24-S07** `build_room_details` no longer builds 50 cm golden grid boxes.
8. **F24-S08** Own-zone soft overlap with soft extent > ~50 cm (smaller axis of the intersection AABB, measured in the room AABB ± soft margin) is rejected in the greedy step — not only penalized; free-space wings outside the room do not inflate the cap. After max expand, a soft-bounded regrowth from uncovered interior cells fills leftover strips in the room.
9. **F24-S09** Truly uncoverable interior cells (core < 80 cm / soft cap / forbid) raise `uncovered_cells` and do not break the mission — greedy hunger only from max expand does not count as “uncoverable”.
10. **F24-S10** `cell_cm <= 0` or `min_edge_cm <= 0`: ValueError.
11. **F24-S11** `max_expand_cm` larger than 500 is capped at 500.
12. **F24-S12** Preview without a room name / unknown room: error, no invented zones.
13. **F24-S13** Debug overlay does not appear on the Missions tab or in history.
14. **F24-S14** Live view of the card does not draw a golden zone overlay (only golden/overlay frame).
15. **F24-S15** Silent refresh does not silently clear enabled debug zones without a reload.
16. **F24-S16** Merge does not create a rectangle with edge < 80 cm.
17. **F24-S17** Merge does not create expand > 5 m or a foreign-room cut > 50 cm.
18. **F24-S18** Identity transform does not change coordinates by a double rotation.
19. **F24-S19** Polygon far outside the grid: finite candidate set, no hang.
20. **F24-S20** Mission room without a polygon on the asset: zone stays empty / room does not block the others.
21. **F24-S21** `optimize_room_zones` does not attach golden coordinates to live rectangles.
22. **F24-S22** Soft overlap ~50 cm may save a zone (smaller count wins).
23. **F24-S23** The public mission list still shows only room names, not zone numbers.
24. **F24-S24** Debug switch defaults to off after card config.
25. **F24-S25** Preview response contains no mission ids and starts no cleaning.

### Coverage

| Catalog ID | Automated test |
|------------|----------------|
| F24-G01…G05 / G08 / S01…S04 / S08…S11 / S16…S19 / S21 / S22 | `tests/test_zone_optimizer.py` |
| F24-S08 (soft-overlap hard cap + leftover fill) | `tests/test_zone_optimizer.py::test_f24_s08_own_zone_soft_overlap_hard_cap` |
| F24-G02 / S08 (leftover strips in room) | `tests/test_zone_optimizer.py::test_f24_g02_waist_gap_gets_extra_zone` |
| F24 synthetic wet room | `tests/fixtures/zone_optimizer/wet_room_synthetic.json` ← `tests/test_zone_optimizer.py::test_f24_synthetic_wet_room_fixture` |
| F24-G06 / G07 / S05…S07 / S20 / S23 | `tests/test_zone_sampling.py` / mission wiring |
| F24-G09 / G10 / S12…S15 / S24 / S25 | Card + `preview_room_zones` WS |

---

## F25 — No-go rooms (rooms that must not be cleaned)

Rooms can be marked as no-go (for example shower, stairs). They appear on the map, are not chosen as clean targets, limit the zone optimizer to at most **10 cm** cut, and are punched out of **GoTo path planning** (no waypoint on the stairs).

### Good cases (10)

1. **F25-G01** A room with `forbidden: true` is saved and returned in the editor payload.
2. **F25-G02** A no-go room is drawn with a red-white diagonal hatch, not the normal room color.
3. **F25-G03** The “No-go” switch in edit mode sets the flag and saves it **immediately** via `upsert_room` (not only via “Save room”); after reload `forbidden: true` remains.
4. **F25-G04** The optimizer cuts a no-go room by at most 10 cm (cells deeper than 10 cm are not `allowed`).
5. **F25-G05** Free expand up to 5 m stays possible as long as no no-go/foreign-room limit is broken.
6. **F25-G06** Mission room list / checkboxes do not list no-go rooms as clean targets.
7. **F25-G07** `build_room_details` skips no-go rooms in `room_ids`.
8. **F25-G08** Preview uses all map no-go rooms as `forbidden_polygons`; GoTo planning punches the same polygons out of the floor.
9. **F25-G09** Renaming a no-go room keeps `forbidden: true`.
10. **F25-G10** Debug overlay still shows only clean zones, not the no-go area as a zone number.

### Bad cases (25)

1. **F25-S01** An expand cell with no-go intrusion > 10 cm is discarded.
2. **F25-S02** Foreign-room intrusion > 50 cm is discarded.
3. **F25-S03** A no-go room without the flag (`forbidden` missing) counts as a normal room.
4. **F25-S04** `forbidden: false` saves and loads as not forbidden.
5. **F25-S05** Navigate/clean does not start a mission from no-go rooms only; GoTo/fusion path places no waypoints in no-go rooms and draws no chord through no-go areas (full fused golden path in live coordinates).
6. **F25-S06** A no-go room in a mission’s `room_ids` is skipped when building details.
7. **F25-S07** Peer rooms of the same robot in the same mission do not count as the foreign-room 50 cm limit.
8. **F25-S08** Another robot’s slice: those rooms count as foreign.
9. **F25-S09** Empty no-go polygons are ignored; no crash.
10. **F25-S10** `forbidden_overlap_cm` > 10 is capped at 10.
11. **F25-S11** `foreign_overlap_cm` > 50 is capped at 50.
12. **F25-S12** The card Missions tab does not offer a no-go room as a room checkbox.
13. **F25-S13** Save / checkbox toggle sends `forbidden` explicitly; the checkmark must not write to a stale room reference after silent refresh (lookup by name); “Rename” must not silently drop a locally set no-go flag; legacy without the field loads as false.
14. **F25-S14** A no-go room does not appear in a run’s `cleaned_room_ids`.
15. **F25-S15** Duplicate no-go room names are treated like normal rooms (upsert).
16. **F25-S16** Transform rotates no-go polygons into the live system for the optimizer.
17. **F25-S17** Without no-go rooms the optimizer only follows expand/foreign-room rules.
18. **F25-S18** The debug switch does not draw no-go rooms as yellow zone rectangles.
19. **F25-S19** `max_expand_cm <= 0`: ValueError.
20. **F25-S20** A very large no-go room fully blocks expand inside it (>10 cm).
21. **F25-S21** Public mission contains no zone detail for forbids.
22. **F25-S22** Room fill for forbids does not use the same color as normal rooms; without hatch fallback at least the red no-go color remains, never a mid-tone from `rooms[]`.
23. **F25-S23** Preview of an unknown room: error as before.
24. **F25-S24** Legacy storage without `forbidden` loads as `false`.
25. **F25-S25** Merge respects the no-go and foreign-room mask.

### Coverage

| Catalog ID | Automated test |
|------------|----------------|
| F25-G01 / G04 / G05 / G07 / G08 (punch) / G09 / S01…S05 (nav) / S07 / S09…S11 / S16 / S17 / S19 / S20 / S24 / S25 | `tests/test_zone_optimizer.py` / `tests/test_rooms_forbidden.py` |
| F25-G02 / G03 / G06 / G08 (preview) / G10 / S05 (mission) / S06 / S12…S15 / S18 / S21…S23 | Card + mission + preview WS |
| F25-G02 / S22 (hatch) | `frontend/tests/unit/card-helpers.test.js` |

---

## F26 — GPU scan-match (library in the brain; HTTP only for benches)

Live↔golden matching runs **in the Docker brain** via the `gpu_match_service/` library (CUDA in the normal case; CPU intentionally slow). Home Assistant only calls the brain (`POST /v1/compute/match` / `ingest_live`), not a separate match service. The integration has no matcher. Heavy bench/catalog cases may optionally use `RSB_MATCH_URL` against a local HTTP smoke server (otherwise skip) — that is not a product deploy.

### Good cases (10)

1. **F26-G01** `POST /v1/match` with golden=live → dx/dy≈0, high confidence, `backend=cuda`.
2. **F26-G02** A pure translation of the live walls is detected as dx/dy.
3. **F26-G03** Wall alignment (±90°) and a small deviation around the cardinal are found (not only ±10° around 0).
4. **F26-G04** Response includes metadata: `candidates_evaluated`, `elapsed_ms`, `device`, `forward_overlap`, `backward_overlap`.
5. **F26-G05** Async job: `POST /v1/jobs` → `job_id`; `GET /v1/jobs/{id}` becomes `done` with transform.
6. **F26-G06** HA `async_match` uses the GPU URL and updates transform/confidence without blocking the event loop.
7. **F26-G07** Scan run (F11) rematches via the same GPU client (await), not synchronously in the card poll thread.
8. **F26-G08** `GET /health` reports GPU name and `cuda_ok=true`.
9. **F26-G09** Several jobs in a row: GPU context stays stable, results correct.
10. **F26-G10** Configurable search windows/theta steps are respected by the service.

### Bad cases (25)

1. **F26-S01** Empty wall lists → clear 4xx/error, no crash.
2. **F26-S02** pixelSize golden ≠ live → validation error.
3. **F26-S03** Brain unreachable → integration not ready / match error. No `match_maps` in the HA process.
4. **F26-S04** Job timeout → job status `failed` / HA aborts await with error (no hang).
5. **F26-S05** Unknown `job_id` → 404.
6. **F26-S06** Broken JSON body → 400.
7. **F26-S07** CUDA init failed → `backend=cpu` fallback in the service or 503 with a clear message.
8. **F26-S08** Extremely large candidate count → clamped / timeout, no VM OOM crash.
9. **F26-S09** Parallel second match while a job runs → queued/serialized (one GPU); HA `_match_lock` does not start a second match before the first finishes, but waits at most `MATCH_LOCK_WAIT_S`.
10. **F26-S10** HA without brain URL/token → integration does not start. Match only via the brain.
11. **F26-S11** Match HTTP unreachable → addon match, no matcher in HA.
12. **F26-S12** Job cancelled / server stop mid-run → clean error status.
13. **F26-S13** Occupancy grid too large → bbox clamp / error instead of memory excess.
14. **F26-S14** Negative search window / step → validation.
15. **F26-S15** Theta step ≤ 0 → validation.
16. **F26-S16** Confidence metadata is not missing on the success path.
17. **F26-S17** Tiny live map → low confidence (min forward/backward), no fake ~50%.
18. **F26-S18** Match service port does not collide with other local services of the operator.
19. **F26-S19** systemd restart of the match service leaves `:8080` motion untouched.
20. **F26-S20** Invalid anchor coordinates → bbox fallback / documented error.
21. **F26-S21** Wrong HTTP method (GET on `/v1/match`) → 405.
22. **F26-S22** Response schema break (missing dx) → HA discards the brain result and reports the error.
23. **F26-S23** Very long request body → limit / 413.
24. **F26-S24** Brain down → integration does not load / match fails. Card without brain is not usable in production.
25. **F26-S25** Concurrent card poll does not trigger a GPU match (editor auto-rematch stays off).

### Coverage

| Catalog ID | Automated test |
|------------|----------------|
| F26-G… / S… (service logic, client fallback) | `tests/katalog/f26_gpu_match.py` / `tests/test_gpu_match_client.py` |
| F26-G08 / smoke | manual against `$RSB_MATCH_URL` |

---

## F27 — GPU particle-filter match (wall alignment)

Extended scan-match on the GPU service: N≈800 particles (production default, likelihood σ=1.0 in HA defaults), `(dx, dy, φ)` on the golden map, scored in parallel (CUDA). Unchanged elite poses keep their score (live/golden data do not change during the run) — only newly seeded or overwritten anchors are rescored. Keep elite 25%, resample the rest near the winner. Tight duplicates (Δxy < 5 cm and Δφ < 0.3°) drop the worse particle. Population shrinks adaptively toward 50 when elites are spatially tight and score-strong. **Init:** φ heavily piled on **0° / 90° / 180° / 270°** (Valetudo wall alignment), only thinly uniform. HA serializes matches (`_match_lock`) and aborts waiters/jobs (`MATCH_LOCK_WAIT_S` / `GPU_PARTICLE_TIMEOUT_S`). Live matching is decided by the brain (`ingest_live` / `compute("match")`); no local CPU fallback in HA.

### Good cases (10)

1. **F27-G01** Identity golden=live → best particle near 0/0/0°, high confidence, `backend=cpu` in the unit run.
2. **F27-G02** Pure translation is found (dx/dy).
3. **F27-G03** Live rotated 90° (L-shape) → φ≈90°, usable confidence.
4. **F27-G04** Response contains `rounds`, `n_final`, `history` with best transform per round; `rounds == len(history)`; history entries from round 2 report `scored_cached` > 0.
5. **F27-G05** Start N=200, end `n_final` ≤ `n_min`=50; history `n` monotonically non-increasing.
6. **F27-G06** Init histogram ≥70% near cardinals; slots 0..3 = exact charger anchors.
7. **F27-G07** Merge: Δxy < 5 cm and Δφ < 0.3° → only the better remains; the removed one stays out.
8. **F27-G08** Async job `JobStore` with `mode=particle` returns `done` + transform + history.
9. **F27-G09** HA client non-blocking: `async_match_via_gpu(..., mode=particle)` → transform; without GPU locally `match_maps`.
10. **F27-G10** With `refine=False`: final transform = last history round (argmax of the population).

### Bad cases (25)

1. **F27-S01** `n_particles` ≤ 0 → validation.
2. **F27-S02** `n_min` > `n_particles` or `n_min` ≤ 0 → validation.
3. **F27-S03** `elite_fraction` ≤ 0 or > 1 → error.
4. **F27-S04** Empty golden or live walls → error.
5. **F27-S05** pixelSize mismatch → error.
6. **F27-S06** `max_rounds` ≤ 0 → error.
7. **F27-S07** Negative merge thresholds (xy or φ) → error.
8. **F27-S08** `force_cpu=True` → `backend=cpu`, finite confidence, no hang.
9. **F27-S09** Occupancy grid too large → error.
10. **F27-S10** Two parallel particle jobs on the same `JobStore` → both `done` (worker lock).
11. **F27-S11** Job stays `running` → client `TimeoutError`.
12. **F27-S12** Unknown job_id → HTTP 404.
13. **F27-S13** Body not an object → ValueError.
14. **F27-S14** `cardinal_bias` outside [0,1] → error.
15. **F27-S15** Tiny live map → low confidence; confidence ≤ min(forward, backward).
16. **F27-S16** History is not missing on the success path; length = rounds.
17. **F27-S17** `n` in history monotonically falling; `n_final` < `n_initial`.
18. **F27-S18** Resample with empty elite → re-init; tight window + shift → structured response.
19. **F27-S19** Extreme search window → no crash; `n_final` in [n_min, n_particles].
20. **F27-S20** GET `/v1/particle_match` → HTTP 405.
21. **F27-S21** Schema without/`dx_cm` broken → client rejects.
22. **F27-S22** Body > `MAX_BODY_BYTES` → HTTP 400.
23. **F27-S23** GPU host gone (`ClientError`) → error at the client. The CPU matcher stays usable in the addon package (`rsb_core.brain.matcher`), not in the HA process.
24. **F27-S24** `cardinal_bias=0` → no cardinal pile-up; bias=1 + noise=0 → exact cardinal.
25. **F27-S25** `EDITOR_AUTO_REMATCH` default off; default mode `particle`; production defaults N=800 / σ=1.0 / likelihood; confidence live→golden (+ floor), without hard visibility zeroing. Live matching is decided by the brain (`ingest_live` / `compute("match")`); no local CPU fallback in HA; `_match_lock` + timeouts; multi-dock anchors / translation grid.

### Coverage

| Catalog ID | Automated test |
|------------|----------------|
| F27-G… / S… | `tests/katalog/f27_particle_filter.py` |
| F27-G08 smoke | manual against `$RSB_MATCH_URL` |
| Extra unit | `tests/test_particle_filter.py` |

---

## F28 — Particle-filter internals (shrink, anchors, multi-φ)

Deepens F27: seed determinism, 180°/270°, translation+rotation, `_n_target` ratchet, elite resample, angle-wrap merge, dispatch `mode=pf|particles|grid`.

### Good cases (10)

1. **F28-G01** Same `seed` → identical transform on the CPU path.
2. **F28-G02** Live 180° (L-shape) → φ≈180°, usable confidence.
3. **F28-G03** Live 270°/−90° → angle found.
4. **F28-G04** Translation + 90° together → φ≈90° and noticeable |dx|+|dy|.
5. **F28-G05** `_n_target` ratchets ≤ 0.8·N and ≥ `n_min`; tight elite → `n_min`.
6. **F28-G06** High `elite_mean` shrinks more/equal than a low score at the same spread.
7. **F28-G07** Init slots 0..3 = charger anchors for all four cardinal angles.
8. **F28-G08** `_resample_near` keeps elite heads (with a valid score cache) and re-injects cardinal anchors at the end (score invalid/NaN there → must be rescored).
9. **F28-G09** History `n` monotonic; `init_cardinal_fraction` ≥ 0.7; `n_final` ≤ last history `n`; from round 2 `scored_new` < `n` (elite scores reused, map unchanged).
10. **F28-G10** `refine=True` does not worsen confidence much versus `refine=False`.

### Bad cases (25)

1. **F28-S01** Missing/`pixel_size` ≤ 0 → error.
2. **F28-S02** `search_window_cm` < 0 → error.
3. **F28-S03** Negative `elite_fraction` → error.
4. **F28-S04** `_sample_theta_deg` with bias > 1 → error.
5. **F28-S05** `run_match` aliases `pf` / `particles` → particle mode.
6. **F28-S06** Merge across angle wrap (359° vs 1°) → one particle remains.
7. **F28-S07** Merge at Δφ=90° → both remain.
8. **F28-S08** `_elite_stats` on empty elite → zero spread.
9. **F28-S09** `_n_target` at floor `n_min` stays there.
10. **F28-S10** `n_particles == n_min` → stable, no shrink under floor.
11. **F28-S11** `max_rounds=1` → exactly one history row.
12. **F28-S12** Different seeds → finite confidences (anchors may dominate).
13. **F28-S13** Negative `n_particles` → error.
14. **F28-S14** `elite_fraction=1` → valid; population still shrinks via ratchet.
15. **F28-S15** Merge thresholds ≈0 → only exact duplicates drop; 1 cm offset stays.
16. **F28-S16** `candidates_evaluated` = sum of history `scored_new` (elite cache); ≤ sum of `n`, ≥ `n_initial`.
17. **F28-S17** Body without wall keys → empty error.
18. **F28-S18** N=4 (= four anchors) → usable confidence on identity.
19. **F28-S19** Single-particle elite → spread 0.
20. **F28-S20** `_angle_diff_deg` wrap 179/−179 and 0/360.
21. **F28-S21** `search_window_cm=0` → cluster at the anchor; identity still matchable.
22. **F28-S22** No cardinal bias + small window on 90° live → confidence in [0,1], no crash.
23. **F28-S23** `mode=grid` via `run_match` → no particle `history`/`rounds`.
24. **F28-S24** `cardinal_bias=1`, `noise=0` → exact cardinal angle.
25. **F28-S25** Confidence in [0,1]; `elapsed_ms` ≥ 0.

### Coverage

| Catalog ID | Automated test |
|------------|----------------|
| F28-G… / S… | `tests/katalog/f28_particle_filter_deep.py` |
| Extra unit | `tests/test_particle_filter.py` |

---

## F29 — Ground-truth scorer (real golden/live/transform)

Fixture `full_map` (synthetic or private) = golden map, live map and the transform approved as **correct** (≈90°). Hard hit rate and likelihood field (σ sweep on test service `:8091`) are compared against it. Script: `scripts/benchmark_scorers.py`.

### Good cases (10)

1. **F29-G01** Fixture loads; enough walls; pixelSize 5; θ near 90°.
2. **F29-G02** Known hard confidence of the GT pose (~0.2–0.5); LF score finite.
3. **F29-G03** LF score at GT > score at +2 m offset.
4. **F29-G04** Prod `:8090` hard/particle finds GT (±30 cm / ±2°).
5. **F29-G05** Prod hard/grid finds GT.
6. **F29-G06** Test `:8091` LF particle σ=0.75 finds GT.
7. **F29-G07** Test LF particle σ=0.5 finds GT.
8. **F29-G08** Test LF particle σ=1.5 finds GT.
9. **F29-G09** Benchmark script `--help` ok.
10. **F29-G10** Local LF@GT ≥ hard confidence (tolerance).

### Bad cases (25)

1. **F29-S01** Missing fixture file → error.
2. **F29-S02** Invalid golden pixelSize would be rejected (smoke: >0).
3. **F29-S03** Live without walls would abort match (smoke: walls present).
4. **F29-S04** Transform not finite.
5. **F29-S05** θ outside ±π.
6. **F29-S06** Empty golden walls → GPU error.
7. **F29-S07** Empty live walls → GPU error.
8. **F29-S08** σ≤0 → error.
9. **F29-S09** θ=0 with otherwise GT translation scores worse.
10. **F29-S10** Identity far from GT translation.
11. **F29-S11** Wall counts golden/live (documentation).
12. **F29-S12** pixelSize mismatch → GPU error.
13. **F29-S13** Negative search window → ValueError.
14. **F29-S14** Negative σ → ValueError.
15. **F29-S15** Unknown score_mode → hard.
16. **F29-S16** Alias `lf` → likelihood.
17. **F29-S17** Large σ builds the field.
18. **F29-S18** Small σ peaks on wall pixels.
19. **F29-S19** GT θ near a cardinal.
20. **F29-S20** Fixture directory exists.
21. **F29-S21** Charger golden≠live.
22. **F29-S22** Health shows score_mode hard/likelihood.
23. **F29-S23** Empty map → bbox error.
24. **F29-S24** n_particles=0 → ValueError.
25. **F29-S25** README describes the fixture.

### Coverage

| Catalog ID | Test |
|------------|------|
| F29-G… / S… | `tests/katalog/f29_scorer_gt.py` |
| Bench run | `scripts/benchmark_scorers.py` → fixture `last_bench.json` |

---
## F30 — Partial-scan ground truths (five-fixture matcher)

Five synthetic fixtures on the configured test match service:

| Fixture | θ (approx.) | Dock live? | Tolerance |
|---------|-------------|------------|-----------|
| `room_a_partial` | −91° | no | ±25 cm / ±2°, conf≥0.70 |
| `full_map` | +90° | yes | ±30 cm / ±2°, conf≥0.70 |
| `hall_partial` | +165° | no | ±70 cm / ±8°, conf≥0.55 |
| `room_b_absent` | −179° | yes | ±30 cm / ±2°, conf≥0.70 |
| `room_b_partial` | −90.5° | no | ±40 cm / ±5°, conf≥0.55 |

Script: `scripts/bench_bedroom_partial.py` (checks all five).

### Good cases (10)

1. **F30-G01** Fixture loads; overlay/README present; θ near −91°.
2. **F30-G02** Blended score(GT) ≥ 0.70 at σ=1.
3. **F30-G03** Score(GT) ≥ score(GT+2 m) + 0.20.
4. **F30-G04** Test match service particle seed=1 finds room_a GT (±25 cm / ±2°, conf≥0.70).
5. **F30-G05** seed=7 likewise.
6. **F30-G06** Legacy `full_map` (±30 cm / ±2°) and room_b_absent (~−179°, ±30 cm / ±2°, conf≥0.70) recoverable.
7. **F30-G07** Local CPU particle smoke returns a finite transform.
8. **F30-G08** Payload contains `golden_floor`, `live_floor`, `live_robot_cm`; room_b_absent and room_b_partial overlay/README present; room_b_partial GT θ≈−90.5°.
9. **F30-G09** Bench script exists; checks room_a, full_map, hall, room_b_absent and room_b_partial.
10. **F30-G10** hall_partial (~165°) on the test match service without live dock (±70 cm / ±8°, conf≥0.55); no wrong quarter-turn.

### Bad cases (25)

1. **F30-S01** Missing file does not exist.
2. **F30-S02** pixelSize > 0.
3. **F30-S03** Live walls present.
4. **F30-S04** Transform finite.
5. **F30-S05** θ in ±π.
6. **F30-S06** Empty golden walls → error.
7. **F30-S07** Empty live walls → error.
8. **F30-S08** σ=0 → error.
9. **F30-S09** θ=0 scores worse than GT.
10. **F30-S10** Identity worse than GT.
11. **F30-S11** Golden has more walls than live.
12. **F30-S12** pixelSize mismatch → error.
13. **F30-S13** Negative search window → error.
14. **F30-S14** Negative lattice step → error.
15. **F30-S15** +90° at GT translation scores worse.
16. **F30-S16** Alias `lf` → likelihood.
17. **F30-S17** Large σ builds field / score finite.
18. **F30-S18** Small σ peaks finite.
19. **F30-S19** GT θ near cardinal −90°/270°.
20. **F30-S20** All five fixture directories including overlays exist.
21. **F30-S21** Golden has dock, live does not (room_a, hall, room_b_partial).
22. **F30-S22** Test health ok.
23. **F30-S23** Empty map → bbox error.
24. **F30-S24** n_particles=0 → error.
25. **F30-S25** READMEs name the synthetic angles: hall ≈165°, room_b_absent ≈−179°, room_b_partial ≈−90.5°.

### Coverage

| Catalog ID | Test |
|------------|------|
| F30-G… / S… | `tests/katalog/f30_bedroom_partial.py` |
| Bench run | `scripts/bench_bedroom_partial.py` → fixture `last_bench.json` |

---

## F31 — Live+golden map fusion (routing + golden update)

The same occupancy fusion applies to **navigation** (golden frame) and **golden update** (live frame): live walls are **added** to the base; measured live free space **clears** occupied cells. GoTo plans on the fusion map and shortens to the live-reachable prefix. Golden update commits the fusion (after optional clutter prune) as the new golden.

### Good cases (10)

1. **F31-G01** `fuse_maps_for_routing` returns floor and wall layers.
2. **F31-G02** A live wall cell appears after fusion as a wall in golden coordinates.
3. **F31-G03** Live floor over a golden wall removes the wall cell (free space wins).
4. **F31-G04** Live floor fills missing golden floor.
5. **F31-G05** Path on fusion avoids a live obstacle that golden does not know.
6. **F31-G06** Path on fusion uses a former golden wall cleared by live; a target room without live floor (partial scan, e.g. room_b) stays reachable via golden floor in the fusion — planning `fused_sections`, approach goal near the entrance on fused floor (`goal_approach_live`), full fused path around no-go rooms; no abort for missing live floor inside the room polygon.
7. **F31-G07** `plan_point_goto_sections` with golden+transform uses strategy `fused_sections`. The production entry is exclusively `NavigationController.plan_route` (dock, room, click-GoTo, scan, replan) — coordinator/scan no longer call the fusion algo directly.
8. **F31-G08** The live prefix of the fusion route lies only on live floor.
9. **F31-G09** `fuse_maps_for_golden_update` / rollover writes fusion into the live frame (floor∪, walls fused); meta `fused_for_golden_update`.
10. **F31-G10** Without golden/transform, live-only planning remains possible; first golden save stays a live copy.

### Bad cases (25)

1. **F31-S01** Golden without floor → fusion/planning error.
2. **F31-S02** Live without floor → fusion/planning error.
3. **F31-S03** Transform `None` on routing fusion → live-only or error.
4. **F31-S04** Empty live walls → fusion keeps base walls.
5. **F31-S05** Empty live floor → no free-space subtraction (update/routing).
6. **F31-S06** Live wall and live floor same cell → floor wins (subtraction after add).
7. **F31-S07** Pixel size 0 → ValueError.
8. **F31-S08** Start not near fused clear → ValueError/NoPath.
9. **F31-S09** Goal not near fused clear → ValueError/NoPath.
10. **F31-S10** Fusion blocks the whole corridor → NoPathError.
11. **F31-S11** Live prefix empty (goal only on golden) → NoPathError frontier.
12. **F31-S12** Forbidden punch removes fused floor in a no-go zone.
13. **F31-S13** Reroute without golden context falls back to live.
14. **F31-S14** Identity transform: live wall at same pose = golden wall add.
15. **F31-S15** Update fusion: old golden wall without live floor stays a wall in the live frame.
16. **F31-S16** Fusion does not mutate original maps (copy).
17. **F31-S17** Update without floor in live → abort/error.
18. **F31-S18** Goal in a no-go zone after fusion still rejected (coordinator).
19. **F31-S19** `plan_point_goto_sections` without golden → `direct_live`.
20. **F31-S20** Extremely large live map: fusion terminates (no hang).
21. **F31-S21** Duplicate live wall pixels → set dedup.
22. **F31-S22** Footprint radius applies on fused clear.
23. **F31-S23** Negative robot_radius → ValueError.
24. **F31-S24** Strategy string documents fusion (`fused_sections`).
25. **F31-S25** Catalog 10+25 and coverage linked; rollover tests cover update fusion.

### Coverage

| Catalog ID | Test |
|------------|------|
| F31-G01…G08 / G10 / S01…S14 / S16 / S19…S24 | `tests/katalog/f31_map_fusion_routing.py` (G06 includes `room_b_absent`) |
| F31-G09 / S15 / S17 / S25 (update share) | `tests/test_golden_update.py` / `f31_map_fusion_routing.py` |
| F06-G09 (partial without live floor) | `tests/katalog/f06_nav_zone.py` |

---

## F32 — Golden-update preview (fusion preview + save/restore under Rooms)

Under **Rooms** the card shows the buttons **Fusion** (map-update preview), **Save/update reference map** and **Reset reference map**. **Fusion** switches to the real fusion map (`golden_update`: live walls added, live free space clears golden occupancy). Under the map the view buttons stay uniform **Live / Reference map / Overlay** — overlay is only stacked walls, not the fusion map.

### Good cases (10)

1. **F32-G01** With golden+live+transform, `get_editor` returns a `golden_update` view model (floor/wall runs, bbox).
2. **F32-G02** “Fusion” (update preview) is selectable under Rooms when `golden_update` or first save (live without golden) is possible.
3. **F32-G03** In fusion view the fusion map is drawn (not only overlay walls).
4. **F32-G04** “Save/update reference map” is visible under Rooms and saves/updates.
5. **F32-G05** “Reset reference map” is visible under Rooms and only enabled when `has_previous_golden`.
6. **F32-G06** After save the view switches to golden; `has_golden` stays/becomes true.
7. **F32-G07** Without golden, with live: fusion shows live as the first-save candidate.
8. **F32-G08** Hint text in fusion view explains update / save.
9. **F32-G09** Viewbar Live/Reference/Overlay and map toolbar contain no save/restore/fusion buttons; those live only under Rooms.
10. **F32-G10** Rooms stay visible in fusion view (golden-cm on the fusion preview).

### Bad cases (25)

1. **F32-S01** Without live and without golden → update tab disabled/missing.
2. **F32-S02** Golden without live/transform → no `golden_update` or error field; tab disabled or hint.
3. **F32-S03** Fusion fails → `golden_update_error`, no card crash.
4. **F32-S04** Save with invalid keep_rooms → error (existing F01); UI shows error.
5. **F32-S05** Revert without previous → button disabled.
6. **F32-S06** Drawing in the update tab does not start (or switches to golden).
7. **F32-S07** GoTo in the update tab optional off / not a primary action.
8. **F32-S08** Poll/refresh keeps the update tab when data is still there.
9. **F32-S09** pixelSize mismatch → no corrupt view model.
10. **F32-S10** Empty floor after fusion → view model missing or error.
11. **F32-S11** Double-click save in parallel → no double partial commit (existing).
12. **F32-S12** After revert the previous swap is correct (F18); view golden.
13. **F32-S13** Missions tab unchanged by the update tab.
14. **F32-S14** Overlay stays independent of the update tab.
15. **F32-S15** `golden_update` without wall runs → floor still visible.
16. **F32-S16** Card without `golden_update` field (old payload) → no crash, update disabled.
17. **F32-S17** Very large fusion → payload stays usable (compressed runs).
18. **F32-S18** Save error leaves the old golden visible.
19. **F32-S19** Update tab does not draw no-go zones as a cleaning job.
20. **F32-S20** Hard reload reloads tab state (default not update).
21. **F32-S21** Live matching on/off changes the update preview after rematch.
22. **F32-S22** No vacuum → editor still with maps; save may fail visibly.
23. **F32-S23** `has_previous_golden` false after first save → restore disabled.
24. **F32-S24** Frontend unit: view mode `golden_update` maps to `golden_update` base.
25. **F32-S25** Catalog 10+25 and coverage linked.

### Coverage

| Catalog ID | Test |
|------------|------|
| F32-G01 / S02 / S03 / S09 / S15 / S16 | `tests/katalog/f32_golden_update_view.py` |
| F32-G02…G10 / S01 / S05…S08 / S13 / S14 / S20 / S23…S25 | Card / frontend E2E or unit |
| F32-S04 / S11 / S12 / S18 | existing F01/F18 + card error path |

---

## F33 — Mission track, history, and card UX

Mission history shows start/end time. Map views draw the **track of the current mission** (not Valetudo’s old track). Track semantics:

| Track | Meaning | Clear events |
|-------|---------|--------------|
| **Mission history track** (`swept_paths`) | What this run drove | New run starts empty; capture takes only delta since baseline at slice start |
| **Live `mission_track_golden_cm`** | Same current mission track on map/live | Without active baseline (no run) → empty; with baseline → only post-start delta |
| **GoTo paint** (`last_nav_path_*`) | Planned approach route | Clear on navigation cancel; also clear when arming the mission baseline |

At slice start (after match): baseline = current Valetudo path (live-cm). Firmware reset (path replaced) → whole new path counts. Prefix still there → only suffix. After a room ends: merge delta into golden; at the end `fusion_view`. History click shows only the chosen run (Missions tab).

### Good cases (10)

1. **F33-G01** History entry contains `started_at` and `ended_at` (ISO); card shows both formatted.
2. **F33-G02** `extract_path_golden_cm` / `extract_path_live_cm` project or read path points.
3. **F33-G03** Editor payload returns `mission_track_golden_cm` only as the **current** mission track (baseline-filtered), not as raw Valetudo old track.
4. **F33-G04** Card draws mission track in live/golden/overlay (solid, own color).
5. **F33-G05** In session phase `cleaning`/`suppressing_dock`/`mapping`, `last_nav_goal_*` is not drawn / is cleared.
6. **F33-G06** Slice start sets path baseline + clears GoTo paint; after each room and at the end: only `path_since_baseline` → merge into golden in `swept_paths` (firmware reset = whole new path); at the end `fusion_view`. History on `partial`/`failed` with OK/fail/block + `error`.
7. **F33-G07** Click on a history run (Missions tab) activates preview: track on overlay/reference; under map/live that history track does not appear.
8. **F33-G08** Clickable buttons use blue; `:active`/`.clicked` animation; `:disabled` greyed; active state (tab/view/GoTo/fusion) is orange, not blue.
9. **F33-G09** GoTo button carries class `goto-active`/`is-active` (orange) while GoTo mode is on; main tabs and viewbar status buttons use the same orange active tint.
10. **F33-G10** Default `_viewMode` is overlay once `live_on_golden` is available (else golden/live fallback).

### Bad cases (25)

1. **F33-S01** History without `ended_at` (running) → end time “—” / “running”, no crash.
2. **F33-S02** Invalid ISO date → raw string or placeholder, no crash.
3. **F33-S03** Empty live path → `mission_track_golden_cm` = [].
4. **F33-S04** Transform missing → no track, no crash.
5. **F33-S05** Path entity corrupt → empty list.
6. **F33-S06** Track with one point → line optional off, no crash.
7. **F33-S07** Goal stays visible during `navigating` (only clean hides it).
8. **F33-S08** Goal clear at zone start: planned path line may stay or drop as documented; goal gone.
9. **F33-S09** Fusion snapshot fails → still store track, `fusion_view` null.
10. **F33-S10** History without `swept_paths` → click shows a hint, no crash.
11. **F33-S11** History with track without fusion → track on current golden/overlay.
12. **F33-S12** Second history click / deselect closes preview.
13. **F33-S13** Preview and active GoTo path at once → preview track prioritized or both clear.
14. **F33-S14** Disabled button without running the click handler.
15. **F33-S15** Warn button (Cancel) stays recognizable and still has click feedback.
16. **F33-S16** GoTo off → button blue again (not orange); inactive tab/view button stays blue (clickable) or grey (disabled), never wrongly orange.
17. **F33-S17** Overlay default without match → golden, not a stuck overlay.
18. **F33-S18** User picks live manually → auto-overlay no longer overrides.
19. **F33-S19** Update tab stays reachable; default stays overlay, not update.
20. **F33-S20** Very long track → drawing truncated/robust, UI stays usable.
21. **F33-S21** Several assets in `swept_paths` → preview takes primary/first with track.
22. **F33-S22** Hard reload: default again overlay policy.
23. **F33-S23** Mission log times in the card’s local time (Europe/Berlin readable).
24. **F33-S24** Card without `mission_track_golden_cm` field (old payload) → no crash.
25. **F33-S25** Valetudo old track (baseline prefix) must not appear in `swept_paths` / live mission track after mission start; without an active baseline the live track is empty.

### Coverage

| Catalog ID | Test |
|------------|------|
| F33-G02 / G03 / G05 / G06 / S03…S05 / S08 / S09 / S25 | `tests/katalog/f33_mission_track_ux.py` |
| F33-G01 / G04 / G07…G10 / S01 / S02 / S10…S24 | Card / frontend E2E or unit |

---
## F34 — Card main areas, status box, pause, deferred room save

The card has three main areas (Map → Rooms → Missions). Status messages live in a clear status box. Under **Map** and **Missions** the viewbar offers **Live / Reference map / Overlay** (stacked walls). The real **Fusion** map-update preview lives only under **Rooms**. Cancel and Pause/Resume follow the button UX. Room edits (including no-go) save only on “Save room”. Mission history stays on the Missions tab. dx/dy/dφ belong in the dashboard entity list, not in the card.

### Good cases (10)

1. **F34-G01** Status box shows workflow, match and robot/nav clearly separated from the title (not only a one-line meta).
2. **F34-G02** Main tabs “Map”, “Rooms”, “Missions”; default tab is Map; active tab is orange (`is-active`), the others blue and clickable.
3. **F34-G03** Map tab: GoTo, room actions (Approach / Approach+Clean), Cancel and Pause.
4. **F34-G04** “Cancel current action” is clickably highlighted (blue / UX scheme), not greyed while an action runs or cancel is possible.
5. **F34-G05** “Pause current action” sets `action_paused`; button switches to “Resume current action”; resume clears pause. The mission stays paused and starts no next room and no next zone.
6. **F34-G06** Rooms tab: draw/edit, save/reset golden; no-go checkbox changes only the draft until “Save room”.
7. **F34-G07** Missions tab: create/edit/delete plans; history click sets preview, tab stays “Missions”.
8. **F34-G08** History track only on the **Missions** tab (auto last run when opening the tab). Under **Map**/Live/Reference/Overlay no history track and no history caption; Live may only show the current `mission_track_golden_cm`. Auto-history does not replace the base map with `fusion_view`.
9. **F34-G09** Viewbar Live/Reference/Overlay really switches the base map; Overlay always paints reference + live walls (never history `fusion_view`); active view button orange; Fusion under Rooms orange when active.
10. **F34-G10** Card no longer renders a dx/dy/dφ asset table.

### Bad cases (25)

1. **F34-S01** Status box without payload → load/wait hint, no crash.
2. **F34-S02** Error state appears in the status box (error color); meta one-liner is gone.
3. **F34-S03** Tab switch does not destroy unsaved room polygons.
4. **F34-S04** Pause without a running action → button disabled or no-op.
5. **F34-S05** Pause during navigation: nav loop does not treat Valetudo `paused` as arrival.
6. **F34-S06** Pause during zone cleaning: wait loop does not end on `paused`.
7. **F34-S07** Resume without a prior pause → no-op / idle.
8. **F34-S08** Cancel during pause ends the action, clears the pause flag and aborts the running mission (no next room).
9. **F34-S09** Checking no-go without save → storage unchanged; silent refresh keeps the draft.
10. **F34-S10** “Discard changes” resets the forbidden draft.
11. **F34-S11** History click does not jump to the Map tab.
12. **F34-S12** Deselect history stays on Missions; preview gone.
13. **F34-S13** Auto last mission only once; after deselect not forced again immediately.
14. **F34-S14** Overlay button disabled without `live_on_golden` (Map); Missions tab may use Overlay with reference alone. History `fusion_view` alone does not unlock Overlay and does not replace Overlay paint.
15. **F34-S15** Live button disabled without a live map.
16. **F34-S16** Golden-update actions (Fusion/Save/Reset) only under Rooms; viewbar under the map has no Fusion/Update button.
17. **F34-S17** Mission edit form needs name+room; empty plan does not save.
18. **F34-S18** Pause button has click feedback like other clickable buttons.
19. **F34-S19** Cancel label is “Cancel current action”, not “Cancel navigation”.
20. **F34-S20** View label “Overlay” (not “Fusion”) in the status box/viewbar under Map/Missions.
21. **F34-S21** Assets/`#assets` block is absent from the card DOM.
22. **F34-S22** Dashboard entity list shows offset X/Y and rotation separately from the card.
23. **F34-S23** Hard reload: default tab Map, status box present.
24. **F34-S24** Scan/matching status appears in the status box during a scan run.
25. **F34-S25** Catalog 10+25 and coverage linked.

### Coverage

| Catalog ID | Test |
|------------|------|
| F34-G05 / G06 / S05 / S06 / S09 | `tests/katalog/f34_card_layout_pause.py` |
| F34-G01…G04 / G07…G10 / S01…S04 / S07…S08 / S10…S25 | Card / frontend E2E or unit |

---

## F35 — Busy spinner and action status

On action clicks and during background jobs (match, navigation, scan) the status box shows a visible spinner and plain text for what is running — so “nothing is happening” no longer appears.

### Good cases (10)

1. **F35-G01** Async button click sets a busy label in the status box immediately (before the WS reply).
2. **F35-G02** Spinner (`#status-spinner`) is visible while busy or a server background job is active.
3. **F35-G03** Status main line names the action (e.g. “Starting navigation…”, “Saving room…”).
4. **F35-G04** After a successful reply local busy disappears; spinner stays for `match_in_progress` / scan / navigation.
5. **F35-G05** `match_in_progress` → spinner + “Match running…”.
6. **F35-G06** Session phase `ensuring_match` (or scan.status) → spinner + scan-run text.
7. **F35-G07** Session phase `navigating|cleaning` → spinner + `session_view.headline`.
8. **F35-G08** Error ends busy; status box shows error (errorish), spinner off (unless a new background job).
9. **F35-G09** Nested busy calls (depth) keep the spinner until the outermost finishes.
10. **F35-G10** Sync clicks (view change, tab) do not start a busy spinner.

### Bad cases (25)

1. **F35-S01** Busy without payload → spinner + label anyway, no crash.
2. **F35-S02** Double-click on the same button → depth/label robust, no stuck spinner.
3. **F35-S03** WS error mid-busy → busy clear, error text.
4. **F35-S04** Silent refresh during busy does not overwrite the busy label.
5. **F35-S05** Idle workflow without busy → spinner hidden.
6. **F35-S06** `action_paused` alone → no permanent spinner (pause is quiet).
7. **F35-S07** History preview alone → no busy spinner.
8. **F35-S08** Spinner CSS animates (`@keyframes` / transform), not static.
9. **F35-S09** aria/busy attribute or class `busy` on the status-box root.
10. **F35-S10** Unknown WS type → generic “Running command…”.
11. **F35-S11** GoTo map click sets busy “Approaching target…”.
12. **F35-S12** Cancel sets busy “Cancelling action…”.
13. **F35-S13** Pause/resume sets a matching busy label.
14. **F35-S14** Start/delete mission sets busy.
15. **F35-S15** Save/reset golden sets busy.
16. **F35-S16** Busy labels in English (plain text); no raw WS types as the main line.
17. **F35-S17** Disabled button creates no busy.
18. **F35-S18** `_endBusy` at depth 0 is a no-op.
19. **F35-S19** After busy, workflow status is visible again.
20. **F35-S20** Long labels are not truncated into unreadability (wrap ok).
21. **F35-S21** Parallel match + local busy: both signals, spinner on.
22. **F35-S22** Hard reload: no stuck spinner without payload busy.
23. **F35-S23** Playwright can check spinner visibility and busy text.
24. **F35-S24** Detail line may keep match/room info while the main line shows busy.
25. **F35-S25** Catalog 10+25 and coverage linked.

### Coverage

| Catalog ID | Test |
|------------|------|
| F35-G01…G10 / S01…S25 | Card / frontend E2E (`frontend/tests/e2e/live-view.spec.js`) |

---

## F36 — Asset session FSM

One state machine per robot: phase, intent, capability facts, hard transitions, `session_view`, snapshot/reconcile. **Only phase source** (no parallel `workflow_state`). Live matching during nav/clean only changes the transform, not the phase. Module: `session_fsm.py`. Phase `mapping` for the post-map cartography run.

### Good cases (10)

1. **F36-G01** Start in `idle`; allowed transition `match_ok` → `matched`.
2. **F36-G02** `match_weak` at low confidence.
3. **F36-G03** `matched` + `start_navigate` → `navigating`; `arrived` → `matched` (intent nav-only).
4. **F36-G04** Nav intent clean: `arrived` → `cleaning`; `batch_done` + more_work → `suppressing_dock`.
5. **F36-G05** `suppressing_dock` + `dock_cleared` → back to `matched` or next work per intent.
6. **F36-G06** `pause` stores the prior phase; `resume` restores it.
7. **F36-G07** `battery_low` / `must_charge` → `unavailable` + fact `can_accept_work=False`.
8. **F36-G08** `session_view` returns phase, headline, busy, allowed_actions.
9. **F36-G09** Reconcile: snapshot `cleaning` + robot idle + no task → `matched` (no stuck spinner).
10. **F36-G10** Snapshot round-trip (`to_snapshot` / `from_snapshot`) keeps phase and context.

### Bad cases (25)

1. **F36-S01** `start_navigate` from `cleaning` → rejection with reason.
2. **F36-S02** Unknown event → rejection.
3. **F36-S03** `match_ok` during `navigating` does not change phase (only facts/transform hint).
4. **F36-S04** `resume` without pause → rejection.
5. **F36-S05** `arrived` outside `navigating` → rejection.
6. **F36-S06** `batch_done` outside `cleaning` → rejection.
7. **F36-S07** Double `start_navigate` → rejection.
8. **F36-S08** `cancel` from `idle` → `idle`/`matched` without crash.
9. **F36-S09** Negative battery in facts is clamped/rejected.
10. **F36-S10** `allowed_actions["start_navigate"]` false in `cleaning`.
11. **F36-S11** `busy` false after reconcile from a dead `cleaning`.
12. **F36-S12** `failed` + `clear_error` → `idle`/`matched`.
13. **F36-S13** `room_blocked` from `navigating` → `failed` with reason.
14. **F36-S14** Empty asset id on construct → ValueError.
15. **F36-S15** Broken snapshot without phase → default `idle`.
16. **F36-S16** `suppressing_dock` without more_work → after clear `matched`.
17. **F36-S17** `asset_available_again` only from `unavailable`.
18. **F36-S18** Headline never a raw event name alone.
19. **F36-S19** `ensuring_match` → `match_ok` → `matched` then nav allowed.
20. **F36-S20** Parallel fact update without an event does not change phase.
21. **F36-S21** `cancelling` → `cancelled_done` lands in `matched`/`idle`.
22. **F36-S22** Intent `None` after finalize.
23. **F36-S23** `dock_seen` in `suppressing_dock` holds phase until clear.
24. **F36-S24** View `can_accept_work` false when unavailable.
25. **F36-S25** Catalog 10+25 registered and unit-tested.

### Coverage

| Catalog ID | Test |
|------------|------|
| F36-G01…G10 / S01…S25 | `tests/katalog/f36_asset_session.py` |

---

## F37 — Mission controller FSM

Own FSM per run: work-set (`pending`/`in_progress`/`done`/`blocked`/`deferred`), assignment, replan on block, defer on unavailable/battery, finalize atomically with run status. Module: `mission_fsm.py`. Event contract with asset session.

### Good cases (10)

1. **F37-G01** Start: `planning` → assignment → `dispatching`/`running` with pending rooms.
2. **F37-G02** `slice_finished` marks room `done`; next pending is dispatched.
3. **F37-G03** All rooms `done` → `finalizing` → `completed`.
4. **F37-G04** `room_blocked`: room `blocked`, replan onto another asset when possible.
5. **F37-G05** No asset can reach the rest → `partial` or `failed` (depending on whether done>0).
6. **F37-G06** `asset_unavailable`: in_progress back to deferred/pending → `waiting_capacity` or replan.
7. **F37-G07** `asset_available_again` from `waiting_capacity` → again `replanning`/`dispatching`.
8. **F37-G08** `mission_view` shows phase, counts, unavailable assets, reasons.
9. **F37-G09** Cancel → `cancelled` + work-set frozen.
10. **F37-G10** Snapshot round-trip keeps work-set and phase.

### Bad cases (25)

1. **F37-S01** Start without rooms → ValueError / failed.
2. **F37-S02** Start without assets → ValueError.
3. **F37-S03** Event for unknown asset → rejection/ignore documented.
4. **F37-S04** `slice_finished` for a room not in_progress → rejection.
5. **F37-S05** Double start during `running` → rejection.
6. **F37-S06** Replan without pending does not change phase into an endless loop.
7. **F37-S07** All blocked, zero done → `failed` not `completed`.
8. **F37-S08** Unavailable without in_progress → waiting/replan still ok.
9. **F37-S09** Terminal phase accepts no dispatch intents.
10. **F37-S10** Empty assignment after replan of all blocked → finalize.
11. **F37-S11** `mission_view.busy` false in terminal.
12. **F37-S12** Deferred room not counted as done.
13. **F37-S13** Two assets: blocked on A, B takes pending.
14. **F37-S14** Cancel in `waiting_capacity` → `cancelled`.
15. **F37-S15** Broken snapshot → safe idle run or error.
16. **F37-S16** Empty room_id in event → rejection.
17. **F37-S17** Finalize clears in_progress.
18. **F37-S18** `partial` when done and blocked mixed.
19. **F37-S19** Procrastinate: only one asset, unavailable → waiting_capacity not failed.
20. **F37-S20** available_again without deferred/pending → running/completed correct.
21. **F37-S21** Unknown mission event → rejection.
22. **F37-S22** Work-item state machine: pending→in_progress→done only forward allowed.
23. **F37-S23** Blocked room not again to the same asset without a replan flag.
24. **F37-S24** View texts English/clear; no raw enums as the only headline.
25. **F37-S25** Catalog 10+25 registered and unit-tested.

### Coverage

| Catalog ID | Test |
|------------|------|
| F37-G01…G10 / S01…S25 | `tests/katalog/f37_mission_controller.py` |

---

## F38 — Voice status, dock return, Valetudo timeout hardening

Valetudo HTTP with retry on transient errors (timeout / ClientError / 5xx with MiioTimeout), service `return_to_dock` (dock pose from live or golden transform; search ring of **4 points** at distance `DEFAULT_DOCK_SEARCH_OFFSET_CM` = 40 cm around the dock, only points on live free floor are approached — nearest first; native `home` **only** when the live map shows `charger_location` and distance ≤ `DEFAULT_DOCK_HANDOFF_CM` = 2 m; after all search points without live dock → session fail, no more aimless driving), cancel also interrupts Valetudo `returning` (V1: stop alone often is not enough → pause), sensor `voice_status` with a speakable English sentence and Assist attributes. Soft alias for room label in `clean_rooms`. Module helpers: `voice_dock_helpers.py`, retry in `valetudo_api.py`.

### Good cases (10)

1. **F38-G01** `_request_json` on a one-time `TimeoutError` → retry → success (1st attempt fail, 2nd ok).
2. **F38-G02** HTTP 500 body with `MiioTimeout` → retry → success.
3. **F38-G03** HTTP 503 body with `temporarily` → retry → success.
4. **F38-G04** One-time `ClientError` → retry → success.
5. **F38-G05** Dock target: live `charger_cm` is preferred. `should_native_dock_handoff` true only with live dock and distance ≤2 m (200 cm); false without live charger (even if a golden target would be close).
6. **F38-G06** No live charger, golden+transform → dock target. `dock_search_ring_cm` returns 4 cardinal points ±40 cm. Only free-floor points are planned (`plan_route` / fusion map). Mid-route/`home` only with live charger ≤2 m. Coordinator contains search run and fail message without live dock.
7. **F38-G07** Voice sentence with an active mission and done/open rooms (English).
8. **F38-G08** Voice attributes include `robot_state`, `mission_name`, `rooms_*`, `floor_hint`.
9. **F38-G09** Soft alias: resolve room by label (casefold) for clean_rooms.
10. **F38-G10** Retry classification: 408 and 502+timeout marked transient.

### Bad cases (25)

1. **F38-S01** Three timeouts in a row → `ValetudoApiError` with attempt count.
2. **F38-S02** HTTP 400 → no retry, immediate error.
3. **F38-S03** HTTP 401 → no retry.
4. **F38-S04** HTTP 404 → no retry.
5. **F38-S05** HTTP 500 without timeout/MiioTimeout/temporarily in the body → no retry.
6. **F38-S06** Three ClientErrors → error with attempt count.
7. **F38-S07** Dock target: neither live nor golden charger → `None` / fail path. Search ring around `(0,0)` has length 4; `DEFAULT_DOCK_SEARCH_OFFSET_CM == 40`.
8. **F38-S08** Transform missing with golden-only charger → no target. Without free-floor points around the dock → empty candidate list (fail before drive).
9. **F38-S09** Voice without mission → sentence without mission clause, empty rooms_*.
10. **F38-S10** Voice with empty lists → no “Done:”/“Open:” junk.
11. **F38-S11** rooms_failed appear as “Failed:” in the sentence.
12. **F38-S12** Unknown room label → resolve error / missing.
13. **F38-S13** Soft alias does not match a substring (only exact casefold name/label).
14. **F38-S14** Retry backoff sequence is 0.4 / 0.8 / 1.6 (constant).
15. **F38-S15** After exhausted retries the message contains the method path.
16. **F38-S16** `is_transient_http_error` false for 422.
17. **F38-S17** Several live chargers: first usable entry.
18. **F38-S18** Voice `battery_percent` None stays attribute None; sentence without forced battery.
19. **F38-S19** session_phase/session_label flow into attributes.
20. **F38-S20** Dock source `live_chargers` when only `chargers_cm` is set. Handoff false at 201 cm / without live charger; true at 200 cm. After exhausted search without live dock: coordinator reports fail (`Dock not found after search`), no blind `home`.
21. **F38-S21** Classification: body “Timeout” case-insensitive.
22. **F38-S22** No retry on HTTP 501 (not in 500/502/503).
23. **F38-S23** Voice sentence starts with “Vacuum” + floor_hint.
24. **F38-S24** Resolve: name wins over label when two rooms collide (documented).
25. **F38-S25** Catalog 10+25 registered in the registry.

### Coverage

| Catalog ID | Test |
|------------|------|
| F38-G01…G10 / S01…S25 | `tests/katalog/f38_voice_dock_status.py` |

---

## F39 — Immediate stop on cancel + routing replan on match drift

User cancel (“Cancel action”) must stop the vacuum **immediately**: first `stop`, then `pause` if needed, until status idle/paused/docked/error — even if Valetudo is still `going` to the last GoTo goal (V1). In parallel: when live matching changes the map transform (offset/angle) past thresholds, the driven fusion route is replanned (defaults **30 cm** XY, **4°** angle). Optionally a golden goal is reprojected into live.

### Good cases (10)

1. **F39-G01** `transform_delta_exceeds` false for identical transform.
2. **F39-G02** XY drift ≥ 30 cm → true; under 30 cm → false.
3. **F39-G03** Angle drift ≥ 4° → true; 3° → false (smallest deviation).
4. **F39-G04** Angle wrap (359° vs 1° ≈ 2°) stays under threshold.
5. **F39-G05** `None`→transform or transform→`None` counts as drift.
6. **F39-G06** `clear_robot_motion`: stubborn `going` after stop → pause → `paused`.
7. **F39-G07** `navigation.cancel` sends `stop` **before** task cancel (order).
8. **F39-G08** `update_planning_transform` sets `planning_transform` without immediately clearing the running route.
9. **F39-G09** Defaults: `DEFAULT_REROUTE_TRANSFORM_XY_CM == 30`, `THETA_DEG == 4`.
10. **F39-G10** `only_returning=True` leaves normal `going` alone (dock suppress).

### Bad cases (25)

1. **F39-S01** Confidence change alone without pose drift → no delta.
2. **F39-S02** Negative XY threshold on NavigationController → ValueError.
3. **F39-S03** Negative theta threshold → ValueError.
4. **F39-S04** Both transforms `None` → no drift.
5. **F39-S05** `clear_robot_motion` timeout without clear → ends without exception (deadline).
6. **F39-S06** `only_returning` on `cleaning`/`zone` → no interrupt.
7. **F39-S07** Cancel path in the coordinator uses `clear_robot_motion(..., only_returning=False)`.
8. **F39-S08** Dock-suppress path uses `only_returning=True`.
9. **F39-S09** Reroute message contains “match drift” after transform replan.
10. **F39-S10** `goal_golden_cm` + new transform → live goal is reprojected.
11. **F39-S11** Under-threshold drift → no forced replan (route stays).
12. **F39-S12** `enable_reroute=false` → despite drift no transform replan.
13. **F39-S13** Rematch during nav calls `update_planning_transform`.
14. **F39-S14** Pause escalation: second interrupt is `pause` when stop is ineffective.
15. **F39-S15** After successful transform replan `_route_transform` = new planning transform.
16. **F39-S16** 180° jump counts as drift (min(Δ, 360−Δ)).
17. **F39-S17** XY exactly 30 cm → drift (inclusive equality).
18. **F39-S18** Theta exactly 4° → drift.
19. **F39-S19** Fake stubborn stop leaves `going` until pause.
20. **F39-S20** Cancel sets progress to `cancelled`.
21. **F39-S21** Services description mentions pause on cancel.
22. **F39-S22** Manifest version ≥ 0.9.70.
23. **F39-S23** Transform replan respects `reroute_min_interval_s`.
24. **F39-S24** Missing golden goal: live goal stays, fusion is still replanned.
25. **F39-S25** Catalog 10+25 registered in the registry.

### Coverage

| Catalog ID | Test |
|------------|------|
| F39-G01…G10 / S01…S25 | `tests/katalog/f39_cancel_transform_reroute.py` |

---
## F40 — RobotIO (domain robot interface)

`RobotIO` is the only domain interface through which `rsb_core` (routing, session FSM, scan, match orchestration) talks to the robot. No direct Valetudo HTTP calls from the brain. Methods cover map/state, GoTo, basic control (stop/pause/home/start), zone cleanup and motion clear. In production the integration wires IO through the robot bridge; tests use fake IO.

### Good cases (10)

1. **F40-G01** `RobotIO` protocol defines `get_map`, `get_state`, `goto`, `basic_control`, `start_zone_cleanup`, `clear_motion`.
2. **F40-G02** Fake `RobotIO` returns a Valetudo-like map dict with `layers` and `pixelSize`.
3. **F40-G03** Fake `get_state` returns a status string (`idle`/`going`/`docked`/…).
4. **F40-G04** `goto(x_cm, y_cm)` is recorded by the fake (call list).
5. **F40-G05** `basic_control('stop')` and `'pause'` are valid ops and are recorded.
6. **F40-G06** `start_zone_cleanup(rects)` accepts live rectangles `[[x1,y1,x2,y2], …]`.
7. **F40-G07** `clear_motion(only_returning=False)` stops/pauses until idle (fake can simulate stubborn `going`).
8. **F40-G08** Domain code (`plan_route` / navigation) does **not** import Valetudo HTTP directly — only `RobotIO`.
9. **F40-G09** `RobotIOError` distinguishes Timeout, Rejected and Unavailable.
10. **F40-G10** Concurrent ops: fake serializes calls (no nested map fetch during GoTo without a queue).

### Bad cases (25)

1. **F40-S01** Unknown `basic_control` action → `RobotIOError` / Rejected.
2. **F40-S02** `goto` with NaN/Inf coordinates → Rejected, no call to transport.
3. **F40-S03** `get_map` timeout → `RobotIOError` Timeout; domain sees the exception.
4. **F40-S04** Empty zone list to `start_zone_cleanup` → Rejected.
5. **F40-S05** `clear_motion` deadline exceeded → timeout error or documented soft fail.
6. **F40-S06** Double `goto` without clear: fake allows retarget (second call overwrites the goal).
7. **F40-S07** `only_returning=True` at status `going` (not returning) → no-op.
8. **F40-S08** Missing state after disconnect → Unavailable.
9. **F40-S09** Map without `layers` → domain gets an error, no unfiltered KeyError crash.
10. **F40-S10** Negative timeout budget on fake → ValueError on construct.
11. **F40-S11** Protocol implementation without `get_map` → not usable as RobotIO (isinstance/runtime check).
12. **F40-S12** Zone rects with x1>x2 are rejected or normalized (documented, consistent).
13. **F40-S13** Concurrent `clear_motion` during `goto` → motion wins, GoTo discarded.
14. **F40-S14** Home via `basic_control('home')` is allowed; domain dock route still prefers GoTo-first.
15. **F40-S15** Very large map payload (>N MB) → fake may cap/error; no memory-explosion test crash.
16. **F40-S16** Unicode in state string → no decode crash.
17. **F40-S17** Repeated `get_map` without change returns a stable structure (same keys).
18. **F40-S18** `start` basic control without a session → fake accepts; domain decides policy.
19. **F40-S19** Closed fake (after `close()`) → further ops Unavailable.
20. **F40-S20** Wrong type for zone rects (dict instead of list) → Rejected.
21. **F40-S21** GoTo goal (0,0) is valid (coordinate origin).
22. **F40-S22** Pause without prior motion → fake no-op ok.
23. **F40-S23** RobotIO must not contain Valetudo credentials (no host/user/pass attribute on the protocol).
24. **F40-S24** Import `rsb_core.robot_io` exists and exports `RobotIO`, `RobotIOError`, `FakeRobotIO`.
25. **F40-S25** Catalog 10+25 registered in the registry.

### Coverage

| Catalog ID | Test |
|------------|------|
| F40-G01…G10 / S01…S25 | `tests/katalog/f40_robot_io.py` |

---

## F41 — Robot bridge (integration ↔ addon)

The robot bridge is the long-lived channel between the thin HA integration and the addon brain. HA sends user commands and replies to robot ops; the addon sends robot ops (`get_map`/`goto`/…) and state/editor feeds. Prefer WebSocket; HTTP fallback possible. During an addon session the bridge serializes parallel RSB commands. Valetudo timeouts stay in the integration (executor).

### Good cases (10)

1. **F41-G01** Bridge connects peer A (integration) and peer B (addon) and reports `connected`.
2. **F41-G02** Addon request `get_map` → integration replies with a map dict (roundtrip).
3. **F41-G03** Addon request `goto` → integration executor is called exactly once.
4. **F41-G04** HA user command `navigate_to_point` reaches the addon handler with coordinates.
5. **F41-G05** State feed from the addon updates the integration mirror (`session`, `navigation_progress`).
6. **F41-G06** Editor feed / `GET editor` returns a card-compatible payload subset.
7. **F41-G07** Cancel command from the user is delivered as a bridge message and triggers addon cancel.
8. **F41-G08** Reconnect after a short drop restores ops (queue or retry).
9. **F41-G09** Message ids correlate request/response (no cross-talk of two parallel gets).
10. **F41-G10** Bridge token auth: valid token → connect ok.

### Bad cases (25)

1. **F41-S01** Invalid token → connect rejected, no partial state.
2. **F41-S02** Unknown robot-op type → error reply, session stays stable.
3. **F41-S03** Timeout on robot op → addon sees timeout error, can fail-safe stop.
4. **F41-S04** Duplicate message id → second response discarded or error (no wrong matching).
5. **F41-S05** Malformed JSON → peer disconnect or error frame, no crash.
6. **F41-S06** User command during another active session → serialized/queued, not run in parallel.
7. **F41-S07** Bridge down with running nav → integration stops Valetudo fail-safe and sets entity status clearly.
8. **F41-S08** HTTP fallback when WS is missing: same op contract.
9. **F41-S09** Map reply too large → frame-limit error, no hang.
10. **F41-S10** Addon sends state without required fields → integration ignores/marks error, no entity crash.
11. **F41-S11** Concurrent `goto` ops: only one in-flight per asset (serialization).
12. **F41-S12** Replay of old frames after reconnect without seq → discarded.
13. **F41-S13** Clock skew: timestamps optional; logic not dependent on client clock.
14. **F41-S14** Ping/pong keepalive holds an idle connection.
15. **F41-S15** Wrong schema version → clear version-mismatch error message.
16. **F41-S16** Empty command name → Rejected.
17. **F41-S17** Binary/non-UTF8 frame → error, no decode crash in the integration.
18. **F41-S18** Executor raises ValetudoApiError → bridge maps to a structured error to the addon.
19. **F41-S19** Cancel during in-flight get_map → request aborted or result discarded.
20. **F41-S20** Several assets: ops carry `asset_id`, no cross-asset GoTo.
21. **F41-S21** Rate limit: flood of user commands is throttled/serialized.
22. **F41-S22** Editor poll without addon → integration returns last-known or error field.
23. **F41-S23** Bridge log contains no passwords/tokens in clear text.
24. **F41-S24** Module `rsb_core.bridge` (or addon/integration contract) exports message types.
25. **F41-S25** Catalog 10+25 registered in the registry.

### Coverage

| Catalog ID | Test |
|------------|------|
| F41-G01…G10 / S01…S25 | `tests/katalog/f41_robot_bridge.py` |

---

## F42 — Brain command/state/editor API

The Docker brain exposes the API: user commands (navigation, missions, rooms, match), state and editor endpoints, and match orchestration. Default `match_backend=embedded` (CUDA in-process; CPU slow). `remote` only for legacy/bench. No Valetudo secrets in brain config. **No disk persistence** for golden/rooms/missions — durable state only in the HA store.

### Good cases (10)

1. **F42-G01** `POST /v1/commands/navigate_to_point` with valid cm coordinates starts a nav session.
2. **F42-G02** `POST /v1/commands/return_to_dock` starts a dock route via `plan_route`.
3. **F42-G03** `POST /v1/commands/cancel_navigation` cancels and requests motion clear over the bridge.
4. **F42-G04** `GET /v1/state` returns session/navigation/match/voice fields.
5. **F42-G05** `GET /v1/editor` returns a card-compatible editor payload (maps, rooms, progress).
6. **F42-G06** `match_backend=remote` calls the configured match URL over HTTP (legacy/bench).
7. **F42-G07** Golden command keeps only RAM; `persisted=false`, no `golden.json` on disk.
8. **F42-G08** Health/ready ok when bridge connected; `stateless=true`, no storage requirement.
9. **F42-G09** Option `match_mode` particle|grid is passed through to match.
10. **F42-G10** Several sequential commands: cancel before a new navigate (retarget semantics).

### Bad cases (25)

1. **F42-S01** Command without bridge connection → 503/error, no silent no-op nav.
2. **F42-S02** Invalid JSON body → 400.
3. **F42-S03** Unknown command path → 404.
4. **F42-S04** Match URL unreachable (remote) → state shows match error; session fail visible.
5. **F42-S05** Valetudo secret in brain config schema forbidden (config validation).
6. **F42-S06** Golden command writes no disk file; second save replaces only RAM.
7. **F42-S07** Editor without live map (bridge get_map fail) → payload with error field; HTTP 200 or 502 documented.
8. **F42-S08** Double-start mission → second rejected or replaced, no parallel double clean.
9. **F42-S09** Negative refresh/interval in config → reject at start.
10. **F42-S10** Missing/empty `auth_token` → config validation failed (token always required).
11. **F42-S11** Embedded match without CUDA → CPU fallback or clear error (no hang).
12. **F42-S12** Command token missing/wrong → 401.
13. **F42-S13** Room polygon payload too large → 413/400.
14. **F42-S14** State schema version in the payload for integration compatibility.
15. **F42-S15** Cancel without an active session → 200 no-op or idle ack.
16. **F42-S16** navigate_to_room unknown room → error with room id.
17. **F42-S17** Concurrent editor GET during golden update → consistent snapshot.
18. **F42-S18** Match remote timeout → retry policy documented; state updated.
19. **F42-S19** Brain starts without match_url when remote → config error at boot.
20. **F42-S20** HTTP method GET on a command POST path → 405.
21. **F42-S21** `auth_token`/`bridge_token` missing → validate error (also on loopback).
22. **F42-S22** Persistence path escape (`../`) in asset names → rejected.
23. **F42-S23** Voice status fields in state analogous to F38.
24. **F42-S24** Package/module for addon API contract tests importable without Supervisor.
25. **F42-S25** Catalog 10+25 registered in the registry.

### Coverage

| Catalog ID | Test |
|------------|------|
| F42-G01…G10 / S01…S25 | `tests/katalog/f42_addon_api.py` |

---

## F43 — Thin integration proxy (HA hands, hard cutover)

The HA integration is thin and **without brain source**: no `brain_mode`, no files for pathfinding, matcher, zone planner, golden update, editor computation or zone coverage. That computation is `POST /v1/compute/…` to the **Docker brain** (HTTPS + token). Waiting on Valetudo (drive, mission, scan run) stays here. Valetudo HTTP stays exclusively here. Missing brain: the integration does not load. The card still talks only HA WS/services. Durable persistence only in the HA store.

### Good cases (10)

1. **F43-G01** `navigate_to_point` plans via addon `POST /v1/compute/route` (no A* in the integration).
2. **F43-G02** Service `cancel_navigation` proxies cancel to the addon.
3. **F43-G03** WS `get_editor` returns the addon editor payload (possibly cached).
4. **F43-G04** Sensor/entity session phase follows the addon state feed.
5. **F43-G05** Bridge robot op `get_map` is executed by the integration via ValetudoApi.
6. **F43-G06** Bridge robot op `goto` → Valetudo GoTo; ack back to the addon.
7. **F43-G07** `clear_motion` executor uses stop→pause hardening (F39).
8. **F43-G08** Config keeps Valetudo host/user/pass + vacuum entity; adds addon URL/token (no `brain_mode`).
9. **F43-G09** When addon unreachable: entities `unavailable` or error attribute; services fail visibly.
10. **F43-G10** Card service names stay stable (no breaking rename of public services).

### Bad cases (25)

1. **F43-S01** Addon down on a service call → HomeAssistantError/service error, no local silent fallback nav.
2. **F43-S02** Stale option without addon URL → config-flow error or repair hint.
3. **F43-S03** Valetudo down, addon up: robot ops fail structured; user command can still show state.
4. **F43-S04** Parallel service calls are serialized at the bridge.
5. **F43-S05** Entity update despite invalid state feed → last-good or unknown, no traceback loop.
6. **F43-S06** WS get_editor timeout → error reply to the card.
7. **F43-S07** Executor maps unknown op → error to the bridge.
8. **F43-S08** Password does not land in entity attributes/logs (redaction).
9. **F43-S09** Unload of the integration closes the bridge cleanly and stops fail-safe.
10. **F43-S10** Reload options reconnects the bridge with the new token.
11. **F43-S11** Vacuum entity missing → setup error as before.
12. **F43-S12** Duplicate integration instance: bridge-token/asset isolation.
13. **F43-S13** Service schema in services.yaml stays documented and proxied.
14. **F43-S14** No `brain_mode` / `CONF_BRAIN_MODE` in integration const; editor no longer rematches locally.
15. **F43-S15** Live-matching orchestration (throttle/warm) lives in the addon (`MatchOrchestrator`), not in HA.
16. **F43-S16** HA test with fake addon + fake Valetudo covers the proxy path.
17. **F43-S17** Frontend unchanged custom_elements name `robots-second-brain-card`.
18. **F43-S18** return_to_dock service proxied; does not run native vacuum.return_to_base.
19. **F43-S19** pause/resume services proxied or local Valetudo — documented consistently.
20. **F43-S20** Config-entry migration from pre-addon stores addon URL default.
21. **F43-S21** Supervisor discovery finds addon port when URL empty (optional).
22. **F43-S22** Robot-bridge reconnect backoff bounded.
23. **F43-S23** Thin-proxy module importable in HA tests.
24. **F43-S24** Manifest version bump on cutover; docs require the addon.
25. **F43-S25** Catalog 10+25 registered in the registry.

### Coverage

| Catalog ID | Test |
|------------|------|
| F43-G01…G10 / S01…S25 | `tests/katalog/f43_thin_integration.py` |

---

## F44 — Live match throttle / warm-start (Docker brain)

Rematch only on X/Y/Z deltas (path / new walls / new free area), not on a bare live `nonce`. Warm-start with `init_poses` (elites), early-stop, elite cache and fingerprint live in `rsb_core.match_throttle.MatchOrchestrator` (addon). GPU returns `elites` and accepts `init_poses`. HA never rematches by itself. Heavy particle tests → `$RSB_MATCH_URL`.

Defaults: X=150 cm, Y=200 cm, Z=10000 cm²; warm N=200, n_min=40, max_rounds=8; early-stop confidence ≥0.75 after ≥2 rounds.

### Good cases (10)

1. **F44-G01** Path length from flat path points is correct (polyline).
2. **F44-G02** Fingerprint from wall/floor pixels × pixelSize (cm / cm²).
3. **F44-G03** Δpath ≥ X → rematch with warm-start when elites + confidence ok.
4. **F44-G04** Δwalls ≥ Y → rematch (reason `walls`).
5. **F44-G05** Δfree area ≥ Z → rematch (reason `floor`).
6. **F44-G06** Warm payload sets `init_poses`, warm N, max_rounds.
7. **F44-G07** `elites_from_match_result` takes GPU `elites`.
8. **F44-G08** `commit_success` stores fingerprint, confidence, elites.
9. **F44-G09** Defaults X/Y/Z and early-stop threshold as planned.
10. **F44-G10** No `brain_mode` in HA const; AGENTS describes addon-only.

### Bad cases (25)

1. **F44-S01** Under thresholds → no rematch (`below_thresholds`).
2. **F44-S02** No prior fingerprint → cold start.
3. **F44-S03** Vendor map id change → `map_reset` cold start.
4. **F44-S04** Live matching off → no rematch.
5. **F44-S05** `force=True` bypasses the gate (explicit match command).
6. **F44-S06** Without elites no warm-start.
7. **F44-S07** Weak prior confidence → no warm-start.
8. **F44-S08** Empty/too short path → length 0.
9. **F44-S09** Custom thresholds apply.
10. **F44-S10** Match result without pose/elites → empty elite list.
11. **F44-S11** Fallback: best pose as a single elite.
12. **F44-S12** `warm_payload_extras` empty when no rematch.
13. **F44-S13** Several triggers at once → reason `path+walls+floor`.
14. **F44-S14** `path_length_override` without path points.
15. **F44-S15** GPU `particle.py` knows `init_poses` / `elites` / early-stop.
16. **F44-S16** `ha_proxy` without `brain_mode`, with `addon_url`.
17. **F44-S17** Negative Δpath is clamped to 0 (no rematch from shrinking).
18. **F44-S18** Orchestrator with `live_matching_armed=False`.
19. **F44-S19** Exact boundary path == 150 triggers.
20. **F44-S20** Path 149.9 does not trigger.
21. **F44-S21** Same vendor id is not a reset.
22. **F44-S22** Large wall delta → `init_scores_valid=False`.
23. **F44-S23** Addon API wires MatchOrchestrator / live ingest.
24. **F44-S24** AGENTS names development GPU `:8091`.
25. **F44-S25** Catalog 10+25 registered in the registry.

### Coverage

```text
F44-G01…G10 / S01…S25 ← tests/katalog/f44_match_throttle.py
```

---

## F45 — Dynamic zone coverage on the fusion map

Finished zones are recorded on the fusion map in the reference map’s coordinate system. The per-room planner gets that area as a block: it is not a clean target; a rectangle may only overlap a narrow rim into it. During the last zone the run checks whether the now-reachable target area (mission rooms plus the gaps between them, without forbids) is already done. If a core of planner size is still missing, it replans. Abort does not record. A single-room mission does not vacuum the rest of the floor.

### Good cases (10)

1. **F45-G01** A rectangle with a recorded transform only marks traversable cells whose center lies in the rectangle.
2. **F45-G02** The same rectangle a second time does not change the mask.
3. **F45-G03** The transform from send time determines the golden cells, not a later match.
4. **F45-G04** Only a successful end writes the mask; abort leaves it unchanged.
5. **F45-G05** A single mission room is the target area even when reachable floor remains beside it.
6. **F45-G06** Two mission rooms pull the connecting path between their cores into the target area.
7. **F45-G07** No-go area (stairs/shower) drops out of the target area.
8. **F45-G08** After an overlapping neighbor zone the hall does not plan a second large rectangle over the old area.
9. **F45-G09** Completion check appends the room with the rest and ends when the core is done.
10. **F45-G10** As long as a leftover core would remain, “still work” stays set even if the queue would be empty.

### Bad cases (25)

1. **F45-S01** Abort before start records no cell.
2. **F45-S02** Cells outside the traversable area stay free even if they lie geometrically in the rectangle.
3. **F45-S03** Double record after success yields zero new cells.
4. **F45-S04** A merely reserved running zone is not yet in the real mask.
5. **F45-S05** A room without a path from the robot drops out of the target area.
6. **F45-S06** A room that is not part of the mission is not vacuumed along.
7. **F45-S07** No-go cells belong to no room and are not in the target area.
8. **F45-S08** A leftover tip under the minimum edge does not count as a new core.
9. **F45-S09** A solid 80 cm edge core counts.
10. **F45-S10** If the room is already fully in coverage, the planner returns no rectangles.
11. **F45-S11** Allowed overshoot into old area stays on the order of the narrow rim.
12. **F45-S12** If the open target area does not shrink, the run ends with “no progress”.
13. **F45-S13** After the hard cap on replans the run ends even if area is still open.
14. **F45-S14** Open area without an assigned room with a core creates no new rectangle.
15. **F45-S15** A gap cell belongs to the mission room whose edge is nearest.
16. **F45-S16** A cell inside a room polygon belongs to that room even if another edge seems nearer.
17. **F45-S17** If the running zone covers the target area, no leftover core remains afterwards.
18. **F45-S18** If the running zone leaves a core free, work remains afterwards.
19. **F45-S19** Without another room and without a leftover core, docking is allowed.
20. **F45-S20** Partial completion names the reason and affected rooms.
21. **F45-S21** If the robot cell is just beside the floor, it is pulled onto the nearest traversable cell.
22. **F45-S22** A strip the body does not fit is not reachable and not target area.
23. **F45-S23** A later match does not move already recorded cells.
24. **F45-S24** Full room: sampling reports “already done” and no drive.
25. **F45-S25** The same brain file lives in the addon package and in the integration; the mission run calls it.

### Coverage

```text
F45-G01…G10 / S01…S25 ← tests/katalog/f45_zone_coverage.py
```

---

## F46 — Golden backbone + live door probe

Golden plans the desired path (a live door wall on golden floor does not block the backbone). Live checks section by section: on a block first GoTo in front of the door (`ProbeApproach`), then GoTo behind the door (`ProbePush`), so Valetudo onboard can nudge through. If the probe fails → sticky only for this nav run, one detour; a new user action (GoTo/dock) clears sticky.

### Good cases (10)

1. **F46-G01** Live door wall on golden floor: `plan_golden_backbone` / route strategy `golden_probe` returns a path (no immediate NoPath).
2. **F46-G02** `first_live_block_on_path` returns `approach_cm` in front of the wall and `beyond_cm` behind the block on the golden path.
3. **F46-G03** Navigation: first GoTo approach, after arrival a push GoTo behind the door.
4. **F46-G04** After push and free passage (live clear / pose behind door) continue drive on the golden path to the goal.
5. **F46-G05** Probe fail → sticky cells set; sticky replan bypasses the spot.
6. **F46-G06** The same sticky geometry is not probed again in the same run.
7. **F46-G07** A new user nav run (run_waypoints start) clears sticky; the path may go through the passage again.
8. **F46-G08** Progress reports phases (`probe_approach` / `probe_push` / sticky replan); after fail the card session shows “Error” + detail (not “No mission” / not “(paused)” as RSB pause).
9. **F46-G09** Live wall outside golden floor (real obstacle) stays a backbone hard block or forces a detour.
10. **F46-G10** Arrival at the original goal after a successful probe or sticky detour.

### Bad cases (25)

1. **F46-S01** Push budget exhausted and no alternate path → failed, no endless replans.
2. **F46-S02** Mid-run replan (F14/match drift) does not clear sticky.
3. **F46-S03** No lasting retarget onto the same `beyond_cm` (push spam).
4. **F46-S04** Cancel during ProbeApproach → cancelled, stop.
5. **F46-S05** Cancel during ProbePush → cancelled, stop.
6. **F46-S06** `max_duration_s` exceeded during probe → fail with a time message.
7. **F46-S07** Sticky not persisted in addon/golden storage.
8. **F46-S08** `beyond_cm` lies on the golden path behind the block (not in front of the door).
9. **F46-S09** `approach_cm` lies on live clear in front of the wall.
10. **F46-S10** Empty sticky alternate route → NoPath/failed.
11. **F46-S11** Footprint radius applies when choosing approach/beyond.
12. **F46-S12** No-go zones stay out of backbone and probe goals.
13. **F46-S13** Without golden/transform stays live-only (no fake golden_probe).
14. **F46-S14** Robot stuck/error **or** idle/paused after push GoTo without door clear (onboard “can't reach”) → probe budget/fail, not a silent loop and not as user pause.
15. **F46-S15** Duplicate sticky cells are deduplicated.
16. **F46-S16** Probe on a free live path: no unnecessary push.
17. **F46-S17** Negative robot_radius → ValueError.
18. **F46-S18** path_golden empty → no probe object.
19. **F46-S19** Block only behind the robot (already passed) → no new probe there.
20. **F46-S20** Parallel second run_waypoints → already running.
21. **F46-S21** GoTo dock as a new run clears sticky (like click-GoTo).
22. **F46-S22** Strategy string `golden_probe` documented.
23. **F46-S23** Sticky replan counts as reroute/info, not as unbounded probe retry.
24. **F46-S24** approach and beyond not identical (standoff).
25. **F46-S25** Catalog 10+25 and coverage linked.

### Coverage

```text
F46-G01…G10 / S01…S25 ← tests/katalog/f46_golden_probe.py
```

---

## F47 — Session integrity after manual carry

When the robot was carried (e.g. bedroom → dock) and Valetudo keeps the old live session, RSB can reuse a **high** match confidence even though pose/dock no longer match. GoTo goals then land outside the flat.

Before driving (mission/`ensure_match(scan_if_needed=True)`): check integrity; on fail clear transform+nonce and use **existing F11** (`async_scan_until_matchable`) — no separate wipe wait loop. Normal nav errors (door/obstacle) do **not** trigger F47.

### Good cases (10)

1. **F47-G01** Docked + robot near live charger + transform maps live charger near golden charger → integrity ok.
2. **F47-G02** Forced rematch at slice start yields confidence ≥ threshold and integrity ok → no F11.
3. **F47-G03** Docked, pose ≥80 cm from live charger → `docked_pose_away_from_charger`.
4. **F47-G04** Transform maps live charger ≥150 cm from golden charger → `dock_transform_disagree`.
5. **F47-G05** Integrity fail → transform and matched_live_nonce are cleared (persistence contract).
6. **F47-G06** Integrity fail with `scan_if_needed=True` → entry into existing F11 (`async_scan_until_matchable` / scan progress), not a new wipe API.
7. **F47-G07** Missing live or golden charger: rules 1/2 do not fire (no false positive); only forced rematch counts.
8. **F47-G08** Status not docked/charging → rule 1 does not apply even if pose is far from the charger.
9. **F47-G09** Compute op `session_integrity` returns `ok`/`reason` as contract.
10. **F47-G10** After successful F11 the stored transform is the scan-match transform (≥ threshold).

### Bad cases (25)

1. **F47-S01** Negative dock-away threshold → ValueError.
2. **F47-S02** Negative transform-disagree threshold → ValueError.
3. **F47-S03** Integrity without transform → not `dock_transform_disagree` (missing transform is another path).
4. **F47-S04** Integrity without robot pose → rule 1 does not fire as away.
5. **F47-S05** Exactly 80 cm docked distance → away (inclusive equality).
6. **F47-S06** Exactly 150 cm charger disagree → disagree (inclusive equality).
7. **F47-S07** 79 cm docked distance → ok for rule 1.
8. **F47-S08** 149 cm charger disagree → ok for rule 2.
9. **F47-S09** Several live chargers: nearest counts for rule 1.
10. **F47-S10** Weak forced rematch (`confidence` < threshold) → recovery like integrity fail (F11 entry).
11. **F47-S11** `scan_if_needed=False` + cached good confidence → no forced F11 for F47 alone (approach without scan stays lightweight).
12. **F47-S12** Nav timeout alone → no F47 scan (policy).
13. **F47-S13** F46 probe fail alone → no F47 scan (policy).
14. **F47-S14** Cancel during F11 after integrity fail → cancelled, stop (F11 behavior).
15. **F47-S15** F11 timeout after integrity fail → fail; old transform stays empty/not restored.
16. **F47-S16** Unknown robot status string → rule 1 not docked.
17. **F47-S17** Identity transform + same charger position → ok.
18. **F47-S18** Charging flag counts like docked for rule 1.
19. **F47-S19** Compute without live map → bad_request/ComputeError.
20. **F47-S20** Compute without golden on transform check → rule 2 skipped, no crash.
21. **F47-S21** Parallel second ensure_match during F11 → serialized/rejected like F11.
22. **F47-S22** Constants `DEFAULT_SESSION_DOCKED_AWAY_CM==80`, `DEFAULT_SESSION_DOCK_DISAGREE_CM==150`.
23. **F47-S23** Reason strings stable: `docked_pose_away_from_charger`, `dock_transform_disagree`, `weak_after_forced_rematch`.
24. **F47-S24** Integrity ok does not replace a low confidence (rematch result stays authoritative).
25. **F47-S25** Catalog 10+25 and coverage linked.

### Coverage

```text
F47-G01…G10 / S01…S25 ← tests/katalog/f47_session_integrity.py
```

---

## Counts (target)

| Feature | Good | Bad | Total |
|---------|-----:|----:|------:|
| F01 Golden map | 10 | 25 | 35 |
| F02 Rooms | 10 | 25 | 35 |
| F03 Shape→rectangle | 10 | 25 | 35 |
| F04 Matching | 10 | 25 | 35 |
| F05 Live pose | 10 | 25 | 35 |
| F06 Zone approach | 10 | 25 | 35 |
| F07 Point approach | 10 | 25 | 35 |
| F08 Drive+clean | 10 | 25 | 35 |
| F09 Workflows | 10 | 25 | 35 |
| F10 HA wiring | 10 | 25 | 35 |
| F11 Scan until matchable | 10 | 25 | 35 |
| F12 Live view/overlay | 10 | 25 | 35 |
| F13 Click-GoTo | 10 | 25 | 35 |
| F14 Live rerouting | 10 | 25 | 35 |
| F15 Robot footprint | 10 | 25 | 35 |
| F16 Waypoint spacing | 10 | 25 | 35 |
| F17 Rolling carrot | 10 | 25 | 35 |
| F18 Previous golden / revert | 10 | 25 | 35 |
| F19 Offset and missions | 10 | 25 | 35 |
| F20 Polygon points and edit-hold | 10 | 25 | 35 |
| F24 Room zone heuristic | 10 | 25 | 35 |
| F25 No-go rooms | 10 | 25 | 35 |
| F26 GPU match (optional HTTP) | 10 | 25 | 35 |
| F27 GPU particle filter | 10 | 25 | 35 |
| F28 Particle-filter internals | 10 | 25 | 35 |
| F29 Ground-truth scorer | 10 | 25 | 35 |
| F30 Bedroom-partial GT | 10 | 25 | 35 |
| F31 Live+golden routing fusion | 10 | 25 | 35 |
| F32 Golden-update tab | 10 | 25 | 35 |
| F33 Mission track / card UX | 10 | 25 | 35 |
| F34 Card main areas / pause | 10 | 25 | 35 |
| F35 Busy spinner / action status | 10 | 25 | 35 |
| F36 Asset session FSM | 10 | 25 | 35 |
| F37 Mission controller FSM | 10 | 25 | 35 |
| F38 Voice / dock / Valetudo retry | 10 | 25 | 35 |
| F39 Immediate stop / match-drift reroute | 10 | 25 | 35 |
| F40 RobotIO | 10 | 25 | 35 |
| F41 Robot bridge | 10 | 25 | 35 |
| F42 Brain API | 10 | 25 | 35 |
| F43 Thin integration proxy | 10 | 25 | 35 |
| F44 Live match throttle | 10 | 25 | 35 |
| F45 Zone coverage | 10 | 25 | 35 |
| F46 Golden probe / sticky | 10 | 25 | 35 |
| F47 Session integrity / F11 entry | 10 | 25 | 35 |
| **Total** | **440** | **1100** | **1540** |

---

## Examples in the preferred style

### Feature zone approach (F06)
- **Good:** An existing zone should be approached as a target coordinate. → `F06-G01`
- **Bad:** The zone does not exist in golden/room data. → `F06-S01`
- **Good:** We can find a path to the zone. → `F06-G02`
- **Bad:** No path can be found. → `F06-S02`

### Feature point approach (F07)
- **Good:** Point lies in the reachable area. → `F07-G01`
- **Bad:** Point does not lie in the reachable area. → `F07-S01`

---

## Implementation notes

1. Tie test names to IDs, e.g. `test_f06_g01_navigate_existing_room`, `test_f06_s01_unknown_room`.
2. Pure geometry/match/path first as unit tests; HA flows as integration tests.
3. Lock policy cases (fallback path, soft warnings) in code and update the catalog entry.
4. Progress: check off each ID until coverage goals are met.
