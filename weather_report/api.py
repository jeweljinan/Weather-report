"""Open-Meteo geocoding and historical weather API client with a simple file cache."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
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


RETRY_STATUS = {429, 500, 502, 503, 504}


def _request_with_retry(url: str, params: dict[str, Any]) -> requests.Response:
    """GET with retries + exponential backoff for transient failures (timeouts, 429, 5xx)."""
    last_exc: Exception | None = None
    for attempt in range(config.MAX_RETRIES + 1):
        if attempt:
            time.sleep(config.RETRY_BACKOFF_SECONDS * 2 ** (attempt - 1))
        try:
            resp = requests.get(url, params=params, timeout=config.REQUEST_TIMEOUT)
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_exc = exc
            log.warning("Weather API attempt %d failed: %s", attempt + 1, exc.__class__.__name__)
            continue
        except requests.RequestException as exc:
            raise WeatherAPIError(f"Request to weather service failed: {exc}") from exc
        if resp.status_code in RETRY_STATUS and attempt < config.MAX_RETRIES:
            log.warning("Weather API attempt %d returned HTTP %d", attempt + 1, resp.status_code)
            continue
        if resp.status_code == 429:
            raise WeatherAPIError("The weather service is rate-limiting requests. Please wait a minute and try again.")
        return resp
    if isinstance(last_exc, requests.Timeout):
        raise WeatherAPIError("The weather service timed out. Please try again.") from last_exc
    raise WeatherAPIError("Could not connect to the weather service. Check your internet connection.") from last_exc


def _get_json(url: str, params: dict[str, Any], use_cache: bool = True) -> dict:
    """GET a JSON document, using an on-disk cache to avoid repeated calls."""
    path = _cache_path(url, params)
    if use_cache and path.exists() and time.time() - path.stat().st_mtime < config.CACHE_TTL_SECONDS:
        try:
            return json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            log.warning("Ignoring unreadable cache file %s", path)

    resp = _request_with_retry(url, params)

    try:
        payload = resp.json()
    except ValueError as exc:
        raise WeatherAPIError(f"Weather service returned an invalid response (HTTP {resp.status_code}).") from exc

    if not isinstance(payload, dict):
        raise WeatherAPIError("Weather service returned an unexpected response format.")
    if resp.status_code != 200 or payload.get("error"):
        reason = payload.get("reason")
        raise WeatherAPIError(f"Weather service error (HTTP {resp.status_code}): {reason or 'unknown error'}")

    if use_cache:
        try:
            config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
            # write-then-rename so concurrent requests never read a half-written file
            tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(payload))
            os.replace(tmp, path)
        except OSError:
            log.warning("Could not write cache file %s", path)
    return payload


# --------------------------------------------------------------------------- geocoding
# Common short forms people type for countries / Indian states.
ALIASES = {
    "usa": "united states", "us": "united states", "u.s.": "united states", "u.s.a.": "united states",
    "america": "united states", "uk": "united kingdom", "u.k.": "united kingdom", "britain": "united kingdom",
    "great britain": "united kingdom", "england": "united kingdom", "uae": "united arab emirates",
    "wb": "west bengal", "up": "uttar pradesh", "mp": "madhya pradesh", "tn": "tamil nadu",
    "ap": "andhra pradesh", "hp": "himachal pradesh", "j&k": "jammu and kashmir",
}


def _search(name: str, use_cache: bool) -> list[dict]:
    payload = _get_json(
        config.GEOCODING_URL,
        {"name": name, "count": 10, "language": "en", "format": "json"},
        use_cache=use_cache,
    )
    return payload.get("results") or []


def _qualifier_matches(qualifier: str, result: dict) -> bool:
    q = qualifier.lower().strip(" .")
    targets = {q, ALIASES.get(q, q), ALIASES.get(qualifier.lower(), q)}
    fields = [str(result.get(k, "")).lower() for k in ("admin1", "admin2", "admin3", "country")]
    code = str(result.get("country_code", "")).lower()
    # exact field / country-code match, whole-word match, or substring for longer names
    return any(t == code or any(t == f or t in f.split() or (len(t) > 3 and t in f) for f in fields if f)
               for t in targets if len(t) > 1)


def geocode(query: str, use_cache: bool = True) -> Location:
    """Resolve a free-text city such as "Kharagpur, West Bengal, India" to coordinates.

    The geocoding API only matches on the place name, so the text before the first
    comma is searched and the remaining parts (state / country) are used to choose
    between same-named places. Without commas ("Kolkata West Bengal") progressively
    shorter leading word groups are tried, with the leftover words as qualifiers.
    Common abbreviations such as USA, UK and WB are understood.
    """
    query = " ".join((query or "").split())
    if not query:
        raise ValueError("City name must not be empty.")
    parts = [p.strip() for p in query.split(",") if p.strip()]
    if not parts or len(parts[0]) < 2:
        raise ValueError("City name must be at least 2 characters long.")

    # Candidate (search name, qualifiers) pairs to try in order.
    attempts: list[tuple[str, list[str]]] = [(parts[0], parts[1:])]
    words = parts[0].split()
    if len(parts) == 1 and len(words) > 1:
        for cut in range(len(words) - 1, 0, -1):
            attempts.append((" ".join(words[:cut]), [" ".join(words[cut:])]))

    name, qualifiers, results = parts[0], parts[1:], []
    for name, qualifiers in attempts:
        results = _search(name, use_cache)
        if results and (not qualifiers or any(_qualifier_matches(q, r) for q in qualifiers for r in results)):
            break
        if results and len(attempts) == 1:
            break
    if not results:
        raise CityNotFoundError(f"No location found for '{query}'. Check the spelling.")

    def score(r: dict) -> tuple[int, int]:
        return sum(_qualifier_matches(q, r) for q in qualifiers), int(r.get("population") or 0)

    if qualifiers and max(score(r)[0] for r in results) == 0:
        raise CityNotFoundError(
            f"Found '{name}' but none in '{', '.join(qualifiers)}'. Check the state/country spelling."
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
