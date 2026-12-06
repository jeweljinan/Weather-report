from unittest import mock

import pytest
import requests

from weather_report import api

RESULTS = {"results": [
    {"name": "Kharagpur", "latitude": 22.34, "longitude": 87.33, "country": "India",
     "country_code": "IN", "admin1": "West Bengal", "population": 219665, "timezone": "Asia/Kolkata"},
    {"name": "Kharagpur", "latitude": 25.12, "longitude": 86.56, "country": "India",
     "country_code": "IN", "admin1": "Bihar", "population": 31385, "timezone": "Asia/Kolkata"},
]}


def fake_response(status=200, body=None):
    r = mock.Mock(status_code=status)
    r.json.return_value = body if body is not None else {}
    return r


@pytest.fixture(autouse=True)
def tmp_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(api.config, "CACHE_DIR", tmp_path)


def test_geocode_uses_state_to_disambiguate():
    with mock.patch.object(api.requests, "get", return_value=fake_response(body=RESULTS)):
        loc = api.geocode("Kharagpur, Bihar")
    assert loc.admin1 == "Bihar" and loc.latitude == 25.12


def test_geocode_defaults_to_most_populous():
    with mock.patch.object(api.requests, "get", return_value=fake_response(body=RESULTS)):
        loc = api.geocode("Kharagpur")
    assert loc.admin1 == "West Bengal"
    assert loc.display_name == "Kharagpur, West Bengal, India"


def test_geocode_not_found():
    with mock.patch.object(api.requests, "get", return_value=fake_response(body={})):
        with pytest.raises(api.CityNotFoundError):
            api.geocode("Nowhereville")


def test_geocode_wrong_qualifier():
    with mock.patch.object(api.requests, "get", return_value=fake_response(body=RESULTS)):
        with pytest.raises(api.CityNotFoundError):
            api.geocode("Kharagpur, Texas")


def test_geocode_empty_input():
    with pytest.raises(ValueError):
        api.geocode("   ")


def test_http_error_raises_api_error():
    body = {"error": True, "reason": "Parameter 'start_date' is out of range"}
    with mock.patch.object(api.requests, "get", return_value=fake_response(400, body)):
        with pytest.raises(api.WeatherAPIError, match="out of range"):
            api.geocode("Kolkata")


def test_timeout_raises_api_error(monkeypatch):
    monkeypatch.setattr(api.config, "RETRY_BACKOFF_SECONDS", 0)
    with mock.patch.object(api.requests, "get", side_effect=requests.Timeout):
        with pytest.raises(api.WeatherAPIError, match="timed out"):
            api.geocode("Kolkata")


def test_cache_prevents_second_request():
    with mock.patch.object(api.requests, "get", return_value=fake_response(body=RESULTS)) as get:
        api.geocode("Kharagpur")
        api.geocode("Kharagpur")
    assert get.call_count == 1


# ---- regressions found during manual user testing
US_RESULTS = {"results": [
    {"name": "New York", "latitude": 40.71, "longitude": -74.0, "country": "United States",
     "country_code": "US", "admin1": "New York", "population": 8_000_000},
]}
RU_RESULTS = {"results": [
    {"name": "Moscow", "latitude": 55.75, "longitude": 37.6, "country": "Russia",
     "country_code": "RU", "admin1": "Moscow", "population": 10_000_000},
]}


@pytest.mark.parametrize("query", ["New York, USA", "New York, US", "New York, United States"])
def test_country_abbreviations(query):
    with mock.patch.object(api.requests, "get", return_value=fake_response(body=US_RESULTS)):
        assert api.geocode(query).country == "United States"


def test_state_abbreviation():
    with mock.patch.object(api.requests, "get", return_value=fake_response(body=RESULTS)):
        assert api.geocode("Kharagpur, WB").admin1 == "West Bengal"


def test_short_code_does_not_substring_match():
    # "us" must not match inside "Russia"
    with mock.patch.object(api.requests, "get", return_value=fake_response(body=RU_RESULTS)):
        with pytest.raises(api.CityNotFoundError):
            api.geocode("Moscow, US")


def test_city_without_commas_falls_back_to_shorter_name():
    def fake_get(url, params, timeout):
        return fake_response(body=RESULTS if params["name"] == "Kharagpur" else {})
    with mock.patch.object(api.requests, "get", side_effect=fake_get):
        loc = api.geocode("Kharagpur Bihar")
    assert loc.admin1 == "Bihar"


def test_non_dict_response_is_api_error():
    with mock.patch.object(api.requests, "get", return_value=fake_response(body=["unexpected"])):
        with pytest.raises(api.WeatherAPIError, match="unexpected"):
            api.geocode("Kolkata")


def test_retries_transient_failures_then_succeeds(monkeypatch):
    monkeypatch.setattr(api.config, "RETRY_BACKOFF_SECONDS", 0)
    responses = [requests.Timeout(), fake_response(503, {"error": True}), fake_response(body=RESULTS)]
    with mock.patch.object(api.requests, "get", side_effect=responses) as get:
        assert api.geocode("Kharagpur").admin1 == "West Bengal"
    assert get.call_count == 3


def test_gives_up_after_max_retries(monkeypatch):
    monkeypatch.setattr(api.config, "RETRY_BACKOFF_SECONDS", 0)
    with mock.patch.object(api.requests, "get", side_effect=requests.ConnectionError) as get:
        with pytest.raises(api.WeatherAPIError, match="connect"):
            api.geocode("Kolkata")
    assert get.call_count == api.config.MAX_RETRIES + 1


def test_rate_limit_message(monkeypatch):
    monkeypatch.setattr(api.config, "RETRY_BACKOFF_SECONDS", 0)
    with mock.patch.object(api.requests, "get", return_value=fake_response(429, {"error": True})):
        with pytest.raises(api.WeatherAPIError, match="rate-limiting"):
            api.geocode("Kolkata")
