import shutil
import subprocess
import time
from typing import Dict, List, Optional, Any
from config import DEFAULT_WEAR_WARNING_PCT, DEFAULT_WEAR_CRITICAL_PCT, DEFAULT_SPARE_WARNING_PCT

class SSDAnalyzer:
    """Analyzes SSD telemetry to calculate write velocities, wear rates, and lifespan projections."""

    def __init__(self, storage):
        self.storage = storage

    def _notify(self, severity: str, title: str, message: str):
        """Sends native desktop notification if notify-send is installed."""
        if shutil.which("notify-send"):
            urgency = "critical" if severity == "critical" else "normal"
            try:
                subprocess.run(
                    ["notify-send", "-u", urgency, "-a", "SSD Wear Tracker", title, message],
                    check=False
                )
            except Exception:
                pass

    def analyze_drive(self, drive_info: Dict[str, Any], latest_snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Performs analytical assessment on an SSD's current state and historical progression."""
        serial = drive_info["serial"]
        if not latest_snapshot:
            latest_snapshot = self.storage.get_latest_snapshot(serial)

        if not latest_snapshot:
            return {
                "serial": serial,
                "has_data": False,
            }

        now = int(time.time())
        rated_tbw = drive_info.get("user_tbw_override") or drive_info.get("rated_tbw") or 600.0
        total_tbw = latest_snapshot.get("total_tbw", 0.0)
        total_bytes_written = latest_snapshot.get("total_bytes_written", 0)
        percent_used = latest_snapshot.get("percent_used", 0.0)
        endurance_remaining_pct = latest_snapshot.get("endurance_remaining_pct", max(0.0, 100.0 - percent_used))
        poh = latest_snapshot.get("power_on_hours", 1)
        avail_spare = latest_snapshot.get("avail_spare_pct", 100.0)
        temp_c = latest_snapshot.get("temperature_c", 0.0)

        # 1. Lifetime average write velocity
        lifetime_hours = max(1, poh)
        lifetime_gb_per_hour = (total_bytes_written / (1024 ** 3)) / lifetime_hours
        lifetime_gb_per_day = lifetime_gb_per_hour * 24.0

        # 2. Windowed recent write velocities (last 24 hours, last 7 days, last 30 days)
        # Discard any corrupted 0-byte snapshots if drive has valid write history
        def valid_snapshots(snaps):
            if not snaps:
                return []
            has_positive = any(s.get("total_bytes_written", 0) > 0 for s in snaps)
            if has_positive:
                return [s for s in snaps if s.get("total_bytes_written", 0) > 0]
            return snaps

        snapshots_24h = valid_snapshots(self.storage.get_history(serial, start_time=now - 86400))
        snapshots_7d = valid_snapshots(self.storage.get_history(serial, start_time=now - (7 * 86400)))
        snapshots_30d = valid_snapshots(self.storage.get_history(serial, start_time=now - (30 * 86400)))

        recent_gb_per_day = None
        if len(snapshots_24h) >= 2:
            first_s = snapshots_24h[0]
            last_s = snapshots_24h[-1]
            time_delta_sec = last_s["timestamp"] - first_s["timestamp"]
            if time_delta_sec > 1800: # at least 30 min of data
                bytes_delta = max(0, last_s["total_bytes_written"] - first_s["total_bytes_written"])
                calc_rate = round((bytes_delta / (1024 ** 3)) * (86400.0 / time_delta_sec), 2)
                # Physical hardware sanity check: Max theoretical 4-lane PCIe 4.0 is ~7 GB/s (~604,800 GB/day)
                if calc_rate < 600000:
                    recent_gb_per_day = calc_rate
        elif len(snapshots_7d) >= 2:
            first_s = snapshots_7d[0]
            last_s = snapshots_7d[-1]
            time_delta_sec = last_s["timestamp"] - first_s["timestamp"]
            if time_delta_sec > 3600:
                bytes_delta = max(0, last_s["total_bytes_written"] - first_s["total_bytes_written"])
                calc_rate = round((bytes_delta / (1024 ** 3)) * (86400.0 / time_delta_sec), 2)
                if calc_rate < 600000:
                    recent_gb_per_day = calc_rate

        rolling_30d_gb_day = None
        if len(snapshots_30d) >= 2:
            first_30 = snapshots_30d[0]
            last_30 = snapshots_30d[-1]
            td_30 = last_30["timestamp"] - first_30["timestamp"]
            if td_30 > 1800:
                b_delta_30 = max(0, last_30["total_bytes_written"] - first_30["total_bytes_written"])
                calc_rate_30 = round((b_delta_30 / (1024 ** 3)) * (86400.0 / td_30), 2)
                if calc_rate_30 < 600000:
                    rolling_30d_gb_day = calc_rate_30

        if rolling_30d_gb_day is None:
            rolling_30d_gb_day = recent_gb_per_day if recent_gb_per_day is not None else round(lifetime_gb_per_day, 2)

        active_burn_rate_gb_day = recent_gb_per_day if recent_gb_per_day is not None else round(lifetime_gb_per_day, 2)

        # Trend comparison: Active write pace vs 30-day rolling baseline
        trend_direction = "steady"
        trend_pct = 0.0
        trend_delta = round(active_burn_rate_gb_day - rolling_30d_gb_day, 2)
        if rolling_30d_gb_day > 0.05:
            trend_pct = round(((active_burn_rate_gb_day - rolling_30d_gb_day) / rolling_30d_gb_day) * 100.0, 1)
            if trend_pct > 10.0:
                trend_direction = "up"
            elif trend_pct < -10.0:
                trend_direction = "down"
            else:
                trend_direction = "steady"
        elif active_burn_rate_gb_day > 1.0:
            trend_direction = "up"
            trend_pct = 100.0

        if trend_direction == "up":
            trend_label = f"+{abs(trend_pct):.0f}% vs 30d avg"
        elif trend_direction == "down":
            trend_label = f"-{abs(trend_pct):.0f}% vs 30d avg"
        else:
            trend_label = "Steady vs 30d avg"

        # 3. Lifespan projections
        remaining_tbw = max(0.0, rated_tbw - total_tbw)
        pct_tbw_consumed = round((total_tbw / rated_tbw) * 100.0, 1) if rated_tbw > 0 else 0.0

        projected_days_left = None
        projected_lifespan_text = "Calculating..."

        if endurance_remaining_pct <= 0 or (rated_tbw > 0 and total_tbw >= rated_tbw):
            projected_days_left = 0
            projected_lifespan_text = "Exceeded rated TBW"
        elif active_burn_rate_gb_day > 0.01:
            # Estimate remaining days based on remaining rated TBW
            remaining_gb = remaining_tbw * 1024.0
            projected_days_left = int(remaining_gb / active_burn_rate_gb_day)

            years = projected_days_left // 365
            months = (projected_days_left % 365) // 30
            days = (projected_days_left % 365) % 30

            parts = []
            if years > 0:
                parts.append(f"{years} yr{'s' if years != 1 else ''}")
            if months > 0 and years < 5:
                parts.append(f"{months} mo{'s' if months != 1 else ''}")
            if years == 0 and months == 0:
                parts.append(f"{days} day{'s' if days != 1 else ''}")

            projected_lifespan_text = f"~{' '.join(parts)} remaining"
        else:
            projected_lifespan_text = "Virtually indefinite"

        # 4. Check for alerts
        self._check_alerts(drive_info, latest_snapshot, percent_used, avail_spare, temp_c)

        return {
            "serial": serial,
            "model": drive_info.get("model"),
            "device_node": drive_info.get("device_node"),
            "interface": drive_info.get("interface"),
            "size_bytes": drive_info.get("size_bytes"),
            "capacity_gb": round(drive_info.get("size_bytes", 0) / (1024 ** 3), 1),
            "rated_tbw": rated_tbw,
            "total_tbw": round(total_tbw, 2),
            "total_tbr": round(latest_snapshot.get("total_tbr", 0.0), 2),
            "pct_tbw_consumed": pct_tbw_consumed,
            "remaining_tbw": round(remaining_tbw, 2),
            "percent_used": percent_used,
            "endurance_remaining_pct": endurance_remaining_pct,
            "avail_spare_pct": avail_spare,
            "temperature_c": temp_c,
            "power_on_hours": poh,
            "power_on_days": round(poh / 24.0, 1),
            "power_on_years": round(poh / 8760.0, 2),
            "active_burn_rate_gb_day": active_burn_rate_gb_day,
            "rolling_30d_burn_rate_gb_day": rolling_30d_gb_day,
            "lifetime_burn_rate_gb_day": round(lifetime_gb_per_day, 2),
            "trend_direction": trend_direction,
            "trend_pct": trend_pct,
            "trend_delta_gb_day": trend_delta,
            "trend_label": trend_label,
            "projected_days_left": projected_days_left,
            "projected_lifespan_text": projected_lifespan_text,
            "is_exceeded": projected_days_left == 0,
            "smart_status": latest_snapshot.get("smart_status", "Healthy"),
            "last_updated": latest_snapshot.get("timestamp"),
        }

    def _check_alerts(self, drive_info: Dict[str, Any], snapshot: Dict[str, Any], wear_pct: float, spare_pct: float, temp_c: float):
        serial = drive_info["serial"]
        model = drive_info.get("model", "SSD")
        dev = drive_info.get("device_node", "")

        if wear_pct >= DEFAULT_WEAR_CRITICAL_PCT:
            msg = f"{model} ({dev}) has consumed {wear_pct}% of endurance (critical wear)."
            if self.storage.save_alert(serial, "critical", msg):
                self._notify("critical", "SSD Critical Wear Alert", msg)
        elif wear_pct >= DEFAULT_WEAR_WARNING_PCT:
            msg = f"{model} ({dev}) has reached {wear_pct}% wear level."
            if self.storage.save_alert(serial, "warning", msg):
                self._notify("warning", "SSD Wear Warning", msg)

        if spare_pct <= DEFAULT_SPARE_WARNING_PCT:
            msg = f"{model} ({dev}) available spare blocks dropped to {spare_pct}%."
            if self.storage.save_alert(serial, "critical", msg):
                self._notify("critical", "SSD Low Spare Blocks", msg)

        if temp_c >= 70.0:
            msg = f"{model} ({dev}) temperature reached {temp_c} C."
            if self.storage.save_alert(serial, "warning", msg):
                self._notify("warning", "SSD High Temperature Alert", msg)
