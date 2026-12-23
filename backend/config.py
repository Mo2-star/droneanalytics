from __future__ import annotations

from exif_loader import SEKI_AGL_M
from models import CameraConfig
from models import GimbalMode

# Resource limits (protect memory on large inputs)
MAX_CSV_UPLOAD_BYTES = 200 * 1024 * 1024       # telemetry file (CSV / SRT / flight log), per file
MAX_TELEMETRY_UPLOAD_FILES = 50                 # CSV / SRT files in one upload request
MAX_TELEMETRY_BATCH_BYTES = 400 * 1024 * 1024   # telemetry total, all files in one upload
MAX_STORED_TELEMETRY_ROWS = 500_000             # all telemetry missions kept in memory
MAX_IMAGE_UPLOAD_FILES = 2000
MAX_IMAGE_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024  # total, all images in one upload
PREVIEW_CACHE_MAX_BYTES = 256 * 1024 * 1024     # mosaic PNG cache
PREVIEW_CACHE_MAX_ENTRIES = 32
MAX_HEATMAP_CELLS = 250_000
MAX_PLAN_WAYPOINTS = 50_000                     # mission planner output size
LIVE_MAX_ROWS = 5_000                           # rows kept per live mission (oldest dropped)
LIVE_SAMPLE_INTERVAL_S = 1.0                    # one stored telemetry row per this many seconds
LIVE_MAX_MISSIONS = 3                           # live missions kept in memory (oldest dropped)
from pathlib import Path
import sys
import os


def get_base_path() -> Path:
    """Get absolute path to resource, works for dev and for PyInstaller."""
    try:
        # PyInstaller creates a temp folder and stores path in _MEIPASS
        return Path(sys._MEIPASS)
    except Exception:
        return Path(__file__).resolve().parent.parent


BASE_DIR = get_base_path()


def get_data_path() -> Path:
    """User-writable directory, not a PyInstaller or Program Files directory."""
    override = os.environ.get("DRONE_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "DroneAnalytics"
    return Path(__file__).resolve().parent.parent


DATA_DIR = get_data_path()
INSTALL_DIR = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else BASE_DIR
MAPS_DIR = Path(os.environ.get('DRONE_MAPS_DIR', str(INSTALL_DIR / 'maps'))).expanduser()

# Saved column mappings for third-party CSV flight logs (drone_formats/profiles.py)
FORMAT_PROFILES_PATH = DATA_DIR / "format_profiles.json"

# Cameras the user adds from the dashboard (camera_catalog.py); built-ins are in cameras.json
CAMERAS_CUSTOM_PATH = DATA_DIR / "cameras_custom.json"

# Drones the user adds for mission planning (drone_catalog.py); built-ins are in drones.json
DRONES_CUSTOM_PATH = DATA_DIR / "drones_custom.json"


# Serve static files (dist/)
DIST_DIR = BASE_DIR / "dist"


# Record of every command sent to a live drone (see backend/routers/live.py)
LIVE_LOG_DIR = DATA_DIR / "live_logs"


DEFAULT_CSV = BASE_DIR / "Drone_Forensics_Dataset.csv"


TASK3_UPLOADS_DIR = BASE_DIR / "task3_data" / "uploads"


TASK4_ORTHO_TIF = BASE_DIR / "task4_data" / "orthomosaic" / (
    "SEKI_SouthFork_DebrisFlow_2024-04-30_orthomosaic_3cm.tif"
)


TASK4_ORTHO_XML = BASE_DIR / "task4_data" / "orthomosaic" / (
    "SEKI_SouthFork_DebrisFlow_2024-04-30_orthomosaic_metadata.xml"
)


TASK4_UPLOAD_DIR = BASE_DIR / "task4_data" / "uploads"


TASK4_UPLOAD_TIF = TASK4_UPLOAD_DIR / "task4_reference_upload.tif"


TASK4_UPLOAD_JPG = TASK4_UPLOAD_DIR / "task4_reference_upload.jpg"


# Default camera config (90°×60° FOV, nadir)
_DEFAULT_CAMERA = CameraConfig(fov_h=90.0, fov_v=60.0, gimbal_mode=GimbalMode.NADIR)


_DEFAULT_IMAGE_MISSION_DIRS: dict[str, tuple[str, float]] = {
    "SEKI_SOUTHFORK": ("task3_data/seki_southfork/images", SEKI_AGL_M),
    "CD_4TH_AVE": ("task3_data/cd_4th_ave_subset/images", 110.0),
}
# DRONEANALYTICS_OFFLINE_INTEGRATION_20261212
