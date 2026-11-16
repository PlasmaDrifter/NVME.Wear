#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="ssd-wear-tracker.service"
USER_SYSTEMD_DIR="${HOME}/.config/systemd/user"

echo "Installing SSD Wear Tracker as a systemd user service..."

mkdir -p "${USER_SYSTEMD_DIR}"
cp "${SCRIPT_DIR}/${SERVICE_NAME}" "${USER_SYSTEMD_DIR}/${SERVICE_NAME}"

systemctl --user daemon-reload
systemctl --user enable "${SERVICE_NAME}"
systemctl --user restart "${SERVICE_NAME}"

echo ""
echo "Installation complete!"
echo "Service status:"
systemctl --user status "${SERVICE_NAME}" --no-pager || true

echo ""
echo "Dashboard is available at: http://127.0.0.1:8780"
