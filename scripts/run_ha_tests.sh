#!/usr/bin/env bash
# Integration tests that need the Home Assistant test harness (.venv-ha).
# No --skip-ha: missing pytest-homeassistant aborts with an error.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="${ROOT}/.venv-ha"
REQ="${ROOT}/requirements-ha-test.txt"

cd "${ROOT}"

if [[ ! -x "${VENV}/bin/python" ]]; then
  echo "Missing ${VENV}. Bootstrap first:" >&2
  echo "  ${ROOT}/scripts/bootstrap_ha_test_venv.sh" >&2
  exit 1
fi

# shellcheck disable=SC1091
source "${VENV}/bin/activate"

if ! python -c "import pytest_homeassistant" 2>/dev/null; then
  echo "pytest-homeassistant missing in ${VENV}. Re-run:" >&2
  echo "  ${ROOT}/scripts/bootstrap_ha_test_venv.sh" >&2
  echo "(installs ${REQ})" >&2
  exit 2
fi

export PYTHONPATH="${ROOT}/custom_components:${ROOT}${PYTHONPATH:+:${PYTHONPATH}}"
exec python -m pytest -m ha "$@"
