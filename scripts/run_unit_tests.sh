#!/usr/bin/env bash
# Unit + katalog tests without Home Assistant.
# Passes --skip-ha explicitly so missing pytest-homeassistant does not abort.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="${ROOT}/.venv"
REQ="${ROOT}/requirements-test.txt"
PY="${PYTHON:-python3}"

cd "${ROOT}"

if [[ ! -d "${VENV}" ]]; then
  "${PY}" -m venv "${VENV}"
fi

# shellcheck disable=SC1091
source "${VENV}/bin/activate"
python -m pip install -q -r "${REQ}"
export PYTHONPATH="${ROOT}/custom_components:${ROOT}${PYTHONPATH:+:${PYTHONPATH}}"
exec python -m pytest --skip-ha "$@"
