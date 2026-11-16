# SSD Wear Tracker

A local, lightweight monitoring application and web dashboard for tracking solid-state drive (SSD) endurance, wear leveling percentages, cumulative terabytes written (TBW), daily write velocities (burn rate), and estimated remaining lifespan.

---

## Key Features

- **Non-Root Telemetry Extraction**: Queries standard `org.freedesktop.UDisks2` system D-Bus interfaces directly without requiring `sudo` privileges or password prompts.
- **Multi-Protocol Architecture**: Supports NVMe (`org.freedesktop.UDisks2.NVMe.Controller`) and SATA SSDs (`org.freedesktop.UDisks2.Drive.Ata`). Automatically excludes spinning rotational mechanical hard drives.
- **Endurance & Wear Tracking**: Real-time wear percentage used, remaining life percentage, available spare reserve blocks, and raw SMART error logs.
- **Write Velocity & Lifespan Forecasting**: Calculates moving daily write burn rates (GB/day) and projects estimated lifespan until 100% endurance exhaustion or vendor warranty limit.
- **Historical Logging**: Persists telemetry snapshots to an embedded SQLite database (`~/.local/share/ssd-wear-tracker/wear_history.db`).
- **Interactive Dark Dashboard**: Responsive dashboard with SVG circular progress rings, status badges, and Chart.js historical trend graphs (24h, 7d, 30d, all-time).
- **Offline Self-Contained**: Bundled offline Chart.js library with zero external CDN dependencies.
- **Systemd User Service**: Runs in the background under user session with automated lifecycle scripts.

---

## Monitored Devices on This Machine

| Device Path | Model | Interface | Capacity | Current Wear Level | Total Written |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/dev/nvme0n1` | Crucial CT1000P3SSD8 | NVMe | 1 TB | 72% used (28% remaining) | ~154.4 TBW |
| `/dev/nvme1n1` | SPCC M.2 PCIe SSD | NVMe | 2 TB | 1% used (99% remaining) | ~38.1 TBW |
| `/dev/sdc` | Samsung SSD 860 EVO | SATA | 500 GB | 12% used (88% remaining) | ~1,766 TBW |

---

## Directory Structure

```
ssd-wear-tracker/
├── app.py                      # FastAPI application, background monitor, and REST API
├── collector.py                # UDisks2 D-Bus telemetry collector for NVMe and SATA SSDs
├── storage.py                  # SQLite database manager for drives, snapshots, and alerts
├── analyzer.py                 # Write burn rate and remaining lifespan projection engine
├── config.py                   # Dynamic configuration and manufacturer TBW database
├── requirements.txt            # Python dependencies
├── start.sh                    # Manual startup script
├── stop.sh                     # Service stopping script
├── install.sh                  # User systemd service installer
├── uninstall.sh                # User systemd service uninstaller
├── ssd-wear-tracker.service    # Systemd user unit definition
└── static/
    ├── index.html              # Responsive web dashboard UI
    └── chart.umd.min.js        # Offline Chart.js library
```

---

## Quick Start

### 1. Manual Launch
Run the application directly in your terminal:
```bash
./start.sh
```
Open your browser at: `http://127.0.0.1:8780`

### 2. Install as Background Service (Systemd User Service)
To keep the telemetry monitor running in the background across sessions:
```bash
./install.sh
```
Check status:
```bash
systemctl --user status ssd-wear-tracker.service
```
View live logs:
```bash
journalctl --user -u ssd-wear-tracker.service -f
```

### 3. Uninstall Background Service
```bash
./uninstall.sh
```

---

## API Endpoints

- `GET /api/status`: Returns current telemetry, wear analytics, and alerts for all connected SSDs.
- `GET /api/drives/{serial}/history?range_filter=7d`: Returns historical data points (supports `24h`, `7d`, `30d`, `all`).
- `POST /api/refresh`: Forces an immediate SMART poll and refreshes database snapshots.
- `POST /api/drives/{serial}/settings`: Sets a custom rated TBW override for a specific drive.
- `POST /api/alerts/{alert_id}/acknowledge`: Dismisses an active alert.
