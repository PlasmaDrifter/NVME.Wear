import json
import logging
import sqlite3
import time
from typing import Dict, List, Optional, Any
from pathlib import Path
from config import DB_PATH, KNOWN_TBW_RATINGS

logger = logging.getLogger("ssd_wear_tracker")

class Storage:
    """SQLite storage manager for SSD telemetry, historical samples, and alerts."""

    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS drives (
                    serial TEXT PRIMARY KEY,
                    model TEXT NOT NULL,
                    device_node TEXT NOT NULL,
                    interface TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    rated_tbw REAL,
                    user_tbw_override REAL,
                    first_seen INTEGER NOT NULL,
                    last_seen INTEGER NOT NULL
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    drive_serial TEXT NOT NULL,
                    timestamp INTEGER NOT NULL,
                    percent_used REAL NOT NULL,
                    endurance_remaining_pct REAL NOT NULL,
                    total_bytes_written INTEGER NOT NULL,
                    total_tbw REAL NOT NULL,
                    total_bytes_read INTEGER NOT NULL,
                    total_tbr REAL NOT NULL,
                    temperature_c REAL NOT NULL,
                    power_on_hours INTEGER NOT NULL,
                    avail_spare_pct REAL NOT NULL,
                    reallocated_sectors INTEGER NOT NULL,
                    smart_status TEXT NOT NULL,
                    FOREIGN KEY(drive_serial) REFERENCES drives(serial)
                )
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_snapshots_serial_time
                ON snapshots(drive_serial, timestamp)
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    drive_serial TEXT NOT NULL,
                    timestamp INTEGER NOT NULL,
                    severity TEXT NOT NULL,
                    message TEXT NOT NULL,
                    acknowledged INTEGER DEFAULT 0
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS hdd_status (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    data_json TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                )
            """)
            conn.commit()

    def save_drive_and_snapshot(self, data: Dict[str, Any]):
        """Persists drive details and a new point-in-time snapshot."""
        serial = data.get("serial")
        if not serial:
            return

        written_bytes = data.get("total_bytes_written", 0)
        latest = self.get_latest_snapshot(serial)

        # Safety Guard: Never record a corrupt 0-byte snapshot if previous valid data exists
        if written_bytes <= 0 and latest and latest.get("total_bytes_written", 0) > 0:
            logger.warning(f"Rejected invalid 0-byte snapshot for {serial} (previous: {latest.get('total_bytes_written')} bytes)")
            return

        now = int(time.time())
        model = data.get("model", "Unknown")
        device_node = data.get("device_node", "N/A")
        interface = data.get("interface", "Unknown")
        size_bytes = data.get("size_bytes", 0)

        # Determine rated TBW from known catalog or drive capacity heuristics
        default_tbw = KNOWN_TBW_RATINGS.get(model)
        if default_tbw is None:
            size_gb = size_bytes / (1024 ** 3)
            if size_gb >= 3500:
                default_tbw = 1600.0
            elif size_gb >= 1800:
                default_tbw = 1000.0
            elif size_gb >= 900:
                default_tbw = 600.0
            elif size_gb >= 450:
                default_tbw = 300.0
            else:
                default_tbw = 150.0

        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO drives (serial, model, device_node, interface, size_bytes, rated_tbw, first_seen, last_seen)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(serial) DO UPDATE SET
                    device_node = excluded.device_node,
                    last_seen = excluded.last_seen
            """, (serial, model, device_node, interface, size_bytes, default_tbw, now, now))

            latest = self.get_latest_snapshot(serial)
            if latest and (now - latest.get("timestamp", 0)) < 1800:
                cursor.execute("""
                    UPDATE snapshots SET
                        percent_used = ?, endurance_remaining_pct = ?,
                        total_bytes_written = ?, total_tbw = ?, total_bytes_read = ?, total_tbr = ?,
                        temperature_c = ?, power_on_hours = ?, avail_spare_pct = ?, reallocated_sectors = ?, smart_status = ?,
                        timestamp = ?
                    WHERE id = ?
                """, (
                    data.get("percent_used", 0.0),
                    data.get("endurance_remaining_pct", 100.0),
                    data.get("total_bytes_written", 0),
                    data.get("total_tbw", 0.0),
                    data.get("total_bytes_read", 0),
                    data.get("total_tbr", 0.0),
                    data.get("temperature_c", 0.0),
                    data.get("power_on_hours", 0),
                    data.get("avail_spare_pct", 100.0),
                    data.get("reallocated_sectors", 0),
                    data.get("smart_status", "Healthy"),
                    now,
                    latest["id"]
                ))
            else:
                cursor.execute("""
                    INSERT INTO snapshots (
                        drive_serial, timestamp, percent_used, endurance_remaining_pct,
                        total_bytes_written, total_tbw, total_bytes_read, total_tbr,
                        temperature_c, power_on_hours, avail_spare_pct, reallocated_sectors, smart_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    serial, now,
                    data.get("percent_used", 0.0),
                    data.get("endurance_remaining_pct", 100.0),
                    data.get("total_bytes_written", 0),
                    data.get("total_tbw", 0.0),
                    data.get("total_bytes_read", 0),
                    data.get("total_tbr", 0.0),
                    data.get("temperature_c", 0.0),
                    data.get("power_on_hours", 0),
                    data.get("avail_spare_pct", 100.0),
                    data.get("reallocated_sectors", 0),
                    data.get("smart_status", "Healthy")
                ))
            conn.commit()

    def get_all_drives(self) -> List[Dict[str, Any]]:
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM drives ORDER BY device_node ASC")
            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    def get_drive(self, serial: str) -> Optional[Dict[str, Any]]:
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM drives WHERE serial = ?", (serial,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def update_drive_override(self, serial: str, user_tbw: float):
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE drives SET user_tbw_override = ? WHERE serial = ?
            """, (user_tbw, serial))
            conn.commit()

    def get_latest_snapshot(self, serial: str) -> Optional[Dict[str, Any]]:
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM snapshots WHERE drive_serial = ? ORDER BY timestamp DESC LIMIT 1
            """, (serial,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_history(self, serial: str, start_time: int = 0) -> List[Dict[str, Any]]:
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM snapshots 
                WHERE drive_serial = ? AND timestamp >= ? 
                ORDER BY timestamp ASC
            """, (serial, start_time))
            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    def get_daily_history(self, serial: str, start_time: int = 0) -> List[Dict[str, Any]]:
        """Returns at most one consolidated snapshot per calendar day (the day's latest reading)."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM snapshots 
                WHERE id IN (
                    SELECT MAX(id) FROM snapshots 
                    WHERE drive_serial = ? AND timestamp >= ? 
                    GROUP BY date(timestamp, 'unixepoch', 'localtime')
                )
                ORDER BY timestamp ASC
            """, (serial, start_time))
            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    def save_alert(self, drive_serial: str, severity: str, message: str) -> bool:
        now = int(time.time())
        with self._get_conn() as conn:
            cursor = conn.cursor()
            # Avoid duplicate unacknowledged identical messages in the last 24h
            cursor.execute("""
                SELECT id FROM alerts 
                WHERE drive_serial = ? AND message = ? AND acknowledged = 0 AND timestamp > ?
            """, (drive_serial, message, now - 86400))
            if cursor.fetchone():
                return False

            cursor.execute("""
                INSERT INTO alerts (drive_serial, timestamp, severity, message, acknowledged)
                VALUES (?, ?, ?, ?, 0)
            """, (drive_serial, now, severity, message))
            conn.commit()
            return True

    def get_active_alerts(self) -> List[Dict[str, Any]]:
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT a.*, d.model, d.device_node 
                FROM alerts a
                LEFT JOIN drives d ON a.drive_serial = d.serial
                WHERE a.acknowledged = 0
                ORDER BY a.timestamp DESC
            """)
            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    def acknowledge_alert(self, alert_id: int):
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE alerts SET acknowledged = 1 WHERE id = ?", (alert_id,))
            conn.commit()

    def save_hdds(self, hdds: List[Dict[str, Any]]):
        """Persists the latest collected HDD telemetry and timestamps it."""
        now = int(time.time())
        for h in hdds:
            h["last_updated"] = now
        data_str = json.dumps(hdds)
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO hdd_status (id, data_json, updated_at)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    data_json = excluded.data_json,
                    updated_at = excluded.updated_at
            """, (data_str, now))
            conn.commit()

    def get_cached_hdds(self) -> List[Dict[str, Any]]:
        """Retrieves cached HDD SMART telemetry without waking or querying drives."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT data_json FROM hdd_status WHERE id = 1")
            row = cursor.fetchone()
            if row and row["data_json"]:
                try:
                    return json.loads(row["data_json"])
                except Exception:
                    return []
            return []
