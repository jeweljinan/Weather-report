# Historical Weather Data Analysis & PDF Report Generator

A Flask application that retrieves historical daily weather for any city from the free
[Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api),
cleans and analyses it with Pandas/NumPy, plots it with Matplotlib, and produces a
formatted PDF report with ReportLab. A command-line interface is included too.

## Features

| Requirement | Implementation |
|---|---|
| City + date range input | Flask form (city with suggestions, date pickers, quick-range buttons) and CLI |
| Geocoding | Open-Meteo Geocoding API; `"Kharagpur, West Bengal, India"` uses the state/country to choose between places with the same name. Also accepts input without commas (`Kolkata West Bengal`) and common abbreviations (`USA`, `UK`, `WB`) |
| Weather parameters | Daily max / min / mean temperature, mean (and min/max) relative humidity, precipitation |
| Data processing | Duplicate dates removed, impossible values discarded, short temperature/humidity gaps (≤ 3 days) interpolated, empty days (archive lag) dropped; missing rainfall is **not** invented |
| Statistics | Avg / max / min temperature (with dates), avg humidity, total rainfall, max daily rainfall, rainy days, diurnal range, monthly breakdown |
| Trends | Linear temperature trend, hottest/coldest days, wet/dry spells, rainfall concentration, humidity–rain correlation, warmest/wettest months |
| Charts (Matplotlib) | Daily temperature (max/min), daily rainfall, daily humidity, all with titles, axis labels and units |
| PDF (ReportLab) | City, coordinates, date range, generation date, KPI summary, stats table, data-quality note, monthly table, charts, observations, conclusion |
| Error handling | Input validation (dates, range ≤ 5 years, past dates only, from 1940), unknown cities, API timeouts/connection/HTTP/rate-limit errors (automatic retry with backoff), all shown as friendly messages |
| Multi-user safety | Thread-safe chart rendering, atomic cache writes, unique folder per report, reports auto-deleted after 24 h |

**Bonus items done:** CSV export of processed data · on-disk API response cache (24 h) ·
unit tests (42, pytest) · Dockerfile.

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
samples/                  Sample PDF reports, CSV data and chart images
```

## Setup

Requires Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Run the web app

```bash
python app.py
```

Open <http://localhost:5000>, enter a city (e.g. `Kolkata, West Bengal, India`), pick start
and end dates, and click **Generate report**. The results page shows the summary, observations,
charts and a data preview, with **Download PDF**, **View PDF** and **Download CSV** buttons.
Generated files are stored in `output/<report-id>/`.

## Run from the command line

```bash
python cli.py --city "Kharagpur, West Bengal, India" --start 2025-06-01 --end 2025-08-31
python cli.py --city "Kolkata" --start 2025-01-01 --end 2025-12-31 --out reports --no-cache
```

## Run the tests

```bash
python -m pytest -q
```

## Docker

```bash
docker build -t weather-report .
docker run -p 5000:5000 weather-report
```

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
