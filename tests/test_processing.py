from datetime import date

import numpy as np
import pandas as pd
import pytest

from weather_report import processing as p


def payload(n=10, **overrides):
    dates = pd.date_range("2025-06-01", periods=n).strftime("%Y-%m-%d").tolist()
    daily = {
        "time": dates,
        "temperature_2m_max": [30.0 + i for i in range(n)],
        "temperature_2m_min": [20.0 + i for i in range(n)],
        "temperature_2m_mean": [25.0 + i for i in range(n)],
        "relative_humidity_2m_mean": [70.0] * n,
        "relative_humidity_2m_max": [90.0] * n,
        "relative_humidity_2m_min": [50.0] * n,
        "precipitation_sum": [0.0, 5.0, 12.0, 0.0, 0.5, 0.0, 0.0, 30.0, 2.0, 0.0][:n],
    }
    daily.update(overrides)
    return {"daily": daily}


def test_statistics_basic():
    df, _ = p.clean(p.to_dataframe(payload()))
    s = p.compute_statistics(df)
    assert s["days"] == 10
    assert s["avg_temp_c"] == pytest.approx(29.5)
    assert s["max_temp_c"] == 39.0 and s["max_temp_date"] == date(2025, 6, 10)
    assert s["min_temp_c"] == 20.0 and s["min_temp_date"] == date(2025, 6, 1)
    assert s["avg_humidity_pct"] == 70.0
    assert s["total_rain_mm"] == pytest.approx(49.5)
    assert s["max_daily_rain_mm"] == 30.0 and s["max_daily_rain_date"] == date(2025, 6, 8)
    assert s["rainy_days"] == 4  # 5, 12, 30, 2 (0.5 is below 1 mm)


def test_duplicates_removed():
    raw = p.to_dataframe(payload())
    raw = pd.concat([raw, raw.iloc[[2, 3]]], ignore_index=True)
    df, rep = p.clean(raw)
    assert rep.duplicates_removed == 2
    assert len(df) == 10
    assert df["date"].is_monotonic_increasing


def test_missing_values_interpolated_and_rain_not_invented():
    tmax = [30.0 + i for i in range(10)]
    tmax[4] = None
    rain = [0.0, 5.0, None, 0.0, 0.5, 0.0, 0.0, 30.0, 2.0, 0.0]
    df, rep = p.clean(p.to_dataframe(payload(temperature_2m_max=tmax, precipitation_sum=rain)))
    assert df.loc[4, "temp_max_c"] == pytest.approx(34.0)
    assert np.isnan(df.loc[2, "precipitation_mm"])
    assert rep.missing_before == {"temp_max_c": 1, "precipitation_mm": 1}
    assert p.compute_statistics(df)["total_rain_mm"] == pytest.approx(37.5)


def test_trailing_empty_days_dropped():
    n = 10
    nulls = {k: [*v[:8], None, None] for k, v in payload()["daily"].items() if k != "time"}
    df, rep = p.clean(p.to_dataframe(payload(**nulls)))
    assert len(df) == 8 and rep.empty_rows_dropped == 2


def test_invalid_humidity_discarded():
    hum = [70.0] * 10
    hum[0] = 150.0
    df, rep = p.clean(p.to_dataframe(payload(relative_humidity_2m_mean=hum)))
    assert rep.invalid_values == 1
    assert df["humidity_mean_pct"].max() <= 100


def test_mean_temp_derived_when_missing():
    df, _ = p.clean(p.to_dataframe(payload(temperature_2m_mean=[None] * 10)))
    assert df.loc[0, "temp_mean_c"] == pytest.approx(25.0)


def test_all_empty_raises():
    nulls = {k: [None] * 10 for k in payload()["daily"] if k != "time"}
    with pytest.raises(ValueError):
        p.clean(p.to_dataframe(payload(**nulls)))


def test_trends_detect_warming():
    df, _ = p.clean(p.to_dataframe(payload()))
    obs = p.detect_trends(df, p.compute_statistics(df))
    assert any("warming" in o for o in obs)


@pytest.mark.parametrize("start,end,msg", [
    (date(2025, 2, 1), date(2025, 1, 1), "before"),
    (date(1930, 1, 1), date(1930, 2, 1), "1940"),
    (date(2026, 1, 1), date(2026, 12, 6), "past"),
    (date(2000, 1, 1), date(2010, 1, 1), "limited"),
])
def test_date_validation(start, end, msg):
    with pytest.raises(ValueError, match=msg):
        p.validate_date_range(start, end, today=date(2026, 12, 6))


def test_parse_date_rejects_garbage():
    with pytest.raises(ValueError):
        p.parse_date("06/01/2025", "Start date")
