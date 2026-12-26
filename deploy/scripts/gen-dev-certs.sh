#!/usr/bin/env bash
# Self-signed TLS material for the brain container (lab / LAN).
# For production, replace with your own CA-signed certs in deploy/certs/.
#
# Usage: gen-dev-certs.sh [hostname] [lan-ip]
# Defaults are documentation placeholders, not a real machine.
# 192.0.2.10 is from the TEST-NET-1 range reserved for examples (RFC 5737).
# Example: ./scripts/gen-dev-certs.sh brain.example 192.0.2.10
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CERT_DIR="${ROOT}/certs"
mkdir -p "${CERT_DIR}"
HOST="${1:-brain.example}"
LAN_IP="${2:-192.0.2.10}"
openssl req -x509 -newkey rsa:4096 -sha256 -days 825 -nodes \
  -keyout "${CERT_DIR}/privkey.pem" \
  -out "${CERT_DIR}/fullchain.pem" \
  -subj "/CN=${HOST}" \
  -addext "subjectAltName=DNS:${HOST},DNS:localhost,IP:127.0.0.1,IP:${LAN_IP}"
chmod 600 "${CERT_DIR}/privkey.pem"
echo "Wrote ${CERT_DIR}/fullchain.pem and privkey.pem (CN=${HOST}, IP=${LAN_IP})"
