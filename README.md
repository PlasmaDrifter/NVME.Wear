# SSD Wear Tracker (NVME.Wear)

A local, lightweight storage telemetry monitor and dark web dashboard for tracking solid-state drive (SSD) endurance, flash wear leveling percentages, cumulative terabytes written (TBW), write velocity burn rates, and mechanical hard drive (HDD) SMART health diagnostics.

---

## Previews

### Solid-State Drives & Write Velocity Telemetry
![Solid-State Drives Dashboard](screenshots/dashboard-ssds.png)

### Mechanical Hard Drives & SMART Attribute Inspector
![Mechanical HDDs Dashboard](screenshots/dashboard-hdds.png)

---

## Key Features

- **Non-Root Telemetry Extraction**: Queries standard system `org.freedesktop.UDisks2` D-Bus interfaces directly without requiring `sudo` privileges or password prompts.
- **Multi-Protocol Hardware Support**:
  - **NVMe Controllers**: Reads native NVMe telemetry via `org.freedesktop.UDisks2.NVMe.Controller` (percentage used, available spare blocks, critical temperature, data units written/read).
  - **SATA Solid-State Drives**: Polls standard ATA SMART telemetry via `org.freedesktop.UDisks2.Drive.Ata` (SMART Attribute 241 written bytes, Attribute 231 SSD life left, spare blocks).
  - **Mechanical Hard Drives (HDDs)**: Dedicated SATA HDD monitoring panel with power-on hours, start-stop cycles, load/unload counts, reallocated sector counts (ID 5), pending sectors (ID 197), uncorrectable sectors (ID 198), and a complete tabular SMART attribute inspector.
- **Write Velocity & Burn Rate Analytics**:
  - Moving daily write burn rates (GB/day).
  - Dynamic 30-day rolling average write curves over time.
  - Active write pace trend detection: indicates whether current write activity is accelerating, decelerating, or steady relative to the 30-day baseline.
  - All-time lifetime write pace.
- **Endurance Runway & Write Budget Dashboard**:
  - Safe 5-year daily write allowance calculation against remaining rated TBW.
  - Next 1% wear milestone countdown (days/months/years remaining).
  - Warranty endurance horizon forecasting.
  - Over-provisioning indicators for drives operating beyond manufacturer warranty limits.
- **Automated 6-Hour Background Telemetry**:
  - Background daemon checks storage metrics on fixed 6-hour intervals (00:00, 06:00, 12:00, 18:00).
  - Daily data consolidation prevents duplicate chart points during manual refreshes.
  - Range filter persistence (`7d`, `14d`, `30d`, `all`) stored in browser local storage.
- **Offline & Self-Contained**:
  - Embedded SQLite database (`~/.local/share/ssd-wear-tracker/wear_history.db`).
  - Bundled offline Chart.js library with zero external CDN requests.
- **Systemd User Service Integration**:
  - Runs in user space via `systemd --user` with instant shutdown handling.

---

## Directory Structure

```
ssd-wear-tracker/
├── app.py                      # FastAPI web application, scheduler, and REST API
├── collector.py                # UDisks2 D-Bus collector for NVMe SSDs, SATA SSDs, and HDDs
├── storage.py                  # SQLite database manager for drives, snapshots, and alerts
├── analyzer.py                 # Write burn rate, 30-day trends, and lifespan projection engine
├── config.py                   # Dynamic configuration, interval settings, and TBW database
├── requirements.txt            # Python dependencies
├── start.sh                    # Manual foreground launch script
├── stop.sh                     # Service stopping script
├── install.sh                  # Systemd user service installer
├── uninstall.sh                # Systemd user service uninstaller
├── ssd-wear-tracker.service    # Systemd user service unit definition
├── screenshots/                # Dashboard interface screenshots
└── static/
    ├── index.html              # Responsive web dashboard UI
    ├── chart.umd.min.js        # Offline Chart.js library
    ├── favicon.svg             # SVG vector brand icon
    ├── favicon.png             # PNG raster icon
    └── favicon.ico             # Desktop and browser favicon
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
To keep the telemetry monitor running continuously in the background:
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

## Configuration

Environment variables can be set to adjust server parameters:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `SSD_TRACKER_HOST` | `127.0.0.1` | Web server listening address |
| `SSD_TRACKER_PORT` | `8780` | Web server listening port |
| `SSD_TRACKER_INTERVAL_HOURS` | `6` | Periodic background telemetry collection interval in hours |

---

## API Endpoints

- `GET /api/status`: Returns current telemetry, wear analytics, 30-day pace, and alerts across all connected drives.
- `GET /api/drives/{serial}/history?range_filter=7d`: Returns historical data points and 30-day rolling curves (supports `7d`, `14d`, `30d`, `all`).
- `GET /api/hdds`: Returns SMART telemetry for spinning mechanical hard drives.
- `POST /api/refresh`: Forces an immediate SMART poll and updates database snapshots.
- `POST /api/drives/{serial}/settings`: Sets a custom rated TBW override for a specific drive.
- `POST /api/alerts/{alert_id}/acknowledge`: Dismisses an active alert.
