import os
from pathlib import Path

# Base paths - dynamic resolution without hardcoded user paths
APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path.home() / ".local" / "share" / "ssd-wear-tracker"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "wear_history.db"
CONFIG_FILE = DATA_DIR / "config.json"

# Server configuration
HOST = os.environ.get("SSD_TRACKER_HOST", "127.0.0.1")
PORT = int(os.environ.get("SSD_TRACKER_PORT", "8780"))

# Monitoring schedule: periodic interval in hours (default: 6 hours)
CHECK_INTERVAL_HOURS = int(os.environ.get("SSD_TRACKER_INTERVAL_HOURS", "6"))
DAILY_CHECK_TIME = os.environ.get("SSD_TRACKER_DAILY_TIME", "04:00")


# Alert thresholds
DEFAULT_WEAR_WARNING_PCT = 80.0
DEFAULT_WEAR_CRITICAL_PCT = 90.0
DEFAULT_SPARE_WARNING_PCT = 15.0

# Known manufacturer TBW ratings (TBW = Terabytes Written)
KNOWN_TBW_RATINGS = {
    # Crucial P3 / P3 Plus
    "CT500P3SSD8": 110,
    "CT1000P3SSD8": 220,
    "CT2000P3SSD8": 440,
    "CT4000P3SSD8": 800,
    "CT500P3PSSD8": 110,
    "CT1000P3PSSD8": 220,
    "CT2000P3PSSD8": 440,
    "CT4000P3PSSD8": 800,
    # Silicon Power M.2 NVMe
    "SPCC M.2 PCIe SSD": 1000,
    # Samsung 860 EVO
    "Samsung SSD 860 EVO 250GB": 150,
    "Samsung SSD 860 EVO 500GB": 300,
    "Samsung SSD 860 EVO 1TB": 600,
    "Samsung SSD 860 EVO 2TB": 1200,
    # Samsung 870 EVO
    "Samsung SSD 870 EVO 250GB": 150,
    "Samsung SSD 870 EVO 500GB": 300,
    "Samsung SSD 870 EVO 1TB": 600,
    "Samsung SSD 870 EVO 2TB": 1200,
    # Samsung 970 / 980 / 990
    "Samsung SSD 970 EVO Plus 1TB": 600,
    "Samsung SSD 970 EVO Plus 2TB": 1200,
    "Samsung SSD 980 PRO 1TB": 600,
    "Samsung SSD 980 PRO 2TB": 1200,
    "Samsung SSD 990 PRO 1TB": 600,
    "Samsung SSD 990 PRO 2TB": 1200,
    # WD
    "WDS100T3B0E": 600,  # WD Blue SN570 1TB
    "WDS100T3X0E": 600,  # WD Black SN770 1TB
    "WDS200T3X0E": 1200, # WD Black SN770 2TB
    "WDS100T2X0E": 600,  # WD Black SN850X 1TB
    "WDS200T2X0E": 1200, # WD Black SN850X 2TB
}
