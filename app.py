import logging
import os
import threading
from datetime import date
from functools import wraps

from flask import Flask, jsonify, redirect, render_template, request, session, url_for

from agent_performance import (
    analyze_file,
    get_result as get_agent_performance_result,
    inspect_file,
    list_processes as list_agent_performance_processes,
    list_sheets,
    save_result as save_agent_performance_result,
)
from reports import (
    FIXED_REPORTS,
    REPORT_META,
    get_calling_report,
    get_dispositions,
    get_report,
    refresh_calling_report,
    refresh_dispositions,
    refresh_fixed_report,
)
from scheduler import refresh_all_reports, start_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("app")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # 20MB upload cap

DEBUG = os.environ.get("FLASK_DEBUG", "false").lower() == "true"

# ---------------------------------------------------------------------------
# LOGIN CONFIG - set these as environment variables, e.g.:
#   set ADMIN_USERNAME=admin
#   set ADMIN_PASSWORD=your_password
#   set VISITOR_USERNAME=visitor
#   set VISITOR_PASSWORD=your_visitor_password
#   set SECRET_KEY=some_random_long_string
#
# Two shared logins, not per-user accounts. Admin gets every page; visitor
# gets Agent Performance only (see admin_required below). Good enough for
# an internal tool on your own network - if this ever goes on the public
# internet, put it behind HTTPS and consider real per-user auth.
# ---------------------------------------------------------------------------
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin")
VISITOR_USERNAME = os.environ.get("VISITOR_USERNAME", "visitor")
VISITOR_PASSWORD = os.environ.get("VISITOR_PASSWORD", "visitor")


def login_required(view_func):
    """Any signed-in user - admin or visitor."""
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("logged_in"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "Not logged in"}), 401
            return redirect(url_for("login", next=request.path))
        return view_func(*args, **kwargs)
    return wrapped


def admin_required(view_func):
    """Admin only. Visitors get bounced to Agent Performance instead of 404."""
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("logged_in"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "Not logged in"}), 401
            return redirect(url_for("login", next=request.path))
        if session.get("role") != "admin":
            if request.path.startswith("/api/"):
                return jsonify({"error": "Forbidden"}), 403
            return redirect(url_for("agent_performance_page"))
        return view_func(*args, **kwargs)
    return wrapped


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session["logged_in"] = True
            session["username"] = username
            session["role"] = "admin"
            next_url = request.args.get("next") or url_for("home")
            return redirect(next_url)
        if username == VISITOR_USERNAME and password == VISITOR_PASSWORD:
            session["logged_in"] = True
            session["username"] = username
            session["role"] = "visitor"
            next_url = request.args.get("next") or url_for("agent_performance_page")
            return redirect(next_url)
        error = "Invalid username or password."
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# PAGES
# ---------------------------------------------------------------------------
@app.route("/")
@admin_required
def home():
    return render_template("home.html", username=session.get("username"))


@app.route("/dispositions")
@admin_required
def dispositions_page():
    return render_template("dispositions.html")


@app.route("/calling-report")
@admin_required
def calling_report_page():
    return render_template("calling_report.html")


@app.route("/agent-performance")
@login_required
def agent_performance_page():
    return render_template(
        "agent_performance.html",
        role=session.get("role"),
        username=session.get("username"),
    )


@app.route("/waterfall/<kind>")
@admin_required
def waterfall_page(kind):
    key = f"waterfall_{kind}"
    if key not in REPORT_META:
        return "Unknown report", 404
    info = REPORT_META[key]
    return render_template(
        "waterfall.html",
        title=info["title"],
        subtitle=info["subtitle"],
        api_endpoint=f"/api/report/{key}",
        refresh_endpoint=f"/api/report/{key}/refresh",
        report_key=key,
    )


@app.route("/unlock/<kind>")
@admin_required
def unlock_page(kind):
    key = f"unlock_{kind}"
    if key not in REPORT_META:
        return "Unknown report", 404
    info = REPORT_META[key]
    return render_template(
        "waterfall.html",
        title=info["title"],
        subtitle=info["subtitle"],
        api_endpoint=f"/api/report/{key}",
        refresh_endpoint=f"/api/report/{key}/refresh",
        report_key=key,
    )


