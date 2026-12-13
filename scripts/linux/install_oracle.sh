#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
cd "${APP_DIR}"

RAW_ARCH="$(uname -m)"
case "${RAW_ARCH}" in
  aarch64|arm64) ARCH="arm64" ;;
  x86_64|amd64) ARCH="amd64" ;;
  *) ARCH="${RAW_ARCH}" ;;
esac

TOTAL_RAM_MB="$(awk '/MemTotal:/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 1024)"
CPU_COUNT="$(nproc 2>/dev/null || echo 1)"

echo "=================================================="
echo "  Earn for Me AI - Oracle Cloud Linux Setup"
echo "=================================================="
echo "Detected arch: ${ARCH} | CPUs: ${CPU_COUNT} | RAM: ${TOTAL_RAM_MB} MB"

if [[ "${ARCH}" == "amd64" && "${TOTAL_RAM_MB}" -le 1280 ]]; then
  echo "[WARN] Small 1GB AMD64 Micro VM detected (VM.Standard.E2.1.Micro)."
  echo "       Browser automation will stay disabled locally; keep concurrency=1 and add a 2G swapfile."
fi

if command -v python3 >/dev/null 2>&1; then
  PYTHONPATH=src python3 -m freelancing_agency.workers.oracle_worker --inspect-arch || true
fi

if [[ "${CONFIRM_ORACLE_INSTALL:-}" != "yes" ]]; then
  echo ""
  echo "[DRY-RUN] Review architecture & Always Free bounds above."
  echo "Re-run with CONFIRM_ORACLE_INSTALL=yes ./scripts/linux/install_oracle.sh to install/start services."
  exit 0
fi

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "[INFO] Created .env from .env.example. Populate secrets before starting production workloads."
fi

docker compose build
docker compose up -d

if command -v systemctl >/dev/null 2>&1 && [[ -d /etc/systemd/system ]]; then
  sudo cp infrastructure/oracle/earn-for-me-ai.service /etc/systemd/system/earn-for-me-ai.service
  sudo sed -i "s|/opt/earn-for-me-ai|${APP_DIR}|g" /etc/systemd/system/earn-for-me-ai.service
  sudo systemctl daemon-reload
  sudo systemctl enable --now earn-for-me-ai.service
fi

echo "[SUCCESS] Oracle Cloud Always Free stack started."
