"""Cleaning, statistics and trend detection for daily weather data."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

import numpy as np
import pandas as pd

from . import config

# API field -> tidy column name
COLUMN_MAP = {
    "time": "date",
    "temperature_2m_max": "temp_max_c",
    "temperature_2m_min": "temp_min_c",
    "temperature_2m_mean": "temp_mean_c",
    "relative_humidity_2m_mean": "humidity_mean_pct",
    "relative_humidity_2m_max": "humidity_max_pct",
    "relative_humidity_2m_min": "humidity_min_pct",
    "precipitation_sum": "precipitation_mm",
}
NUMERIC_COLUMNS = [c for c in COLUMN_MAP.values() if c != "date"]
INTERPOLATE_COLUMNS = [c for c in NUMERIC_COLUMNS if c != "precipitation_mm"]


def plural(n: int, word: str) -> str:
    """plural(1, "day") -> '1 day'; plural(3, "day") -> '3 days'."""
    return f"{n} {word}{'' if n == 1 else 's'}"


# --------------------------------------------------------------------------- validation
def parse_date(value: str, label: str) -> date:
    try:
        return datetime.strptime((value or "").strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"{label} must be a valid date in YYYY-MM-DD format.") from exc


def validate_date_range(start: date, end: date, today: date | None = None) -> None:
    today = today or date.today()
    earliest = date.fromisoformat(config.EARLIEST_DATE)
    if start > end:
        raise ValueError("Start date must be on or before the end date.")
    if start < earliest:
        raise ValueError(f"Historical data is only available from {config.EARLIEST_DATE}.")
    if end >= today:
        raise ValueError("End date must be in the past (historical data only).")
    if (end - start).days + 1 > config.MAX_RANGE_DAYS:
        raise ValueError(f"Date range is limited to {config.MAX_RANGE_YEARS} years "
                         f"({config.MAX_RANGE_DAYS} days). Please choose a shorter range.")


# --------------------------------------------------------------------------- cleaning
@dataclass
class CleaningReport:
    raw_rows: int = 0
    duplicates_removed: int = 0
    invalid_values: int = 0
    missing_before: dict[str, int] = field(default_factory=dict)
    values_interpolated: int = 0
    empty_rows_dropped: int = 0
    final_rows: int = 0

    @property
    def total_missing(self) -> int:
        return sum(self.missing_before.values())


def to_dataframe(payload: dict) -> pd.DataFrame:
    """Convert an Open-Meteo archive payload into a raw DataFrame."""
    daily = payload.get("daily") or {}
    if "time" not in daily:
        raise ValueError("Payload has no 'daily.time' field.")
    df = pd.DataFrame(daily)
    df = df.rename(columns=COLUMN_MAP)
    for col in NUMERIC_COLUMNS:
        if col not in df.columns:
            df[col] = np.nan
    return df[["date", *NUMERIC_COLUMNS]]


def clean(df: pd.DataFrame) -> tuple[pd.DataFrame, CleaningReport]:
    """Remove duplicates, invalid values and fill short gaps.

    * Duplicate dates -> keep the last record.
    * Physically impossible values (humidity outside 0-100, negative rain) -> NaN.
    * Temperature / humidity gaps of up to 3 days -> linear interpolation.
    * Missing mean temperature -> (max + min) / 2 when both are present.
    * Missing rainfall is *not* invented; it stays NaN and is excluded from totals.
    * Rows with no data at all (e.g. archive lag for recent days) are dropped.
    """
    rep = CleaningReport(raw_rows=len(df))
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])
    for col in NUMERIC_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    before = len(df)
    df = df.sort_values("date").drop_duplicates(subset="date", keep="last")
    rep.duplicates_removed = before - len(df)

    hum_cols = ["humidity_mean_pct", "humidity_max_pct", "humidity_min_pct"]
    invalid = df[hum_cols].lt(0) | df[hum_cols].gt(100)
    invalid_rain = df["precipitation_mm"].lt(0)
    rep.invalid_values = int(invalid.values.sum() + invalid_rain.sum())
    df[hum_cols] = df[hum_cols].mask(invalid)
    df.loc[invalid_rain, "precipitation_mm"] = np.nan

    rep.missing_before = {c: int(n) for c, n in df[NUMERIC_COLUMNS].isna().sum().items() if n}

    before = len(df)
    df = df.dropna(subset=NUMERIC_COLUMNS, how="all")
    rep.empty_rows_dropped = before - len(df)

    df = df.set_index("date")
    na_before = int(df[INTERPOLATE_COLUMNS].isna().values.sum())
    df[INTERPOLATE_COLUMNS] = df[INTERPOLATE_COLUMNS].interpolate(
        method="time", limit=3, limit_area="inside"
    )
    derived = df["temp_mean_c"].isna() & df["temp_max_c"].notna() & df["temp_min_c"].notna()
    df.loc[derived, "temp_mean_c"] = (df.loc[derived, "temp_max_c"] + df.loc[derived, "temp_min_c"]) / 2
    rep.values_interpolated = na_before - int(df[INTERPOLATE_COLUMNS].isna().values.sum())

    df = df.reset_index()
    df["temp_range_c"] = df["temp_max_c"] - df["temp_min_c"]
    df[NUMERIC_COLUMNS + ["temp_range_c"]] = df[NUMERIC_COLUMNS + ["temp_range_c"]].round(2)
    rep.final_rows = len(df)
    if df.empty:
        raise ValueError("No usable weather data remained after cleaning.")
    return df, rep


# --------------------------------------------------------------------------- statistics
def _row_at(df: pd.DataFrame, col: str, fn: str) -> tuple[float | None, date | None]:
    s = df[col].dropna()
    if s.empty:
        return None, None
    idx = s.idxmax() if fn == "max" else s.idxmin()
    return float(s[idx]), df.loc[idx, "date"].date()


def compute_statistics(df: pd.DataFrame) -> dict:
    max_t, max_t_day = _row_at(df, "temp_max_c", "max")
    min_t, min_t_day = _row_at(df, "temp_min_c", "min")
    max_rain, max_rain_day = _row_at(df, "precipitation_mm", "max")
    rain = df["precipitation_mm"]

    def mean(col: str) -> float | None:
        v = df[col].mean()
        return None if pd.isna(v) else round(float(v), 2)

    return {
        "days": int(len(df)),
        "start": df["date"].min().date(),
        "end": df["date"].max().date(),
        "avg_temp_c": mean("temp_mean_c"),
        "avg_max_temp_c": mean("temp_max_c"),
        "avg_min_temp_c": mean("temp_min_c"),
        "max_temp_c": max_t,
        "max_temp_date": max_t_day,
        "min_temp_c": min_t,
        "min_temp_date": min_t_day,
        "avg_temp_range_c": mean("temp_range_c"),
        "avg_humidity_pct": mean("humidity_mean_pct"),
        "total_rain_mm": round(float(rain.sum(skipna=True)), 2),
        "max_daily_rain_mm": max_rain,
        "max_daily_rain_date": max_rain_day,
        "rainy_days": int((rain >= config.RAINY_DAY_MM).sum()),
        "rain_days_reported": int(rain.notna().sum()),
    }


def _longest_run(mask: pd.Series) -> int:
    best = run = 0
    for v in mask:
        run = run + 1 if v else 0
        best = max(best, run)
    return best


def monthly_summary(df: pd.DataFrame) -> pd.DataFrame:
    g = df.set_index("date").resample("MS")
    out = pd.DataFrame({
        "avg_temp_c": g["temp_mean_c"].mean(),
        "max_temp_c": g["temp_max_c"].max(),
        "min_temp_c": g["temp_min_c"].min(),
        "avg_humidity_pct": g["humidity_mean_pct"].mean(),
        "total_rain_mm": g["precipitation_mm"].sum(min_count=1),
        "rainy_days": g["precipitation_mm"].apply(lambda s: int((s >= config.RAINY_DAY_MM).sum())),
    }).round(1)
    out.index = out.index.strftime("%b %Y")
    out.index.name = "month"
    return out


def detect_trends(df: pd.DataFrame, stats: dict) -> list[str]:
    """Return plain-English observations about patterns in the data."""
    obs: list[str] = []
    n = len(df)

    # Temperature trend: least-squares slope of mean temperature over time.
    t = df[["date", "temp_mean_c"]].dropna()
    if len(t) >= 7:
        x = (t["date"] - t["date"].min()).dt.days.to_numpy(dtype=float)
        slope = float(np.polyfit(x, t["temp_mean_c"].to_numpy(), 1)[0])
        change = slope * (x.max() - x.min())
        if abs(change) < 1.0:
            obs.append(f"Mean temperature stayed broadly stable across the period "
                       f"(net linear change {change:+.1f} °C).")
        else:
            word = "warming" if change > 0 else "cooling"
            obs.append(f"A {word} trend is visible: mean temperature changed by about "
                       f"{change:+.1f} °C over the period ({slope * 7:+.2f} °C per week).")

    if stats["max_temp_c"] is not None:
        obs.append(f"The hottest day was {stats['max_temp_date']:%d %b %Y} "
                   f"({stats['max_temp_c']:.1f} °C) and the coldest night was "
                   f"{stats['min_temp_date']:%d %b %Y} ({stats['min_temp_c']:.1f} °C).")
    if stats["avg_temp_range_c"] is not None:
        obs.append(f"The average day-night temperature swing was {stats['avg_temp_range_c']:.1f} °C.")

    # Rainfall pattern
    rain = df["precipitation_mm"]
    if stats["rain_days_reported"]:
        pct = 100 * stats["rainy_days"] / stats["rain_days_reported"]
        dry_spell = _longest_run(rain.fillna(0) < config.RAINY_DAY_MM)
        wet_spell = _longest_run(rain.fillna(0) >= config.RAINY_DAY_MM)
        obs.append(f"Rain (≥ {config.RAINY_DAY_MM:g} mm) fell on {stats['rainy_days']} of "
                   f"{plural(stats['rain_days_reported'], 'day')} ({pct:.0f}%). Longest dry spell: "
                   f"{plural(dry_spell, 'day')}; longest wet spell: {plural(wet_spell, 'day')}.")
        total = stats["total_rain_mm"]
        if total > 0 and stats["max_daily_rain_mm"]:
            share = 100 * stats["max_daily_rain_mm"] / total
            obs.append(f"The wettest day ({stats['max_daily_rain_date']:%d %b %Y}) delivered "
                       f"{stats['max_daily_rain_mm']:.1f} mm, {share:.0f}% of the period's total rainfall.")
        elif total == 0:
            obs.append("No measurable rainfall was recorded in the selected period.")

    # Humidity vs rain relationship
    pair = df[["humidity_mean_pct", "precipitation_mm"]].dropna()
    if len(pair) >= 10 and pair["precipitation_mm"].std() > 0 and pair["humidity_mean_pct"].std() > 0:
        r = float(pair.corr().iloc[0, 1])
        strength = "strong" if abs(r) >= 0.6 else "moderate" if abs(r) >= 0.3 else "weak"
        obs.append(f"Humidity and rainfall show a {strength} {'positive' if r >= 0 else 'negative'} "
                   f"correlation (r = {r:.2f}).")

    # Seasonal / monthly pattern
    if n > 45:
        m = monthly_summary(df)
        if m["avg_temp_c"].notna().any():
            obs.append(f"Warmest month: {m['avg_temp_c'].idxmax()} "
                       f"(avg {m['avg_temp_c'].max():.1f} °C); coolest month: "
                       f"{m['avg_temp_c'].idxmin()} (avg {m['avg_temp_c'].min():.1f} °C).")
        if m["total_rain_mm"].notna().any() and m["total_rain_mm"].max() > 0:
            obs.append(f"Wettest month: {m['total_rain_mm'].idxmax()} "
                       f"({m['total_rain_mm'].max():.0f} mm).")
    return obs


def conclusion(stats: dict) -> str:
    """One-paragraph overall characterisation of the period."""
    avg_t = stats["avg_temp_c"]
    hum = stats["avg_humidity_pct"]
    temp_word = ("very hot" if avg_t >= 32 else "hot" if avg_t >= 27 else "warm" if avg_t >= 20
                 else "mild" if avg_t >= 12 else "cool" if avg_t >= 5 else "cold") if avg_t is not None else "unknown"
    hum_word = ("very humid" if hum >= 80 else "humid" if hum >= 65 else "moderately humid" if hum >= 45
                else "dry") if hum is not None else "unknown humidity"
    rain_rate = stats["total_rain_mm"] / max(stats["days"], 1)
    rain_word = ("very wet" if rain_rate >= 8 else "wet" if rain_rate >= 3 else "occasionally rainy"
                 if rain_rate >= 0.5 else "largely dry")
    return (f"Overall the period was {temp_word} and {hum_word}, averaging {avg_t:.1f} °C with "
            f"{hum:.0f}% relative humidity, and {rain_word} with {stats['total_rain_mm']:.1f} mm of "
            f"rain over {plural(stats['days'], 'day')} (≈{rain_rate:.1f} mm/day).") if avg_t is not None and hum is not None \
        else "Insufficient data to characterise the period."
