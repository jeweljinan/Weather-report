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
    id: int | None = None  # Open-Meteo geocoding id, when known

    @property
    def display_name(self) -> str:
        return ", ".join(p for p in (self.name, self.admin1, self.country) if p)

    @classmethod
    def from_result(cls, r: dict) -> "Location":
        return cls(
            name=r.get("name", ""),
            latitude=float(r["latitude"]),
            longitude=float(r["longitude"]),
            country=r.get("country", ""),
            admin1=r.get("admin1", ""),
            timezone=r.get("timezone", "auto"),
            id=r.get("id"),
        )

    def to_dict(self) -> dict:
        return {"id": self.id, "label": self.display_name, "name": self.name, "admin1": self.admin1,
                "country": self.country, "latitude": self.latitude, "longitude": self.longitude}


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
    """True if a state/country hint fits the result. A multi-word hint matches either as a
    whole ("West Bengal") or word by word ("Kerala India" -> admin1 + country)."""
    words = qualifier.split()
    if len(words) > 1 and not _single_qualifier_matches(qualifier, result):
        return all(_single_qualifier_matches(w, result) for w in words)
    return _single_qualifier_matches(qualifier, result)


def _single_qualifier_matches(qualifier: str, result: dict) -> bool:
    q = qualifier.lower().strip(" .")
    targets = {q, ALIASES.get(q, q), ALIASES.get(qualifier.lower(), q)}
    fields = [str(result.get(k, "")).lower() for k in ("admin1", "admin2", "admin3", "country")]
    code = str(result.get("country_code", "")).lower()
    # exact field / country-code match, whole-word match, or substring for longer names
    return any(t == code or any(t == f or t in f.split() or (len(t) > 3 and t in f) for f in fields if f)
               for t in targets if len(t) > 1)


def _normalise(query: str) -> list[str]:
    query = " ".join((query or "").split())
    if not query:
        raise ValueError("City name must not be empty.")
    parts = [p.strip() for p in query.split(",") if p.strip()]
    if not parts or len(parts[0]) < 2:
        raise ValueError("City name must be at least 2 characters long.")
    return parts


def _candidate_attempts(parts: list[str]) -> list[tuple[str, list[str]]]:
    """(search name, qualifiers) pairs, most likely first.

    The state/country may come before or after the city ("Thrissur, Kerala" or
    "Kerala, Thrissur"; with or without commas), so every part / word group is tried
    as the place name with the rest used as qualifiers.
    """
    attempts: list[tuple[str, list[str]]] = [(parts[0], parts[1:])]
    attempts += [(parts[i], parts[:i] + parts[i + 1:]) for i in range(1, len(parts))]
    words = parts[0].split()
    if len(parts) == 1 and 1 < len(words) <= 6:
        # every contiguous word span as the name (longest first), the words around it as
        # qualifiers: "Kerala Thrissur India" -> name "Thrissur", qualifiers Kerala + India
        for size in range(len(words) - 1, 0, -1):
            for i in range(len(words) - size + 1):
                quals = [" ".join(words[:i]), " ".join(words[i + size:])]
                attempts.append((" ".join(words[i:i + size]), [q for q in quals if q]))
    return attempts


def _rank(results: list[dict], qualifiers: list[str]) -> list[dict]:
    def score(r: dict) -> tuple[int, int]:
        return sum(_qualifier_matches(q, r) for q in qualifiers), int(r.get("population") or 0)
    return sorted(results, key=score, reverse=True)


def search_places(query: str, limit: int = 8, use_cache: bool = True) -> list[Location]:
    """Suggestions for an autocomplete box. Prefix search ("thri" -> Thrissur) plus the
    same state/country handling as :func:`geocode` ("kerala thrissur")."""
    parts = _normalise(query)
    for name, quals in _candidate_attempts(parts):
        found = _search(name, use_cache)
        if quals:
            found = [r for r in found if any(_qualifier_matches(q, r) for q in quals)]
        if found:
            return [Location.from_result(r) for r in _rank(found, quals)[:limit]]
    return []


def location_by_id(place_id: int, use_cache: bool = True) -> Location:
    """Look up an exact place chosen from the autocomplete list."""
    if not isinstance(place_id, int) or place_id <= 0:
        raise ValueError("Invalid place id.")
    try:
        r = _get_json(config.GEOCODING_GET_URL, {"id": place_id}, use_cache=use_cache)
    except WeatherAPIError as exc:
        if "404" in str(exc) or "400" in str(exc):
            raise CityNotFoundError("The selected place could not be found. Please search again.") from exc
        raise
    if "latitude" not in r or "longitude" not in r:
        raise CityNotFoundError("The selected place could not be found. Please search again.")
    return Location.from_result(r)


def geocode(query: str, use_cache: bool = True) -> Location:
    """Resolve free text such as "Kharagpur, West Bengal, India" or "kerala thrissur" to the
    single best-matching place. Used when no suggestion was picked (and by the CLI).
    Common abbreviations such as USA, UK and WB are understood.
    """
    parts = _normalise(query)
    first_found: tuple[str, list[str], list[dict]] | None = None
    for cand_name, cand_quals in _candidate_attempts(parts):
        found = _search(cand_name, use_cache)
        if not found:
            continue
        if not cand_quals or any(_qualifier_matches(q, r) for q in cand_quals for r in found):
            return Location.from_result(_rank(found, cand_quals)[0])
        first_found = first_found or (cand_name, cand_quals, found)
    if first_found is None:
        raise CityNotFoundError(f"No location found for '{' '.join(parts)}'. Check the spelling.")
    name, quals, _ = first_found
    raise CityNotFoundError(
        f"Found '{name}' but none in '{', '.join(quals)}'. Check the state/country spelling, "
        "or pick a place from the suggestions."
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
