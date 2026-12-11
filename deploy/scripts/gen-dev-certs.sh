#!/usr/bin/env bash
# Self-signed TLS material for the brain container (lab / LAN).
# For production, replace with your own CA-signed certs in deploy/certs/.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CERT_DIR="${ROOT}/certs"
mkdir -p "${CERT_DIR}"
HOST="${1:-videostreamdetector}"
openssl req -x509 -newkey rsa:4096 -sha256 -days 825 -nodes \
  -keyout "${CERT_DIR}/privkey.pem" \
  -out "${CERT_DIR}/fullchain.pem" \
  -subj "/CN=${HOST}" \
  -addext "subjectAltName=DNS:${HOST},DNS:localhost,IP:127.0.0.1,IP:192.168.6.249"
chmod 600 "${CERT_DIR}/privkey.pem"
echo "Wrote ${CERT_DIR}/fullchain.pem and privkey.pem (CN=${HOST})"
