"""PDF report generation with ReportLab Platypus."""
from __future__ import annotations

from datetime import datetime
from xml.sax.saxutils import escape
from pathlib import Path

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

from .api import Location
from .processing import CleaningReport, plural

ACCENT = colors.HexColor("#257de0")
INK = colors.HexColor("#191919")
MUTED = colors.HexColor("#666666")
RULE = colors.HexColor("#e5e5e5")
ZEBRA = colors.HexColor("#f6f8fb")


def _register_fonts() -> tuple[str, str]:
    """Use DejaVu (ships with matplotlib) so °, ≥, – render correctly; fall back to Helvetica."""
    try:
        import matplotlib
        font_dir = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        pdfmetrics.registerFont(TTFont("DejaVu", str(font_dir / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(font_dir / "DejaVuSans-Bold.ttf")))
        return "DejaVu", "DejaVu-Bold"
    except Exception:  # pragma: no cover - font fallback
        return "Helvetica", "Helvetica-Bold"


FONT, FONT_BOLD = _register_fonts()


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("title", parent=base["Title"], fontName=FONT_BOLD, fontSize=20,
                                leading=24, textColor=INK, alignment=TA_LEFT, spaceAfter=2),
        "subtitle": ParagraphStyle("subtitle", fontName=FONT, fontSize=11, leading=15, textColor=MUTED),
        "h2": ParagraphStyle("h2", fontName=FONT_BOLD, fontSize=13, leading=17, textColor=INK,
                             spaceBefore=12, spaceAfter=6),
        "body": ParagraphStyle("body", fontName=FONT, fontSize=9.5, leading=14, textColor=INK),
        "bullet": ParagraphStyle("bullet", fontName=FONT, fontSize=9.5, leading=14, textColor=INK,
                                 leftIndent=12, bulletIndent=2, spaceAfter=3),
        "small": ParagraphStyle("small", fontName=FONT, fontSize=8, leading=11, textColor=MUTED),
        "cell": ParagraphStyle("cell", fontName=FONT, fontSize=9, leading=12, textColor=INK),
        "cell_b": ParagraphStyle("cell_b", fontName=FONT_BOLD, fontSize=9, leading=12, textColor=INK),
    }


def _fmt(v, unit: str = "", digits: int = 1) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "n/a"
    return f"{v:.{digits}f}{unit}"


def _table(rows: list[list], col_widths: list[float], header: bool = True) -> Table:
    t = Table(rows, colWidths=col_widths, hAlign="LEFT")
    style = [
        ("FONT", (0, 0), (-1, -1), FONT, 9),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
    ]
    if header:
        style += [
            ("FONT", (0, 0), (-1, 0), FONT_BOLD, 9),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ]
        for i in range(2, len(rows), 2):
            style.append(("BACKGROUND", (0, i), (-1, i), ZEBRA))
    t.setStyle(TableStyle(style))
    return t


