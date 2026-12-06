"""Central configuration values."""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "output"
CACHE_DIR = BASE_DIR / ".cache"

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
GEOCODING_GET_URL = "https://geocoding-api.open-meteo.com/v1/get"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

DAILY_VARIABLES = [
    "temperature_2m_max",
    "temperature_2m_min",
    "temperature_2m_mean",
    "relative_humidity_2m_mean",
    "relative_humidity_2m_max",
    "relative_humidity_2m_min",
    "precipitation_sum",
]

REQUEST_TIMEOUT = 30          # seconds per attempt
MAX_RETRIES = 2               # extra attempts for timeouts / 429 / 5xx
RETRY_BACKOFF_SECONDS = 1.0   # 1 s, then 2 s
CACHE_TTL_SECONDS = 24 * 3600  # historical data rarely changes
EARLIEST_DATE = "1940-01-01"  # Open-Meteo archive starts in 1940
MAX_RANGE_YEARS = 5
MAX_RANGE_DAYS = 366 * MAX_RANGE_YEARS  # keep reports/charts readable
REPORT_RETENTION_HOURS = 24   # generated reports older than this are deleted
RAINY_DAY_MM = 1.0            # WMO convention for a "rainy day"

# Chart palette (validated categorical slots, light mode)
COLOR_MAX = "#f47230"
COLOR_MIN = "#257de0"
COLOR_RAIN = "#257de0"
COLOR_HUMIDITY = "#00b894"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID = "#e5e5e5"
