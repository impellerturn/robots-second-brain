#!/usr/bin/env bash
# No soft-skip: missing Playwright/browser aborts.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONT="${ROOT}/frontend"
if [[ ! -d "${FRONT}/node_modules" ]]; then
  echo "Missing frontend/node_modules. Run:" >&2
  echo "  ${ROOT}/scripts/bootstrap_frontend_test_env.sh" >&2
  exit 1
fi
if ! "${FRONT}/node_modules/.bin/playwright" --version >/dev/null 2>&1; then
  echo "Playwright missing in frontend env." >&2
  exit 2
fi
# Keep install + run on the same host-platform override (Ubuntu 26 fallback).
export PLAYWRIGHT_HOST_PLATFORM_OVERRIDE="${PLAYWRIGHT_HOST_PLATFORM_OVERRIDE:-ubuntu24.04-x64}"
cd "${FRONT}"
exec npm run test:e2e -- "$@"