def _on_page(canvas, doc, location: Location, generated: datetime) -> None:
    canvas.saveState()
    w, h = A4
    canvas.setFillColor(ACCENT)
    canvas.rect(0, h - 6 * mm, w, 6 * mm, stroke=0, fill=1)
    canvas.setFont(FONT, 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 10 * mm,
                      f"Historical Weather Report · {location.display_name} · Data: Open-Meteo Historical Weather API")
    canvas.drawRightString(w - 18 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def build_pdf(
    out_path: Path,
    location: Location,
    stats: dict,
    observations: list[str],
    conclusion: str,
    charts: dict[str, Path],
    cleaning: CleaningReport,
    monthly: pd.DataFrame | None = None,
    generated: datetime | None = None,
) -> Path:
    generated = generated or datetime.now()
    s = _styles()
    doc = SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=18 * mm,
                            title=f"Weather report – {location.display_name}",
                            author="Weather Report Generator")
    width = A4[0] - 36 * mm
    story: list = []

    # ---- header
    story += [
        Paragraph("Historical Weather Report", s["title"]),
        Paragraph(escape(location.display_name), s["subtitle"]),
        Spacer(1, 6),
    ]
    meta = [
        ["City", location.display_name],
        ["Coordinates", f"{abs(location.latitude):.4f}° {'N' if location.latitude >= 0 else 'S'}, "
                        f"{abs(location.longitude):.4f}° {'E' if location.longitude >= 0 else 'W'}"],
        ["Date range", f"{stats['start']:%d %b %Y} – {stats['end']:%d %b %Y} ({stats['days']} day{'s' if stats['days'] != 1 else ''})"],
        ["Report generated", generated.strftime("%d %b %Y, %H:%M")],
    ]
    story.append(_table(meta, [35 * mm, width - 35 * mm], header=False))

    # ---- KPI tiles
    story.append(Paragraph("Weather summary", s["h2"]))
    tiles = [
        ("Average temperature", _fmt(stats["avg_temp_c"], " °C")),
        ("Highest temperature", _fmt(stats["max_temp_c"], " °C")),
        ("Lowest temperature", _fmt(stats["min_temp_c"], " °C")),
        ("Average humidity", _fmt(stats["avg_humidity_pct"], " %", 0)),
        ("Total rainfall", _fmt(stats["total_rain_mm"], " mm")),
        ("Max daily rainfall", _fmt(stats["max_daily_rain_mm"], " mm")),
    ]
    tile_style = ParagraphStyle("tv", fontName=FONT_BOLD, fontSize=15, leading=18, textColor=INK)
    cells = [[Paragraph(label, s["small"]), Paragraph(value, tile_style)] for label, value in tiles]
    grid = [[cells[i], cells[i + 1], cells[i + 2]] for i in (0, 3)]
    grid = [[Table([[c[0]], [c[1]]], colWidths=[width / 3 - 6]) for c in row] for row in grid]
    kpi = Table(grid, colWidths=[width / 3] * 3, hAlign="LEFT")
    kpi.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, RULE),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(kpi)

    # ---- detailed statistics
    story.append(Paragraph("Statistical analysis", s["h2"]))
    rows = [
        ["Metric", "Value", "Date / note"],
        ["Average temperature (daily mean)", _fmt(stats["avg_temp_c"], " °C"), ""],
        ["Average daily maximum", _fmt(stats["avg_max_temp_c"], " °C"), ""],
        ["Average daily minimum", _fmt(stats["avg_min_temp_c"], " °C"), ""],
        ["Maximum temperature", _fmt(stats["max_temp_c"], " °C"), f"{stats['max_temp_date']:%d %b %Y}" if stats["max_temp_date"] else ""],
        ["Minimum temperature", _fmt(stats["min_temp_c"], " °C"), f"{stats['min_temp_date']:%d %b %Y}" if stats["min_temp_date"] else ""],
        ["Average diurnal range", _fmt(stats["avg_temp_range_c"], " °C"), "max − min"],
        ["Average relative humidity", _fmt(stats["avg_humidity_pct"], " %"), ""],
        ["Total rainfall", _fmt(stats["total_rain_mm"], " mm"), f"{stats['rain_days_reported']} day{'s' if stats['rain_days_reported'] != 1 else ''} reported"],
        ["Maximum daily rainfall", _fmt(stats["max_daily_rain_mm"], " mm"), f"{stats['max_daily_rain_date']:%d %b %Y}" if stats["max_daily_rain_date"] else ""],
        ["Rainy days (≥ 1 mm)", str(stats["rainy_days"]), ""],
    ]
    story.append(_table(rows, [70 * mm, 40 * mm, width - 110 * mm]))

    q = (f"Data quality: {plural(cleaning.raw_rows, 'raw record')}; "
         f"{plural(cleaning.duplicates_removed, 'duplicate')} removed; "
         f"{plural(cleaning.invalid_values, 'invalid value')} discarded; "
         f"{plural(cleaning.total_missing, 'missing value')} found, "
         f"{cleaning.values_interpolated} filled by interpolation; "
         f"{plural(cleaning.empty_rows_dropped, 'empty day')} dropped. "
         f"Missing rainfall is excluded from totals rather than estimated.")
    story += [Spacer(1, 4), Paragraph(q, s["small"])]

    # ---- monthly table
    if monthly is not None and len(monthly) > 1:
        story.append(Paragraph("Monthly breakdown", s["h2"]))
        mrows = [["Month", "Avg °C", "Max °C", "Min °C", "Avg RH %", "Rain mm", "Rainy days"]]
        for month, r in monthly.iterrows():
            mrows.append([month, _fmt(r.avg_temp_c), _fmt(r.max_temp_c), _fmt(r.min_temp_c),
                          _fmt(r.avg_humidity_pct, digits=0), _fmt(r.total_rain_mm), str(int(r.rainy_days))])
        story.append(_table(mrows, [30 * mm] + [(width - 30 * mm) / 6] * 6))

    # ---- charts
    captions = {
        "temperature": "Figure 1. Daily maximum and minimum temperature; shaded band shows the diurnal range.",
        "rainfall": "Figure 2. Daily precipitation; dashed line marks the 1 mm rainy-day threshold.",
        "humidity": "Figure 3. Daily mean relative humidity with the daily min–max band.",
    }
    first = True
    for key in ("temperature", "rainfall", "humidity"):
        path = charts.get(key)
        if not path:
            continue
        img = Image(str(path))
        ratio = img.imageHeight / img.imageWidth
        img.drawWidth, img.drawHeight = width, width * ratio
        block = [img, Paragraph(captions[key], s["small"]), Spacer(1, 10)]
        if first:  # keep the section heading with the first chart
            block.insert(0, Paragraph("Visualizations", s["h2"]))
            first = False
        story.append(KeepTogether(block))

    # ---- observations & conclusion
    story.append(KeepTogether([
        Paragraph("Observations", s["h2"]),
        *[Paragraph(escape(o), s["bullet"], bulletText="•") for o in observations],
    ]))
    story.append(KeepTogether([Paragraph("Conclusion", s["h2"]), Paragraph(escape(conclusion), s["body"])]))

    doc.build(story,
              onFirstPage=lambda c, d: _on_page(c, d, location, generated),
              onLaterPages=lambda c, d: _on_page(c, d, location, generated))
    return out_path
