"""Open-Meteo geocoding and historical weather API client with a simple file cache."""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import requests

from . import config

log = logging.getLogger(__name__)


class WeatherAPIError(Exception):
    """Raised for any failure talking to the weather / geocoding APIs."""


class CityNotFoundError(WeatherAPIError):
    """Raised when geocoding yields no match for the requested city."""


@dataclass(frozen=True)
class Location:
    name: str
    latitude: float
    longitude: float
    country: str = ""
    admin1: str = ""
    timezone: str = "auto"

    @property
    def display_name(self) -> str:
        return ", ".join(p for p in (self.name, self.admin1, self.country) if p)


# --------------------------------------------------------------------------- cache
def _cache_path(url: str, params: dict[str, Any]) -> Path:
    key = json.dumps([url, sorted(params.items())], default=str)
    digest = hashlib.sha256(key.encode()).hexdigest()[:32]
    return config.CACHE_DIR / f"{digest}.json"


def _get_json(url: str, params: dict[str, Any], use_cache: bool = True) -> dict:
    """GET a JSON document, using an on-disk cache to avoid repeated calls."""
    path = _cache_path(url, params)
    if use_cache and path.exists() and time.time() - path.stat().st_mtime < config.CACHE_TTL_SECONDS:
        try:
            return json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            log.warning("Ignoring unreadable cache file %s", path)

    try:
        resp = requests.get(url, params=params, timeout=config.REQUEST_TIMEOUT)
    except requests.Timeout as exc:
        raise WeatherAPIError("The weather service timed out. Please try again.") from exc
    except requests.ConnectionError as exc:
        raise WeatherAPIError("Could not connect to the weather service. Check your internet connection.") from exc
    except requests.RequestException as exc:
        raise WeatherAPIError(f"Request to weather service failed: {exc}") from exc

    try:
        payload = resp.json()
    except ValueError as exc:
        raise WeatherAPIError(f"Weather service returned an invalid response (HTTP {resp.status_code}).") from exc

    if resp.status_code != 200 or payload.get("error"):
        reason = payload.get("reason") if isinstance(payload, dict) else None
        raise WeatherAPIError(f"Weather service error (HTTP {resp.status_code}): {reason or 'unknown error'}")

    if use_cache:
        try:
            config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload))
        except OSError:
            log.warning("Could not write cache file %s", path)
    return payload


# --------------------------------------------------------------------------- geocoding
def geocode(query: str, use_cache: bool = True) -> Location:
    """Resolve a free-text city such as "Kharagpur, West Bengal, India" to coordinates.

    The geocoding API only matches on the place name, so the text before the first
    comma is searched and any remaining parts (state / country) are used to pick
    the best candidate among same-named places.
    """
    query = (query or "").strip()
    if not query:
        raise ValueError("City name must not be empty.")
    parts = [p.strip() for p in query.split(",") if p.strip()]
    name, qualifiers = parts[0], [p.lower() for p in parts[1:]]
    if len(name) < 2:
        raise ValueError("City name must be at least 2 characters long.")

    payload = _get_json(
        config.GEOCODING_URL,
        {"name": name, "count": 10, "language": "en", "format": "json"},
        use_cache=use_cache,
    )
    results = payload.get("results") or []
    if not results:
        raise CityNotFoundError(f"No location found for '{query}'.")

    def score(r: dict) -> tuple[int, int]:
        fields = " ".join(str(r.get(k, "")) for k in ("admin1", "admin2", "country", "country_code")).lower()
        matches = sum(1 for q in qualifiers if q in fields)
        return matches, int(r.get("population") or 0)

    if qualifiers:
        best_matches = max(score(r)[0] for r in results)
        if best_matches == 0:
            raise CityNotFoundError(
                f"Found '{name}' but none in '{', '.join(parts[1:])}'. Check the state/country spelling."
            )
    best = max(results, key=score)
    return Location(
        name=best.get("name", name),
        latitude=float(best["latitude"]),
        longitude=float(best["longitude"]),
        country=best.get("country", ""),
        admin1=best.get("admin1", ""),
        timezone=best.get("timezone", "auto"),
    )


# --------------------------------------------------------------------------- weather
def fetch_daily_weather(location: Location, start: date, end: date, use_cache: bool = True) -> dict:
    """Fetch daily historical weather for a location and inclusive date range."""
    params = {
        "latitude": round(location.latitude, 4),
        "longitude": round(location.longitude, 4),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "daily": ",".join(config.DAILY_VARIABLES),
        "timezone": location.timezone or "auto",
    }
    payload = _get_json(config.ARCHIVE_URL, params, use_cache=use_cache)
    daily = payload.get("daily")
    if not daily or not daily.get("time"):
        raise WeatherAPIError("The weather service returned no daily data for this range.")
    return payload
