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


def test_timeout_raises_api_error():
    with mock.patch.object(api.requests, "get", side_effect=requests.Timeout):
        with pytest.raises(api.WeatherAPIError, match="timed out"):
            api.geocode("Kolkata")


def test_cache_prevents_second_request():
    with mock.patch.object(api.requests, "get", return_value=fake_response(body=RESULTS)) as get:
        api.geocode("Kharagpur")
        api.geocode("Kharagpur")
    assert get.call_count == 1
