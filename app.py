"""Flask web interface for the historical weather report generator."""
from __future__ import annotations

import logging
import os
import re
from datetime import date, timedelta

from flask import Flask, abort, redirect, render_template, request, send_from_directory, url_for

from weather_report import config
from weather_report.api import CityNotFoundError, WeatherAPIError
from weather_report.pipeline import cleanup_old_reports, generate_report
from weather_report.processing import parse_date, plural

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("weather_app")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

EXAMPLE_CITIES = [
    "Kharagpur, West Bengal, India",
    "Kolkata, West Bengal, India",
    "Mumbai, Maharashtra, India",
    "Delhi, India",
    "Bengaluru, Karnataka, India",
    "London, United Kingdom",
]
REPORT_ID_RE = re.compile(r"^[a-z0-9-]+_\d{8}_\d{8}_[0-9a-f]{8}$")
ALLOWED_FILES = re.compile(r"^(temperature|rainfall|humidity)\.png$|^weather(_report)?_[a-z0-9_-]+\.(pdf|csv)$")


@app.template_filter("num")
def num_filter(value, digits: int = 1, unit: str = "") -> str:
    """Format a number for display; missing values render as 'n/a' instead of crashing."""
    if value is None or value != value:  # None or NaN
        return "n/a"
    return f"{value:.{digits}f}{unit}"


app.add_template_filter(plural, "plural")


@app.template_filter("day")
def day_filter(value) -> str:
    return value.strftime("%d %b %Y") if value else ""


def _form_defaults() -> dict:
    yesterday = date.today() - timedelta(days=1)
    return {
        "city": EXAMPLE_CITIES[0],
        "start": (yesterday - timedelta(days=29)).isoformat(),
        "end": yesterday.isoformat(),
        "max_date": yesterday.isoformat(),
        "min_date": config.EARLIEST_DATE,
    }


@app.get("/")
def index():
    return render_template("index.html", form=_form_defaults(), cities=EXAMPLE_CITIES)


@app.get("/report")
def report_get():
    """Refreshing / bookmarking the results URL just returns to the form."""
    return redirect(url_for("index"))


@app.post("/report")
def create_report():
    form = _form_defaults()
    form.update({k: (request.form.get(k) or "").strip() for k in ("city", "start", "end")})
    try:
        if not form["city"]:
            raise ValueError("Please enter a city.")
        if len(form["city"]) > 120:
            raise ValueError("City name is too long.")
        start = parse_date(form["start"], "Start date")
        end = parse_date(form["end"], "End date")
        cleanup_old_reports()
        result = generate_report(form["city"], start, end)
    except (ValueError, CityNotFoundError) as exc:
        return render_template("index.html", form=form, cities=EXAMPLE_CITIES, error=str(exc)), 400
    except WeatherAPIError as exc:
        log.warning("API error: %s", exc)
        return render_template("index.html", form=form, cities=EXAMPLE_CITIES, error=str(exc)), 502
    except Exception:  # noqa: BLE001 - last-resort guard so users never see a traceback
        log.exception("Unexpected error generating report")
        return render_template("index.html", form=form, cities=EXAMPLE_CITIES,
                               error="An unexpected error occurred while generating the report."), 500

    return render_template(
        "report.html",
        r=result,
        pdf_name=result.pdf_path.name,
        csv_name=result.csv_path.name,
        preview=result.data.head(10).to_dict("records"),
    )


@app.get("/files/<report_id>/<filename>")
def report_file(report_id: str, filename: str):
    if not REPORT_ID_RE.match(report_id) or not ALLOWED_FILES.match(filename):
        abort(404)
    directory = config.OUTPUT_DIR / report_id
    if not (directory / filename).is_file():
        abort(404)
    as_attachment = request.args.get("download") == "1"
    return send_from_directory(directory, filename, as_attachment=as_attachment)


@app.errorhandler(404)
def not_found(_):
    return render_template("index.html", form=_form_defaults(), cities=EXAMPLE_CITIES,
                           error="The requested page or file was not found (reports are kept for "
                                 f"{config.REPORT_RETENTION_HOURS} hours)."), 404


@app.errorhandler(405)
def method_not_allowed(_):
    return redirect(url_for("index"))


@app.errorhandler(413)
def too_large(_):
    return render_template("index.html", form=_form_defaults(), cities=EXAMPLE_CITIES,
                           error="The submitted form was too large."), 413


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("FLASK_DEBUG") == "1")
