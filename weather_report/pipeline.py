"""End-to-end pipeline: geocode -> fetch -> clean -> analyse -> chart -> PDF + CSV."""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from . import api, charts, config, processing, report


@dataclass
class ReportResult:
    report_id: str
    location: api.Location
    stats: dict
    observations: list[str]
    conclusion: str
    cleaning: processing.CleaningReport
    monthly: pd.DataFrame
    data: pd.DataFrame
    out_dir: Path
    pdf_path: Path
    csv_path: Path
    chart_paths: dict[str, Path]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "city"


def generate_report(
    city: str,
    start: date,
    end: date,
    output_root: Path | None = None,
    use_cache: bool = True,
    today: date | None = None,
) -> ReportResult:
    processing.validate_date_range(start, end, today=today)
    location = api.geocode(city, use_cache=use_cache)
    payload = api.fetch_daily_weather(location, start, end, use_cache=use_cache)

    raw = processing.to_dataframe(payload)
    df, cleaning = processing.clean(raw)
    stats = processing.compute_statistics(df)
    observations = processing.detect_trends(df, stats)
    conclusion = processing.conclusion(stats)
    monthly = processing.monthly_summary(df)

    report_id = f"{_slug(location.name)}_{start:%Y%m%d}_{end:%Y%m%d}_{uuid.uuid4().hex[:8]}"
    out_dir = (output_root or config.OUTPUT_DIR) / report_id
    out_dir.mkdir(parents=True, exist_ok=True)

    csv_path = out_dir / f"weather_{_slug(location.name)}_{start:%Y%m%d}_{end:%Y%m%d}.csv"
    export = df.copy()
    export.insert(0, "city", location.display_name)
    export["date"] = export["date"].dt.strftime("%Y-%m-%d")
    export.to_csv(csv_path, index=False)

    chart_paths = charts.generate_all(df, location.name, out_dir)
    pdf_path = out_dir / f"weather_report_{_slug(location.name)}_{start:%Y%m%d}_{end:%Y%m%d}.pdf"
    report.build_pdf(pdf_path, location, stats, observations, conclusion, chart_paths, cleaning,
                     monthly=monthly, generated=datetime.now())

    return ReportResult(report_id, location, stats, observations, conclusion, cleaning, monthly, df,
                        out_dir, pdf_path, csv_path, chart_paths)
