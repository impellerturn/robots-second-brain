# Feature E2E (local, no robot / no deploy)

End-to-end journeys for **F01–F11** on this machine:

- **Backend:** `tests/ha/e2e/` with `pytest-homeassistant` + `FakeValetudoApi`
- **UI:** `frontend/tests/e2e/features.spec.js` with Playwright harness (fake WS)

No access to `homeassistant.lan`, no Valetudo host, no deploy.

## Run

```bash
./scripts/bootstrap_ha_test_venv.sh      # once
./scripts/bootstrap_frontend_test_env.sh # once
./scripts/run_feature_e2e.sh
```

## Coverage (journey → catalog)

| Feature | HA Journey | Card Journey | Catalog (examples) |
|---------|------------|--------------|---------------------|
| F01 Golden | `test_e2e_f01_golden_save_and_rollover` | save-golden path | F01-G01…G04, G10 |
| F02 Rooms | `test_e2e_f02_rooms_upsert_remove_set` | rooms chrome | F02-G01, G03, G05 |
| F03 Shapes | `test_e2e_f03_shape_to_live_rectangles` | — | F03-G01 |
| F04 Match | `test_e2e_f04_match_live_to_golden` | auto align, match % | F04-G01, G06 |
| F05 Pose | `test_e2e_f05_robot_pose_on_golden` | empty/golden chrome | F05-G01 |
| F06 Zone nav | `test_e2e_f06_navigate_to_room` + cancel | cancel button | F06-G01, G04 |
| F07 Point | `test_e2e_f07_single_waypoint_goto` | error chrome | F07-G03, G04 |
| F08 Clean | `test_e2e_f08_navigate_and_clean` | clean failure | F08-G01…G03 |
| F09 Workflow | `test_e2e_f09_post_map_workflow` | — | F09-G01, G02 |
| F10 Editor | `test_e2e_f10_editor_payload_shape` | editor WS | F10 |
| F11 Scan | `test_e2e_f11_scan_until_matchable` | — | F11 |
