#!/usr/bin/env bash
# Local feature E2E for F01–F11: HA FakeApi journeys + Lovelace card harness.
# Does NOT connect to a real robot or production Home Assistant.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"

echo "== Feature E2E: HA coordinator journeys (FakeValetudoApi) =="
"${ROOT}/scripts/run_ha_tests.sh" tests/ha/e2e "$@"

echo
echo "== Feature E2E: Lovelace card (Playwright harness) =="
if [[ ! -d "${ROOT}/frontend/node_modules" ]]; then
  echo "Missing frontend/node_modules. Run:" >&2
  echo "  ${ROOT}/scripts/bootstrap_frontend_test_env.sh" >&2
  exit 1
fi
export PLAYWRIGHT_HOST_PLATFORM_OVERRIDE="${PLAYWRIGHT_HOST_PLATFORM_OVERRIDE:-ubuntu24.04-x64}"
cd "${ROOT}/frontend"
npx playwright test tests/e2e/features.spec.js "$@"

echo
echo "Feature E2E OK (local fakes only — no robot/HA deploy)."
