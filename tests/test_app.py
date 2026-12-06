import re
from datetime import date, timedelta
from unittest import mock

import pandas as pd
import pytest

import app as webapp
from weather_report import api, config


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path / "out")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    webapp.app.config["TESTING"] = True
    return webapp.app.test_client()


def fake_payload(start, n):
    dates = pd.date_range(start, periods=n).strftime("%Y-%m-%d").tolist()
    return {"daily": {
        "time": dates,
        "temperature_2m_max": [32 + (i % 5) for i in range(n)],
        "temperature_2m_min": [24 + (i % 3) for i in range(n)],
        "temperature_2m_mean": [28 + (i % 4) for i in range(n)],
        "relative_humidity_2m_mean": [70 + (i % 10) for i in range(n)],
        "relative_humidity_2m_max": [90] * n,
        "relative_humidity_2m_min": [55] * n,
        "precipitation_sum": [float(i % 7) for i in range(n)],
    }}


def test_index(client):
    r = client.get("/")
    assert r.status_code == 200 and b"Generate report" in r.data


def test_validation_error(client):
    r = client.post("/report", data={"city": "Kolkata", "start": "2025-02-01", "end": "2025-01-01"})
    assert r.status_code == 400 and b"Start date must be on or before" in r.data


def test_full_report_flow(client):
    loc = api.Location("Kolkata", 22.57, 88.36, "India", "West Bengal", "Asia/Kolkata")
    start = date.today() - timedelta(days=40)
    end = start + timedelta(days=29)
    with mock.patch.object(api, "geocode", return_value=loc), \
         mock.patch.object(api, "fetch_daily_weather", return_value=fake_payload(start, 30)):
        r = client.post("/report", data={"city": "Kolkata", "start": start.isoformat(), "end": end.isoformat()})
    assert r.status_code == 200
    html = r.data.decode()
    assert "Kolkata, West Bengal, India" in html and "Download PDF" in html
    pdf_url = re.search(r'href="([^"]+\.pdf\?download=1)"', html).group(1)
    pdf = client.get(pdf_url)
    assert pdf.status_code == 200 and pdf.data[:4] == b"%PDF"
    csv_url = re.search(r'href="([^"]+\.csv\?download=1)"', html).group(1)
    csv = client.get(csv_url)
    assert csv.status_code == 200 and csv.data.startswith(b"city,date,temp_max_c")


def test_api_failure_shows_message(client):
    with mock.patch.object(api, "geocode", side_effect=api.WeatherAPIError("Could not connect")):
        r = client.post("/report", data={"city": "Kolkata", "start": "2025-01-01", "end": "2025-01-10"})
    assert r.status_code == 502 and b"Could not connect" in r.data


def test_path_traversal_blocked(client):
    assert client.get("/files/..%2F..%2Fetc/passwd").status_code == 404
    assert client.get("/files/x_20250101_20250102_abcdef12/app.py").status_code == 404