# URL-friendly slug -> cache key, for the two calling reports.
CALLING_REPORT_SLUGS = {
    "existing-null": "calling_existing_null",
    "unlocked-movement": "calling_unlocked_movement",
}


@app.route("/calling/<slug>")
@admin_required
def calling_page(slug):
    key = CALLING_REPORT_SLUGS.get(slug)
    if key is None or key not in REPORT_META:
        return "Unknown report", 404
    info = REPORT_META[key]
    return render_template(
        "waterfall.html",
        title=info["title"],
        subtitle=info["subtitle"],
        api_endpoint=f"/api/report/{key}",
        refresh_endpoint=f"/api/report/{key}/refresh",
        report_key=key,
    )


# ---------------------------------------------------------------------------
# GENERIC APIs for every fixed (non-parameterized) cached report.
# These NEVER touch SQL Server - they only read whatever is currently cached.
# ---------------------------------------------------------------------------
@app.route("/api/report/<key>")
@admin_required
def api_report(key):
    if key not in FIXED_REPORTS:
        return jsonify({"error": "unknown report"}), 404
    return jsonify(get_report(key))


@app.route("/api/report/<key>/refresh", methods=["POST"])
@admin_required
def api_report_refresh(key):
    if key not in FIXED_REPORTS:
        return jsonify({"error": "unknown report"}), 404
    started = refresh_fixed_report(key, block=False)
    return jsonify({"started": started, **get_report(key)})


# ---------------------------------------------------------------------------
# Dispositions - parameterized by campaign + date. Same "cache only" rule:
# GET never runs SQL, only /refresh does (either via this button or the
# daily scheduled job).
# ---------------------------------------------------------------------------
@app.route("/api/campaigns")
@admin_required
def api_campaigns():
    entry = get_report("campaigns")
    campaigns = [row["Campaign_Name"] for row in entry.get("data") or []]
    return jsonify({
        "campaigns": campaigns,
        "status": entry["status"],
        "last_refreshed": entry["last_refreshed"],
        "error": entry["error"],
    })


@app.route("/api/dispositions")
@admin_required
def api_dispositions():
    campaign = request.args.get("campaign")
    call_date = request.args.get("date", date.today().isoformat())
    if not campaign:
        return jsonify({"error": "campaign is required"}), 400

    entry = get_dispositions(campaign, call_date)
    entry["campaign"] = campaign
    entry["date"] = call_date
    return jsonify(entry)


@app.route("/api/dispositions/refresh", methods=["POST"])
@admin_required
def api_dispositions_refresh():
    campaign = request.args.get("campaign")
    call_date = request.args.get("date", date.today().isoformat())
    if not campaign:
        return jsonify({"error": "campaign is required"}), 400

    started = refresh_dispositions(campaign, call_date, block=False)
    entry = get_dispositions(campaign, call_date)
    entry["campaign"] = campaign
    entry["date"] = call_date
    return jsonify({"started": started, **entry})


# ---------------------------------------------------------------------------
# Calling Report - parameterized by campaign only. Same "cache only" rule.
# ---------------------------------------------------------------------------
@app.route("/api/calling-report")
@admin_required
def api_calling_report():
    campaign = request.args.get("campaign")
    if not campaign:
        return jsonify({"error": "campaign is required"}), 400

    entry = get_calling_report(campaign)
    entry["campaign"] = campaign
    return jsonify(entry)


@app.route("/api/calling-report/refresh", methods=["POST"])
@admin_required
def api_calling_report_refresh():
    campaign = request.args.get("campaign")
    if not campaign:
        return jsonify({"error": "campaign is required"}), 400

    started = refresh_calling_report(campaign, block=False)
    entry = get_calling_report(campaign)
    entry["campaign"] = campaign
    return jsonify({"started": started, **entry})


