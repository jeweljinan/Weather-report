# Historical Weather Data Analysis & PDF Report Generator

A Flask application that retrieves historical daily weather for any city from the free
[Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api),
cleans and analyses it with Pandas/NumPy, plots it with Matplotlib, and produces a
formatted PDF report with ReportLab. A command-line interface is included too.

## Features

| Requirement | Implementation |
|---|---|
| City + date range input | Flask form with **city autocomplete** (type "thri" → pick *Thrissur, Kerala, India*), date pickers, quick-range buttons; plus a CLI |
| Geocoding | Open-Meteo Geocoding API. A place picked from the suggestions is sent as its geocoding id and re-fetched on the server, so the exact place is used and coordinates are never taken from the browser. Free text (no suggestion picked, or the CLI) is matched smartly: `"Kharagpur, West Bengal, India"` uses the state/country to choose between places with the same name. state/country may come before or after the city, with or without commas (`kerala thrissur`, `Kolkata West Bengal`), and common abbreviations work (`USA`, `UK`, `WB`) |
| Weather parameters | Daily max / min / mean temperature, mean (and min/max) relative humidity, precipitation |
| Data processing | Duplicate dates removed, impossible values discarded, short temperature/humidity gaps (≤ 3 days) interpolated, empty days (archive lag) dropped; missing rainfall is **not** invented |
| Statistics | Avg / max / min temperature (with dates), avg humidity, total rainfall, max daily rainfall, rainy days, diurnal range, monthly breakdown |
| Trends | Linear temperature trend, hottest/coldest days, wet/dry spells, rainfall concentration, humidity–rain correlation, warmest/wettest months |
| Charts (Matplotlib) | Daily temperature (max/min), daily rainfall, daily humidity, all with titles, axis labels and units |
| PDF (ReportLab) | City, coordinates, date range, generation date, KPI summary, stats table, data-quality note, monthly table, charts, observations, conclusion |
| Error handling | Input validation (dates, range ≤ 5 years, past dates only, from 1940), unknown cities, API timeouts/connection/HTTP/rate-limit errors (automatic retry with backoff), all shown as friendly messages |
| Multi-user safety | Thread-safe chart rendering, atomic cache writes, unique folder per report, reports auto-deleted after 24 h |

**Bonus items done:** CSV export of processed data · on-disk API response cache (24 h) ·
unit tests (61, pytest) · Docker / Docker Compose.

## Project structure

```
app.py                    Flask web app
cli.py                    Command-line interface
weather_report/
  config.py               API URLs, limits, chart colours
  api.py                  Geocoding + archive client, error handling, caching
  processing.py           Cleaning, statistics, trend detection, validation
  charts.py               Matplotlib charts
  report.py               ReportLab PDF builder
  pipeline.py             Ties everything together (writes PDF, CSV, PNGs)
templates/, static/       Web UI
tests/                    pytest suite (API calls are mocked)
Dockerfile                Image definition (Python 3.11, Gunicorn, non-root user)
docker-compose.yml        web app + one-off `tests` and `cli` services
samples/                  Sample PDF reports, CSV data and chart images
```

## Setup

Requires [Docker](https://docs.docker.com/get-docker/) with the Compose plugin. Nothing else
needs to be installed on the host — Python 3.11 and all dependencies live in the image.

```bash
git clone https://github.com/jeweljinan/Weather-report.git
cd Weather-report
docker compose build
```

## Run the web app

```bash
docker compose up -d          # start in the background
```

Open <http://localhost:5000>, start typing a city (e.g. `thri`) and pick it from the
suggestions (arrow keys + Enter, or click), choose start and end dates, and click **Generate report**. The results page shows the summary, observations,
charts and a data preview, with **Download PDF**, **View PDF** and **Download CSV** buttons.

```bash
docker compose logs -f web    # follow logs
docker compose down           # stop (generated reports and API cache are kept in volumes)
docker compose down -v        # stop and delete the volumes too
PORT=8080 docker compose up -d   # use a different host port
```

The app runs under Gunicorn (2 workers) as a non-root user, with a health check. Generated
reports are stored in the `reports` volume and removed automatically after 24 hours; API
responses are cached for 24 hours in the `api-cache` volume.

## Run from the command line

```bash
mkdir -p samples-out
docker compose run --rm cli --city "Kharagpur, West Bengal, India" --start 2025-06-01 --end 2025-08-31
docker compose run --rm cli --city "Kolkata" --start 2025-01-01 --end 2025-12-31 --no-cache
```

The PDF, CSV and chart images are written to `./samples-out/<report-id>/` on the host.

## Run the tests

```bash
docker compose run --rm tests
```

After changing the code, run `docker compose build` (or `docker compose up -d --build`) so the
image picks up the changes.

## Samples

* `samples/weather_report_kharagpur_20250601_20250831.pdf` — Kharagpur, monsoon 2025 (92 days)
* `samples/weather_report_kolkata_20250101_20251231.pdf` — Kolkata, full year 2025
* `samples/weather_*.csv` — the matching processed data
* `samples/charts/` — the three Kharagpur charts as PNG

## Notes and assumptions

* The Open-Meteo archive lags real time by a few days; days with no data at the end of a
  range are dropped and reported in the data-quality note.
* A "rainy day" is one with ≥ 1 mm precipitation (WMO convention).
* Temperatures are °C, precipitation mm, relative humidity %. Dates are in the city's local time zone.
* Date ranges are limited to 5 years to keep charts readable.
