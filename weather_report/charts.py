"""Matplotlib chart generation (headless)."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # no display needed – safe inside Flask / Docker

import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from . import config  # noqa: E402

plt.rcParams.update({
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


def _format_dates(ax, df: pd.DataFrame) -> None:
    days = (df["date"].max() - df["date"].min()).days + 1
    if days <= 31:
        ax.xaxis.set_major_locator(mdates.DayLocator(interval=max(1, days // 10)))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    else:
        locator = mdates.AutoDateLocator(minticks=4, maxticks=10)
        ax.xaxis.set_major_locator(locator)
        ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
    ax.set_xlim(df["date"].min(), df["date"].max())
    for label in ax.get_xticklabels():
        label.set_rotation(0)
        label.set_horizontalalignment("center")
    ax.set_xlabel("Date")


def _save(fig, path: Path) -> Path:
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def temperature_chart(df: pd.DataFrame, city: str, path: Path) -> Path:
    fig, ax = plt.subplots(figsize=FIGSIZE)
    ax.fill_between(df["date"], df["temp_min_c"], df["temp_max_c"], color=config.GRID, alpha=0.6, linewidth=0)
    ax.plot(df["date"], df["temp_max_c"], color=config.COLOR_MAX, lw=2, label="Maximum")
    ax.plot(df["date"], df["temp_min_c"], color=config.COLOR_MIN, lw=2, label="Minimum")
    ax.set_title(f"Daily temperature – {city}")
    ax.set_ylabel("Temperature (°C)")
    ax.legend(loc="upper left", bbox_to_anchor=(0, 1.0), ncol=2)
    # direct labels at the right end of each line
    last = df.dropna(subset=["temp_max_c", "temp_min_c"]).iloc[-1]
    for col, color in (("temp_max_c", config.COLOR_MAX), ("temp_min_c", config.COLOR_MIN)):
        ax.annotate(f"{last[col]:.1f} °C", (last["date"], last[col]), xytext=(4, 0),
                    textcoords="offset points", va="center", fontsize=8, color=config.TEXT_SECONDARY)
    ax.margins(y=0.15)
    _format_dates(ax, df)
    return _save(fig, path)


def rainfall_chart(df: pd.DataFrame, city: str, path: Path) -> Path:
    fig, ax = plt.subplots(figsize=FIGSIZE)
    days = len(df)
    width = 0.8 if days <= 120 else 1.0
    ax.bar(df["date"], df["precipitation_mm"].fillna(0), width=width, color=config.COLOR_RAIN,
           edgecolor="white" if days <= 120 else config.COLOR_RAIN, linewidth=0.5 if days <= 120 else 0)
    ax.axhline(config.RAINY_DAY_MM, color=config.TEXT_SECONDARY, lw=0.8, ls="--",
               label=f"Rainy-day threshold ({config.RAINY_DAY_MM:g} mm)")
    ax.legend(loc="upper right")
    peak = df.loc[df["precipitation_mm"].idxmax()] if df["precipitation_mm"].notna().any() else None
    if peak is not None and peak["precipitation_mm"] > 0:
        ax.annotate(f"{peak['precipitation_mm']:.1f} mm", (peak["date"], peak["precipitation_mm"]),
                    xytext=(0, 4), textcoords="offset points", ha="center", fontsize=8,
                    color=config.TEXT_PRIMARY)
    ax.set_title(f"Daily rainfall – {city}  (total {df['precipitation_mm'].sum():.1f} mm)")
    ax.set_ylabel("Precipitation (mm)")
    ax.set_ylim(bottom=0)
    ax.margins(y=0.12)
    ax.grid(axis="x", visible=False)
    _format_dates(ax, df)
    return _save(fig, path)


def humidity_chart(df: pd.DataFrame, city: str, path: Path) -> Path:
    fig, ax = plt.subplots(figsize=FIGSIZE)
    if df["humidity_min_pct"].notna().any():
        ax.fill_between(df["date"], df["humidity_min_pct"], df["humidity_max_pct"],
                        color=config.COLOR_HUMIDITY, alpha=0.15, linewidth=0, label="Daily min–max range")
    ax.plot(df["date"], df["humidity_mean_pct"], color=config.COLOR_HUMIDITY, lw=2, label="Daily mean")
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
