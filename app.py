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

from config import HOST, PORT, DAILY_CHECK_TIME, APP_DIR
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
scheduler_running = True
scheduler_thread: Optional[threading.Thread] = None

def get_seconds_until_next_run(target_time_str: str) -> int:
    """Calculates seconds until the next daily run at target_time_str (HH:MM)."""
    try:
        parts = target_time_str.strip().split(":")
        target_h = int(parts[0])
        target_m = int(parts[1]) if len(parts) > 1 else 0
    except Exception:
        target_h, target_m = 4, 0

    now = datetime.datetime.now()
    target = now.replace(hour=target_h, minute=target_m, second=0, microsecond=0)
    if target <= now:
        target += datetime.timedelta(days=1)
    return int((target - now).total_seconds())

def get_next_run_display(target_time_str: str) -> str:
    secs = get_seconds_until_next_run(target_time_str)
    next_dt = datetime.datetime.now() + datetime.timedelta(seconds=secs)
    return next_dt.strftime("%Y-%m-%d %H:%M:%S")

def collect_cycle():
    """Executes a single telemetry collection pass."""
    try:
        drives = collector.discover_and_collect()
        for d in drives:
            storage.save_drive_and_snapshot(d)
        logger.info(f"Collected wear metrics for {len(drives)} SSDs")
    except Exception as e:
        logger.error(f"Error during collection pass: {e}")

def background_worker():
    """Background monitoring loop scheduled daily at DAILY_CHECK_TIME (e.g. 04:00 AM)."""
    logger.info(f"Background SSD wear monitor worker started (scheduled daily at {DAILY_CHECK_TIME})")
    
    # Only record an initial snapshot on startup if the latest one is older than 1 hour
    now = int(time.time())
    drives = storage.get_all_drives()
    needs_snapshot = False
    for d in drives:
        latest = storage.get_latest_snapshot(d["serial"])
        if not latest or (now - latest["timestamp"]) > 3600:
            needs_snapshot = True
            break

    if needs_snapshot or not drives:
        collect_cycle()

    while scheduler_running:
        wait_seconds = get_seconds_until_next_run(DAILY_CHECK_TIME)
        next_dt_str = get_next_run_display(DAILY_CHECK_TIME)
        logger.info(f"Next daily SSD wear check scheduled in {round(wait_seconds / 3600, 2)} hours (at {next_dt_str})")

        while wait_seconds > 0 and scheduler_running:
            sleep_step = min(wait_seconds, 30)
            time.sleep(sleep_step)
            wait_seconds -= sleep_step

        if scheduler_running:
            logger.info("Executing scheduled daily SSD wear check...")
            collect_cycle()
            # Brief sleep to advance past the trigger second
            time.sleep(5)

@asynccontextmanager
async def lifespan(app: FastAPI):
    global scheduler_thread, scheduler_running
    scheduler_running = True
    scheduler_thread = threading.Thread(target=background_worker, daemon=True)
    scheduler_thread.start()
    yield
    scheduler_running = False
    if scheduler_thread:
        scheduler_thread.join(timeout=3)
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

    for d in drives:
        analysis = analyzer.analyze_drive(d)
        analyzed_drives.append(analysis)
        total_capacity_bytes += d.get("size_bytes", 0)
        total_tbw_written += analysis.get("total_tbw", 0.0)
        if analysis.get("percent_used", 0.0) > highest_wear_pct:
            highest_wear_pct = analysis.get("percent_used", 0.0)

    alerts = storage.get_active_alerts()

    return {
        "status": "ok",
        "drives": analyzed_drives,
        "summary": {
            "total_ssds": len(analyzed_drives),
            "total_capacity_gb": round(total_capacity_bytes / (1024 ** 3), 1),
            "total_tbw_written": round(total_tbw_written, 2),
            "highest_wear_pct": highest_wear_pct,
            "active_alerts_count": len(alerts),
        },
        "schedule": {
            "mode": "daily",
            "time": DAILY_CHECK_TIME,
            "next_run": get_next_run_display(DAILY_CHECK_TIME)
        },
        "alerts": alerts,
        "timestamp": int(time.time()),
    }

@app.get("/api/drives/{serial}/history")
async def get_drive_history(serial: str, range_filter: str = "7d"):
    drive = storage.get_drive(serial)
    if not drive:
        raise HTTPException(status_code=404, detail="Drive not found")

    now = int(time.time())
    if range_filter == "24h":
        start_time = now - 86400
    elif range_filter == "7d":
        start_time = now - (7 * 86400)
    elif range_filter == "30d":
        start_time = now - (30 * 86400)
    else:
        start_time = 0

    history = storage.get_history(serial, start_time=start_time)
    
    # If there is only 1 point, synthesize a baseline from lifetime POH so the chart displays a trendline
    if len(history) == 1:
        pt = history[0]
        poh = pt.get("power_on_hours", 100)
        tbw = pt.get("total_tbw", 0)
        wear = pt.get("percent_used", 0)
        # Create a synthetic baseline 7 days earlier
        baseline_time = max(now - (7 * 86400), now - (poh * 3600))
        # Rate per second over lifetime
        tbw_rate_per_sec = tbw / max(1, poh * 3600)
        wear_rate_per_sec = wear / max(1, poh * 3600)
        dt = pt["timestamp"] - baseline_time
        base_tbw = max(0.0, round(tbw - (tbw_rate_per_sec * dt), 2))
        base_wear = max(0.0, round(wear - (wear_rate_per_sec * dt), 1))
        
        history = [
            {
                "timestamp": baseline_time,
                "percent_used": base_wear,
                "endurance_remaining_pct": round(100.0 - base_wear, 1),
                "total_tbw": base_tbw,
                "temperature_c": pt["temperature_c"],
                "power_on_hours": max(0, poh - int(dt / 3600)),
                "synthetic": True
            },
            pt
        ]

    # Calculate burn rate (GB/day) for each historical data point
    analysis = analyzer.analyze_drive(drive)
    active_rate = analysis.get("active_burn_rate_gb_day", 0.0)
    lifetime_rate = analysis.get("lifetime_burn_rate_gb_day", 0.0)

    for i in range(len(history)):
        if i == 0:
            history[0]["burn_rate_gb_day"] = lifetime_rate
        else:
            prev = history[i - 1]
            curr = history[i]
            dt = curr["timestamp"] - prev["timestamp"]
            if dt > 0:
                delta_tbw = max(0.0, curr.get("total_tbw", 0.0) - prev.get("total_tbw", 0.0))
                rate = round((delta_tbw * 1024.0) / (dt / 86400.0), 2)
                if rate == 0 and dt < 3600:
                    rate = prev.get("burn_rate_gb_day", active_rate)
                curr["burn_rate_gb_day"] = rate
            else:
                curr["burn_rate_gb_day"] = prev.get("burn_rate_gb_day", active_rate)

    return {
        "serial": serial,
        "model": drive.get("model"),
        "range": range_filter,
        "active_burn_rate_gb_day": active_rate,
        "lifetime_burn_rate_gb_day": lifetime_rate,
        "history": history
    }

@app.post("/api/refresh")
async def force_refresh():
    try:
        # Trigger SMART polls on underlying drives
        drives = storage.get_all_drives()
        for d in drives:
            # We can run collection directly
            pass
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
