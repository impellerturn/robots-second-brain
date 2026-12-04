#!/usr/bin/env bash
# Create / refresh repo-local frontend test deps (frontend/node_modules only).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONT="${ROOT}/frontend"

cd "${FRONT}"
npm install

# Ubuntu 26.04 (resolute) is not in Playwright's DOWNLOAD_PATHS yet — fall back to
# the ubuntu24.04-x64 Chromium build (same linux zip as 22/24).
export PLAYWRIGHT_HOST_PLATFORM_OVERRIDE="${PLAYWRIGHT_HOST_PLATFORM_OVERRIDE:-ubuntu24.04-x64}"
npx playwright install chromium

echo
echo "Frontend test env ready: ${FRONT}/node_modules"
echo "  PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=${PLAYWRIGHT_HOST_PLATFORM_OVERRIDE}"
echo "  ${ROOT}/scripts/run_frontend_unit_tests.sh"
echo "  ${ROOT}/scripts/run_frontend_e2e_tests.sh"
