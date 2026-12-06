"""Command-line interface.

Example:
    python cli.py --city "Kharagpur, West Bengal, India" --start 2025-06-01 --end 2025-08-31
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from weather_report.api import WeatherAPIError
from weather_report.pipeline import generate_report
from weather_report.processing import parse_date


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate a historical weather PDF report.")
    ap.add_argument("--city", required=True, help='e.g. "Kolkata, West Bengal, India"')
    ap.add_argument("--start", required=True, help="Start date YYYY-MM-DD")
    ap.add_argument("--end", required=True, help="End date YYYY-MM-DD")
    ap.add_argument("--out", type=Path, default=None, help="Output root directory (default: ./output)")
    ap.add_argument("--no-cache", action="store_true", help="Bypass the local API cache")
    args = ap.parse_args(argv)

    try:
        start, end = parse_date(args.start, "Start date"), parse_date(args.end, "End date")
        result = generate_report(args.city, start, end, output_root=args.out, use_cache=not args.no_cache)
    except (ValueError, WeatherAPIError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    s = result.stats
    print(f"Location : {result.location.display_name}")
    print(f"Period   : {s['start']} to {s['end']} ({s['days']} days)")
    print(f"Avg temp : {s['avg_temp_c']} °C  (max {s['max_temp_c']}, min {s['min_temp_c']})")
    print(f"Humidity : {s['avg_humidity_pct']} %")
    print(f"Rainfall : {s['total_rain_mm']} mm total, {s['max_daily_rain_mm']} mm max/day")
    print(f"PDF      : {result.pdf_path}")
    print(f"CSV      : {result.csv_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
