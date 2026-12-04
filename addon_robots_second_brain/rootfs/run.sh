#!/usr/bin/env sh
set -e
export PYTHONPATH="/opt/rsb:${PYTHONPATH:-}"
exec python3 /opt/rsb/run.py
