"""Matplotlib chart generation (headless)."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # no display needed – safe inside Flask / Docker

import matplotlib.dates as mdates  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from . import config  # noqa: E402

# Figures are created with matplotlib.figure.Figure (not pyplot) so that concurrent
# requests in a threaded web server never share pyplot's global "current figure".
matplotlib.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 9,
    "axes.edgecolor": config.GRID,
    "axes.labelcolor": config.TEXT_SECONDARY,
    "axes.titlecolor": config.TEXT_PRIMARY,
    "axes.titlesize": 11,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "axes.axisbelow": True,
    "grid.color": config.GRID,
    "grid.linewidth": 0.6,
    "xtick.color": config.TEXT_SECONDARY,
    "ytick.color": config.TEXT_SECONDARY,
    "legend.frameon": False,
    "savefig.dpi": 150,
    "savefig.bbox": "tight",
})

FIGSIZE = (9, 3.6)
SHORT_RANGE_DAYS = 45  # show point markers when there are few points


def _new_axes():
    fig = Figure(figsize=FIGSIZE)
    return fig, fig.add_subplot()


def _marker_kw(df: pd.DataFrame) -> dict:
    return {"marker": "o", "markersize": 5} if len(df) <= SHORT_RANGE_DAYS else {}


def _format_dates(ax, df: pd.DataFrame) -> None:
    days = (df["date"].max() - df["date"].min()).days + 1
    if days <= 31:
        ax.xaxis.set_major_locator(mdates.DayLocator(interval=max(1, days // 10)))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    else:
        locator = mdates.AutoDateLocator(minticks=4, maxticks=10)
        ax.xaxis.set_major_locator(locator)
        ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
    lo, hi = df["date"].min(), df["date"].max()
    if days <= SHORT_RANGE_DAYS:  # pad so first/last points and bars are not clipped
        lo, hi = lo - pd.Timedelta(hours=18), hi + pd.Timedelta(hours=18)
    ax.set_xlim(lo, hi)
    for label in ax.get_xticklabels():
        label.set_rotation(0)
        label.set_horizontalalignment("center")
    ax.set_xlabel("Date")


def _save(fig, path: Path) -> Path:
    fig.savefig(path, facecolor="white")
    return path


def temperature_chart(df: pd.DataFrame, city: str, path: Path) -> Path:
    fig, ax = _new_axes()
    ax.fill_between(df["date"], df["temp_min_c"], df["temp_max_c"], color=config.GRID, alpha=0.6, linewidth=0)
    ax.plot(df["date"], df["temp_max_c"], color=config.COLOR_MAX, lw=2, label="Maximum", **_marker_kw(df))
    ax.plot(df["date"], df["temp_min_c"], color=config.COLOR_MIN, lw=2, label="Minimum", **_marker_kw(df))
    ax.set_title(f"Daily temperature – {city}")
    ax.set_ylabel("Temperature (°C)")
    ax.legend(loc="upper left", bbox_to_anchor=(0, 1.0), ncol=2)
    # direct labels at the right end of each line
    valid = df.dropna(subset=["temp_max_c", "temp_min_c"])
    for col in ("temp_max_c", "temp_min_c") if not valid.empty else ():
        last = valid.iloc[-1]
        ax.annotate(f"{last[col]:.1f} °C", (last["date"], last[col]), xytext=(4, 0),
                    textcoords="offset points", va="center", fontsize=8, color=config.TEXT_SECONDARY)
    ax.margins(y=0.15)
    _format_dates(ax, df)
    return _save(fig, path)


def rainfall_chart(df: pd.DataFrame, city: str, path: Path) -> Path:
    fig, ax = _new_axes()
    days = len(df)
    width = 0.8 if days <= 120 else 1.0
    ax.bar(df["date"], df["precipitation_mm"].fillna(0), width=width, color=config.COLOR_RAIN,
           edgecolor="white" if days <= 120 else config.COLOR_RAIN, linewidth=0.5 if days <= 120 else 0)
    ax.axhline(config.RAINY_DAY_MM, color=config.TEXT_SECONDARY, lw=0.8, ls="--",
               label=f"Rainy-day threshold ({config.RAINY_DAY_MM:g} mm)")
    # legend sits above the plot area (right of the title) so tall bars never hide it
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), borderaxespad=0.2)
    peak = df.loc[df["precipitation_mm"].idxmax()] if df["precipitation_mm"].notna().any() else None
    if peak is not None and peak["precipitation_mm"] > 0:
        ax.annotate(f"{peak['precipitation_mm']:.1f} mm", (peak["date"], peak["precipitation_mm"]),
                    xytext=(0, 4), textcoords="offset points", ha="center", fontsize=8,
                    color=config.TEXT_PRIMARY)
    if not (df["precipitation_mm"].fillna(0) > 0).any():
        ax.text(0.5, 0.6, "No measurable rainfall in this period", transform=ax.transAxes,
                ha="center", va="center", fontsize=10, color=config.TEXT_SECONDARY)
    ax.set_title(f"Daily rainfall – {city}  (total {df['precipitation_mm'].sum():.1f} mm)")
    ax.set_ylabel("Precipitation (mm)")
    top = float(df["precipitation_mm"].max(skipna=True) or 0)
    ax.set_ylim(0, max(top * 1.15, config.RAINY_DAY_MM * 3))  # headroom for the peak label
    ax.grid(axis="x", visible=False)
    _format_dates(ax, df)
    return _save(fig, path)


def humidity_chart(df: pd.DataFrame, city: str, path: Path) -> Path:
    fig, ax = _new_axes()
    if df["humidity_min_pct"].notna().any():
        ax.fill_between(df["date"], df["humidity_min_pct"], df["humidity_max_pct"],
                        color=config.COLOR_HUMIDITY, alpha=0.15, linewidth=0, label="Daily min–max range")
    ax.plot(df["date"], df["humidity_mean_pct"], color=config.COLOR_HUMIDITY, lw=2, label="Daily mean",
            **_marker_kw(df))
    mean = df["humidity_mean_pct"].mean()
    ax.axhline(mean, color=config.TEXT_SECONDARY, lw=0.8, ls="--", label=f"Period average ({mean:.0f}%)")
    ax.set_title(f"Daily relative humidity – {city}")
    ax.set_ylabel("Relative humidity (%)")
    ax.set_ylim(0, 105)
    ax.legend(loc="lower left", ncol=3)
    _format_dates(ax, df)
    return _save(fig, path)


def generate_all(df: pd.DataFrame, city: str, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    return {
        "temperature": temperature_chart(df, city, out_dir / "temperature.png"),
        "rainfall": rainfall_chart(df, city, out_dir / "rainfall.png"),
        "humidity": humidity_chart(df, city, out_dir / "humidity.png"),
    }
