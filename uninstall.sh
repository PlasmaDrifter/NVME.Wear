#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="ssd-wear-tracker.service"
USER_SYSTEMD_DIR="${HOME}/.config/systemd/user"

echo "Uninstalling SSD Wear Tracker systemd user service..."

if systemctl --user is-active --quiet "${SERVICE_NAME}" 2>/dev/null; then
    systemctl --user stop "${SERVICE_NAME}"
fi

if systemctl --user is-enabled --quiet "${SERVICE_NAME}" 2>/dev/null; then
    systemctl --user disable "${SERVICE_NAME}"
fi

rm -f "${USER_SYSTEMD_DIR}/${SERVICE_NAME}"
systemctl --user daemon-reload

echo "Service successfully removed."
