#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

export PYTHONUNBUFFERED=1
export SSD_TRACKER_HOST="${SSD_TRACKER_HOST:-127.0.0.1}"
export SSD_TRACKER_PORT="${SSD_TRACKER_PORT:-8780}"

echo "Starting SSD Wear Tracker on http://${SSD_TRACKER_HOST}:${SSD_TRACKER_PORT}..."
exec python3 app.py