# ---------------------------------------------------------------------------
# Agent Performance
#
# Viewing (any logged-in user, admin or visitor):
#   GET /api/agent-performance/processes - which processes have a result
#   GET /api/agent-performance/result    - the stored result for one process
#
# Uploading (admin only - visitors never see this UI, and these 403 for them
# even if called directly):
#   POST /api/agent-performance/sheets   - list Excel sheet names, if any
#   POST /api/agent-performance/inspect  - suggest agent/date columns
#   POST /api/agent-performance/analyze  - compute AND SAVE the result for
#                                           a process, replacing any prior
#                                           upload for that same process
#
# Nothing about the uploaded file itself is kept after analyze() runs -
# only the computed per-agent-per-period breakdown is stored, in memory,
# shared across every logged-in user until the next upload for that process.
# ---------------------------------------------------------------------------
@app.route("/api/agent-performance/processes")
@login_required
def api_agent_performance_processes():
    return jsonify({"processes": list_agent_performance_processes()})


@app.route("/api/agent-performance/result")
@login_required
def api_agent_performance_result():
    process = request.args.get("process")
    if not process:
        return jsonify({"error": "process is required"}), 400
    result = get_agent_performance_result(process)
    if result is None:
        return jsonify({"exists": False})
    return jsonify({"exists": True, **result})


@app.route("/api/agent-performance/sheets", methods=["POST"])
@admin_required
def api_agent_performance_sheets():
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
    uploaded = request.files["file"]
    if not uploaded.filename:
        return jsonify({"error": "No file selected"}), 400

    try:
        sheets = list_sheets(uploaded.read(), uploaded.filename)
        return jsonify({"sheets": sheets})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        logger.exception("Agent performance sheet listing failed: %s", e)
        return jsonify({"error": "Could not read that file."}), 500


@app.route("/api/agent-performance/inspect", methods=["POST"])
@admin_required
def api_agent_performance_inspect():
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
    uploaded = request.files["file"]
    if not uploaded.filename:
        return jsonify({"error": "No file selected"}), 400
    sheet_name = request.form.get("sheet") or None

    try:
        result = inspect_file(uploaded.read(), uploaded.filename, sheet_name)
        return jsonify(result)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        logger.exception("Agent performance inspect failed: %s", e)
        return jsonify({"error": "Could not read that file."}), 500


@app.route("/api/agent-performance/analyze", methods=["POST"])
@admin_required
def api_agent_performance_analyze():
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
    uploaded = request.files["file"]
    if not uploaded.filename:
        return jsonify({"error": "No file selected"}), 400

    process = (request.form.get("process") or "").strip()
    agent_column = request.form.get("agent_column")
    date_column = request.form.get("date_column")
    sheet_name = request.form.get("sheet") or None

    if not process:
        return jsonify({"error": "process is required"}), 400
    if not agent_column or not date_column:
        return jsonify({"error": "agent_column and date_column are required"}), 400

    try:
        file_bytes = uploaded.read()
        # Compute BOTH groupings up front so switching Daily <-> Weekly on
        # the results page is instant - no need to re-upload the file just
        # to see it bucketed differently.
        daily = analyze_file(file_bytes, uploaded.filename, agent_column, date_column, "daily", sheet_name)
        weekly = analyze_file(file_bytes, uploaded.filename, agent_column, date_column, "weekly", sheet_name)

        combined = {
            "agent_column": daily["agent_column"],
            "date_column": daily["date_column"],
            "id_column": daily["id_column"],
            "total_rows": daily["total_rows"],
            "daily": {"periods": daily["periods"], "data": daily["data"]},
            "weekly": {"periods": weekly["periods"], "data": weekly["data"]},
        }
        save_agent_performance_result(process, combined, uploaded_by=session.get("username", "unknown"))
        stored = get_agent_performance_result(process)
        return jsonify({"exists": True, **stored})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        logger.exception("Agent performance analyze failed: %s", e)
        return jsonify({"error": "Could not process that file."}), 500


# ---------------------------------------------------------------------------
# STARTUP
#   1. Warm every cache once in the background (so the first users of the
#      day aren't staring at empty tables while waiting for 7am).
#   2. Start the daily scheduler.
#
# Guarded against Werkzeug's debug reloader, which otherwise imports (and
# therefore runs this block in) two processes.
# ---------------------------------------------------------------------------
def _bootstrap():
    logger.info("Warming report cache on startup...")
    threading.Thread(target=refresh_all_reports, daemon=True).start()
    start_scheduler()


if __name__ == "__main__":
    if not DEBUG or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        _bootstrap()
    app.run(debug=DEBUG, host="0.0.0.0", port=5000)
