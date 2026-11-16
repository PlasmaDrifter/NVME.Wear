#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${SSD_TRACKER_PORT:-8780}"

echo "Stopping SSD Wear Tracker on port ${PORT}..."

# Stop via systemd user service if active
if systemctl --user is-active --quiet ssd-wear-tracker.service 2>/dev/null; then
    echo "Stopping systemd service..."
    systemctl --user stop ssd-wear-tracker.service
fi

# Stop any lingering process
PID=$(lsof -ti :${PORT} 2>/dev/null || true)
if [ -n "${PID}" ]; then
    echo "Killing process ${PID} on port ${PORT}..."
    kill -TERM "${PID}" 2>/dev/null || true
    sleep 1
    kill -9 "${PID}" 2>/dev/null || true
fi

echo "SSD Wear Tracker stopped."
