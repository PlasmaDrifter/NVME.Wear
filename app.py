import asyncio
import datetime
import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Optional, Any
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

from config import HOST, PORT, DAILY_CHECK_TIME, CHECK_INTERVAL_HOURS, APP_DIR
from collector import SSDCollector
from storage import Storage
from analyzer import SSDAnalyzer

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("ssd_wear_tracker")

storage = Storage()
collector = SSDCollector()
analyzer = SSDAnalyzer(storage)

# Background scheduler thread
scheduler_thread: Optional[threading.Thread] = None
shutdown_event = threading.Event()

def get_seconds_until_next_run(interval_hours: int = CHECK_INTERVAL_HOURS) -> int:
    """Calculates seconds until the next run aligned to interval_hours (e.g. 00:00, 06:00, 12:00, 18:00)."""
    now = datetime.datetime.now()
    current_hour = now.hour
    next_hour_slot = ((current_hour // interval_hours) + 1) * interval_hours
    if next_hour_slot < 24:
        target = now.replace(hour=next_hour_slot, minute=0, second=0, microsecond=0)
    else:
        target = (now + datetime.timedelta(days=1)).replace(hour=next_hour_slot % 24, minute=0, second=0, microsecond=0)
    return max(1, round((target - now).total_seconds()))

def get_next_run_display(interval_hours: int = CHECK_INTERVAL_HOURS) -> str:
    secs = get_seconds_until_next_run(interval_hours)
    next_dt = datetime.datetime.now() + datetime.timedelta(seconds=secs)
    return next_dt.strftime("%Y-%m-%d %H:%M:00")

def collect_cycle():
    """Executes a single telemetry collection pass for both SSDs and HDDs."""
    try:
        drives = collector.discover_and_collect()
        for d in drives:
            storage.save_drive_and_snapshot(d)
        logger.info(f"Collected wear metrics for {len(drives)} SSDs")
    except Exception as e:
        logger.error(f"Error during SSD collection pass: {e}")

    try:
        hdds = collector.discover_and_collect_hdds()
        storage.save_hdds(hdds)
        logger.info(f"Collected SMART telemetry for {len(hdds)} HDDs")
    except Exception as e:
        logger.error(f"Error during HDD collection pass: {e}")

def background_worker():
    """Background monitoring loop scheduled every CHECK_INTERVAL_HOURS (e.g. every 6 hours)."""
    logger.info(f"Background drive monitor worker started (scheduled every {CHECK_INTERVAL_HOURS} hours)")
    
    # Only record an initial snapshot on startup if the latest one is older than 1 hour or no cached HDDs
    now = int(time.time())
    drives = storage.get_all_drives()
    cached_hdds = storage.get_cached_hdds()
    needs_snapshot = False
    for d in drives:
        latest = storage.get_latest_snapshot(d["serial"])
        if not latest or (now - latest["timestamp"]) > 3600:
            needs_snapshot = True
            break

    if needs_snapshot or not drives or not cached_hdds:
        collect_cycle()

    while not shutdown_event.is_set():
        wait_seconds = get_seconds_until_next_run(CHECK_INTERVAL_HOURS)
        next_dt_str = get_next_run_display(CHECK_INTERVAL_HOURS)
        logger.info(f"Next drive check scheduled in {round(wait_seconds / 3600, 2)} hours (at {next_dt_str})")

        if shutdown_event.wait(timeout=wait_seconds):
            break

        if not shutdown_event.is_set():
            logger.info("Executing scheduled drive check...")
            collect_cycle()
            shutdown_event.wait(timeout=5)

@asynccontextmanager
async def lifespan(app: FastAPI):
    global scheduler_thread
    shutdown_event.clear()
    scheduler_thread = threading.Thread(target=background_worker, daemon=True)
    scheduler_thread.start()
    yield
    shutdown_event.set()
    if scheduler_thread:
        scheduler_thread.join(timeout=2)
    logger.info("Background SSD wear monitor worker stopped")

app = FastAPI(title="SSD Wear Tracker", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")

class DriveSettingsRequest(BaseModel):
    rated_tbw: float

@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def serve_index():
    index_file = APP_DIR / "static" / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Index file not found")
    return FileResponse(index_file)

@app.api_route("/favicon.ico", methods=["GET", "HEAD"])
async def serve_favicon():
    favicon_file = APP_DIR / "static" / "favicon.ico"
    if not favicon_file.exists():
        raise HTTPException(status_code=404, detail="Favicon not found")
    return FileResponse(favicon_file)

@app.get("/api/status")
async def get_status():
    drives = storage.get_all_drives()
    analyzed_drives = []
    total_capacity_bytes = 0
    total_tbw_written = 0.0
    highest_wear_pct = 0.0
    total_active_burn_rate = 0.0
    total_rolling_30d_rate = 0.0

    for d in drives:
        analysis = analyzer.analyze_drive(d)
        analyzed_drives.append(analysis)
        total_capacity_bytes += d.get("size_bytes", 0)
        total_tbw_written += analysis.get("total_tbw", 0.0)
        total_active_burn_rate += analysis.get("active_burn_rate_gb_day", 0.0)
        total_rolling_30d_rate += analysis.get("rolling_30d_burn_rate_gb_day", 0.0)
        if analysis.get("percent_used", 0.0) > highest_wear_pct:
            highest_wear_pct = analysis.get("percent_used", 0.0)

    alerts = storage.get_active_alerts()
    hdds = storage.get_cached_hdds()
    if not hdds:
        hdds = collector.discover_and_collect_hdds()
        storage.save_hdds(hdds)

    return {
        "status": "ok",
        "drives": analyzed_drives,
        "hdds": hdds,
        "summary": {
            "total_ssds": len(analyzed_drives),
            "total_capacity_gb": round(total_capacity_bytes / (1024 ** 3), 1),
            "total_tbw_written": round(total_tbw_written, 2),
            "total_active_burn_rate_gb_day": round(total_active_burn_rate, 2),
            "total_rolling_30d_rate_gb_day": round(total_rolling_30d_rate, 2),
            "highest_wear_pct": highest_wear_pct,
            "active_alerts_count": len(alerts),
        },
        "schedule": {
            "mode": "interval",
            "interval_hours": CHECK_INTERVAL_HOURS,
            "next_run": get_next_run_display(CHECK_INTERVAL_HOURS)
        },
        "alerts": alerts,
        "timestamp": int(time.time()),
    }

@app.get("/api/hdds")
async def get_hdds():
    hdds = storage.get_cached_hdds()
    if not hdds:
        hdds = collector.discover_and_collect_hdds()
        storage.save_hdds(hdds)
    return {"status": "ok", "hdds": hdds}

@app.get("/api/drives/{serial}/history")
async def get_drive_history(serial: str, range_filter: str = "7d"):
    drive = storage.get_drive(serial)
    if not drive:
        raise HTTPException(status_code=404, detail="Drive not found")

    now = int(time.time())
    
    # Fetch all consolidated daily history points, filtering out any corrupt 0-byte snapshots
    all_raw = storage.get_daily_history(serial)
    raw_history = [s for s in all_raw if s.get("total_bytes_written", 0) > 0 or s.get("total_tbw", 0) > 0]
    if not raw_history:
        raw_history = all_raw
    
    # Calculate burn rate (GB/day) for each historical data point
    analysis = analyzer.analyze_drive(drive)
    active_rate = analysis.get("active_burn_rate_gb_day", 0.0)
    lifetime_rate = analysis.get("lifetime_burn_rate_gb_day", 0.0)
    rolling_30d_rate = analysis.get("rolling_30d_burn_rate_gb_day", lifetime_rate)

    for i in range(len(raw_history)):
        curr = raw_history[i]
        if i == 0:
            curr["burn_rate_gb_day"] = lifetime_rate
            curr["rolling_30d_burn_rate_gb_day"] = rolling_30d_rate
        else:
            prev = raw_history[i - 1]
            dt = curr["timestamp"] - prev["timestamp"]
            if dt > 0:
                delta_tbw = max(0.0, curr.get("total_tbw", 0.0) - prev.get("total_tbw", 0.0))
                rate = round((delta_tbw * 1024.0) / (dt / 86400.0), 2)
                # Cap rate if physically impossible (> 600,000 GB/day)
                if rate > 600000:
                    rate = prev.get("burn_rate_gb_day", active_rate)
                curr["burn_rate_gb_day"] = rate
            else:
                curr["burn_rate_gb_day"] = prev.get("burn_rate_gb_day", active_rate)

            # Compute rolling 30-day velocity leading up to this point in time
            curr_ts = curr["timestamp"]
            window_snaps = [s for s in raw_history[:i+1] if (curr_ts - s["timestamp"]) <= (30 * 86400)]
            if len(window_snaps) >= 2:
                first_w = window_snaps[0]
                dt_w = curr["timestamp"] - first_w["timestamp"]
                if dt_w > 1800:
                    delta_tbw_w = max(0.0, curr.get("total_tbw", 0.0) - first_w.get("total_tbw", 0.0))
                    calc_30 = round((delta_tbw_w * 1024.0) / (dt_w / 86400.0), 2)
                    curr["rolling_30d_burn_rate_gb_day"] = calc_30 if calc_30 < 600000 else rolling_30d_rate
                else:
                    curr["rolling_30d_burn_rate_gb_day"] = rolling_30d_rate
            else:
                curr["rolling_30d_burn_rate_gb_day"] = rolling_30d_rate

    # Pad daily calendar timeline so 7d, 14d, 30d, 90d visibly span their requested window
    if range_filter in ["7d", "14d", "30d", "90d"]:
        num_days = {"7d": 7, "14d": 14, "30d": 30, "90d": 90}[range_filter]
        today = datetime.date.today()
        snapshot_by_date = {}
        for s in raw_history:
            d_str = datetime.datetime.fromtimestamp(s["timestamp"]).strftime("%Y-%m-%d")
            snapshot_by_date[d_str] = s

        history = []
        for i in reversed(range(num_days)):
            d = today - datetime.timedelta(days=i)
            d_str = d.strftime("%Y-%m-%d")
            ts = int(datetime.datetime.combine(d, datetime.time(12, 0)).timestamp())
            if d_str in snapshot_by_date:
                pt = dict(snapshot_by_date[d_str])
                pt["date"] = d_str
                history.append(pt)
            else:
                history.append({
                    "timestamp": ts,
                    "date": d_str,
                    "burn_rate_gb_day": None,
                    "rolling_30d_burn_rate_gb_day": rolling_30d_rate,
                    "synthetic": True
                })
    else:
        history = [dict(s, date=datetime.datetime.fromtimestamp(s["timestamp"]).strftime("%Y-%m-%d")) for s in raw_history]

    for h in history:
        if "date" not in h and "timestamp" in h:
            h["date"] = datetime.datetime.fromtimestamp(h["timestamp"]).strftime("%Y-%m-%d")

    earliest_date = history[0]["date"] if history else None
    latest_date = history[-1]["date"] if history else None

    return {
        "serial": serial,
        "model": drive.get("model"),
        "range": range_filter,
        "recorded_days": len(raw_history),
        "earliest_date": earliest_date,
        "latest_date": latest_date,
        "active_burn_rate_gb_day": active_rate,
        "lifetime_burn_rate_gb_day": lifetime_rate,
        "rolling_30d_burn_rate_gb_day": rolling_30d_rate,
        "trend_direction": analysis.get("trend_direction", "steady"),
        "trend_pct": analysis.get("trend_pct", 0.0),
        "trend_delta_gb_day": analysis.get("trend_delta_gb_day", 0.0),
        "trend_label": analysis.get("trend_label", "Steady vs 30d avg"),
        "history": history
    }

@app.post("/api/refresh")
async def force_refresh():
    try:
        collect_cycle()
        return await get_status()
    except Exception as e:
        logger.error(f"Error during manual refresh: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/drives/{serial}/settings")
async def update_settings(serial: str, payload: DriveSettingsRequest):
    drive = storage.get_drive(serial)
    if not drive:
        raise HTTPException(status_code=404, detail="Drive not found")
    if payload.rated_tbw <= 0:
        raise HTTPException(status_code=400, detail="Rated TBW must be greater than zero")

    storage.update_drive_override(serial, payload.rated_tbw)
    return {"status": "success", "serial": serial, "rated_tbw": payload.rated_tbw}

@app.post("/api/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(alert_id: int):
    storage.acknowledge_alert(alert_id)
    return {"status": "success", "alert_id": alert_id}

if __name__ == "__main__":
    uvicorn.run("app:app", host=HOST, port=PORT, reload=False)
