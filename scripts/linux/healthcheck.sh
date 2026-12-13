#!/usr/bin/env bash
set -euo pipefail

URL="${1:-http://127.0.0.1:8080/health}"
curl -fsSL "${URL}"
echo ""
if command -v docker >/dev/null 2>&1; then
  docker compose ps || true
fi
