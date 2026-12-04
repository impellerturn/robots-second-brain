#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONT="${ROOT}/frontend"
if [[ ! -d "${FRONT}/node_modules" ]]; then
  echo "Missing frontend/node_modules. Run:" >&2
  echo "  ${ROOT}/scripts/bootstrap_frontend_test_env.sh" >&2
  exit 1
fi
cd "${FRONT}"
exec npm run test:unit -- "$@"
