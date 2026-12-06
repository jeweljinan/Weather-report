"""Central configuration values."""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "output"
CACHE_DIR = BASE_DIR / ".cache"

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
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

REQUEST_TIMEOUT = 20          # seconds
CACHE_TTL_SECONDS = 24 * 3600  # historical data rarely changes
EARLIEST_DATE = "1940-01-01"  # Open-Meteo archive starts in 1940
MAX_RANGE_DAYS = 366 * 5      # keep reports/charts readable
RAINY_DAY_MM = 1.0            # WMO convention for a "rainy day"

# Chart palette (validated categorical slots, light mode)
COLOR_MAX = "#f47230"
COLOR_MIN = "#257de0"
COLOR_RAIN = "#257de0"
COLOR_HUMIDITY = "#00b894"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID = "#e5e5e5"
