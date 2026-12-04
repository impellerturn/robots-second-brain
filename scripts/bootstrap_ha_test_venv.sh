#!/usr/bin/env bash
# Create / refresh the repo-local HA test virtualenv (.venv-ha).
# Nothing is installed outside this repository.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="${ROOT}/.venv-ha"
REQ="${ROOT}/requirements-ha-test.txt"
PY="${PYTHON:-python3}"

cd "${ROOT}"

if [[ ! -f "${REQ}" ]]; then
  echo "missing ${REQ}" >&2
  exit 1
fi

if [[ ! -d "${VENV}" ]]; then
  echo "Creating ${VENV} with ${PY}"
  "${PY}" -m venv "${VENV}"
fi

# shellcheck disable=SC1091
source "${VENV}/bin/activate"
python -m pip install --upgrade pip
python -m pip install -r "${REQ}"

echo
echo "HA test env ready: ${VENV}"
echo "Run HA tests with:"
echo "  ${ROOT}/scripts/run_ha_tests.sh"
echo "Unit/katalog tests stay on .venv (no HA):"
echo "  ${ROOT}/scripts/run_unit_tests.sh"
