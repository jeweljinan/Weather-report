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


# ---- regressions found during manual user testing
def _post_with(client, payload, start, end):
    loc = api.Location("Kolkata", 22.57, 88.36, "India", "West Bengal", "Asia/Kolkata")
    with mock.patch.object(api, "geocode", return_value=loc), \
         mock.patch.object(api, "fetch_daily_weather", return_value=payload):
        return client.post("/report", data={"city": "Kolkata", "start": start.isoformat(), "end": end.isoformat()})


def test_single_day_report(client):
    day = date.today() - timedelta(days=10)
    r = _post_with(client, fake_payload(day, 1), day, day)
    html = r.data.decode()
    assert r.status_code == 200 and "· 1 day ·" in html and "1 days" not in html


def test_missing_humidity_and_partial_temps_render(client):
    start = date.today() - timedelta(days=40)
    p = fake_payload(start, 20)
    for k in ("relative_humidity_2m_mean", "relative_humidity_2m_max", "relative_humidity_2m_min"):
        p["daily"][k] = [None] * 20
    p["daily"]["temperature_2m_max"][5:8] = [None] * 3
    r = _post_with(client, p, start, start + timedelta(days=19))
    assert r.status_code == 200 and "n/a" in r.data.decode()


def test_get_report_redirects_home(client):
    r = client.get("/report")
    assert r.status_code == 302 and r.headers["Location"].endswith("/")


def test_range_message_is_readable(client):
    r = client.post("/report", data={"city": "Kolkata", "start": "2015-01-01", "end": "2024-12-31"})
    assert r.status_code == 400 and b"5 years" in r.data


def test_old_reports_cleaned_up(tmp_path):
    import os, time
    from weather_report.pipeline import cleanup_old_reports
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir(); new.mkdir()
    os.utime(old, (time.time() - 48 * 3600,) * 2)
    assert cleanup_old_reports(tmp_path, max_age_hours=24) == 1
    assert not old.exists() and new.exists()


def test_concurrent_chart_generation_is_isolated(tmp_path):
    """Charts drawn in parallel threads must not bleed into each other."""
    import hashlib
    from concurrent.futures import ThreadPoolExecutor
    from weather_report import charts, processing

    def render(i):
        df, _ = processing.clean(processing.to_dataframe(fake_payload(date(2025, 1, 1), 30 + i % 2 * 30)))
        out = tmp_path / str(i)
        paths = charts.generate_all(df, f"City{i % 2}", out)
        return i % 2, tuple(hashlib.md5(p.read_bytes()).hexdigest() for p in paths.values())

    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(render, range(16)))
    by_kind = {}
    for kind, h in results:
        by_kind.setdefault(kind, set()).add(h)
    assert all(len(v) == 1 for v in by_kind.values())
    assert by_kind[0] != by_kind[1]


# ---- autocomplete
def test_places_endpoint(client):
    loc = api.Location("Thrissur", 10.52, 76.21, "India", "Kerala", "Asia/Kolkata", id=1254187)
    with mock.patch.object(api, "search_places", return_value=[loc]):
        r = client.get("/api/places?q=thri")
    assert r.status_code == 200
    assert r.get_json() == [{"id": 1254187, "label": "Thrissur, Kerala, India", "name": "Thrissur",
                             "admin1": "Kerala", "country": "India", "latitude": 10.52, "longitude": 76.21}]


def test_places_endpoint_short_query_and_api_error(client):
    assert client.get("/api/places?q=t").get_json() == []
    with mock.patch.object(api, "search_places", side_effect=api.WeatherAPIError("down")):
        r = client.get("/api/places?q=thri")
    assert r.status_code == 502 and r.get_json()["error"] == "down"


def test_report_with_selected_place_uses_id_not_text(client):
    loc = api.Location("Thrissur", 10.52, 76.21, "India", "Kerala", "Asia/Kolkata", id=1254187)
    start = date.today() - timedelta(days=40)
    with mock.patch.object(api, "location_by_id", return_value=loc) as by_id, \
         mock.patch.object(api, "geocode") as geo, \
         mock.patch.object(api, "fetch_daily_weather", return_value=fake_payload(start, 10)):
        r = client.post("/report", data={"city": "anything the user typed", "place_id": "1254187",
                                         "start": start.isoformat(), "end": (start + timedelta(days=9)).isoformat()})
    assert r.status_code == 200 and "Thrissur, Kerala, India" in r.data.decode()
    by_id.assert_called_once_with(1254187)
    geo.assert_not_called()


@pytest.mark.parametrize("bad", ["abc", "-1", "1; DROP", "9" * 20])
def test_report_rejects_tampered_place_id(client, bad):
    r = client.post("/report", data={"city": "Kolkata", "place_id": bad, "start": "2025-01-01", "end": "2025-01-10"})
    assert r.status_code == 400 and b"Invalid place selection" in r.data


def test_pdf_handles_markup_characters_in_names(client):
    loc = api.Location("Fort <Kochi> & Co", 9.96, 76.24, "India", "Kerala", "Asia/Kolkata")
    start = date.today() - timedelta(days=40)
    with mock.patch.object(api, "geocode", return_value=loc), \
         mock.patch.object(api, "fetch_daily_weather", return_value=fake_payload(start, 10)):
        r = client.post("/report", data={"city": "x y", "start": start.isoformat(),
                                         "end": (start + timedelta(days=9)).isoformat()})
    assert r.status_code == 200
    assert "Fort &lt;Kochi&gt; &amp; Co" in r.data.decode()   # HTML-escaped on the page too
