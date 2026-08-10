"""
export_static_site.py

Generates a public, read-only, static snapshot of the dashboard into
docs/, ready to publish on GitHub Pages.

Run this ON THE SAME MACHINE / with the SAME .env you already use to run
the live app - it reuses db.py, reports.py, and queries.py UNCHANGED, so
the numbers you get are identical to the live dashboard's data. It does
NOT modify app.py, launcher.py, or anything the live app uses - this is a
separate, additive script.

Usage:
    python export_static_site.py

Then commit and push the docs/ folder to GitHub, and turn on
GitHub Pages (Settings -> Pages -> Source: main branch, /docs folder).

To refresh the public site later: just re-run this script and
`git add docs && git commit -m "Refresh dashboard snapshot" && git push`.
There is no "refresh" button on the published site itself - the data
there is only as fresh as your last export + push. This is intentional:
a live per-click refresh would mean the public site could query your
database directly, which is not something we want reachable from the
public internet.
"""

import json
import os
import shutil
import sys
from datetime import date, datetime
from decimal import Decimal
from html import escape

from agent_performance import get_result as get_agent_performance_result
from agent_performance import list_processes as list_agent_performance_processes
from cache_manager import cache_manager
from reports import (
    FIXED_REPORTS,
    REPORT_META,
    get_calling_report,
    get_dispositions,
    get_report,
    refresh_calling_report,
    refresh_dispositions,
)


class SqlSafeJSONEncoder(json.JSONEncoder):
    """Handles types that come back from pyodbc/SQL Server but aren't
    JSON-serializable by default: Decimal (numeric/money columns) and
    date/datetime (in case any report includes raw date columns)."""

    def default(self, obj):
        if isinstance(obj, Decimal):
            # int if it's a whole number, float otherwise - keeps
            # "12" looking like 12 rather than 12.0 in the table.
            return int(obj) if obj == obj.to_integral_value() else float(obj)
        if isinstance(obj, (date, datetime)):
            return obj.isoformat()
        return super().default(obj)


def json_dumps(payload):
    return json.dumps(payload, cls=SqlSafeJSONEncoder)


def safe_filename_part(s):
    import re
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", str(s)).strip("_")
    return cleaned or "report"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE_DIR, "docs")
ASSETS_DIR = os.path.join(BASE_DIR, "static-site-assets")

sys.path.insert(0, ASSETS_DIR)
from agent_performance_page import AGENT_PERFORMANCE_BODY, AGENT_PERFORMANCE_STYLE  # noqa: E402

GENERATED_AT = datetime.now()

# ---------------------------------------------------------------------------
# Which pages exist, and how to ask the user which ones to refresh.
# Each entry: key -> (menu label, output filename(s))
# ---------------------------------------------------------------------------
PAGE_CHOICES = {
    "waterfall_new": "New Leads Waterfall (waterfall_new.html)",
    "waterfall_existing": "Existing Leads Waterfall (waterfall_existing.html)",
    "unlock_nonexisting": "Unlock Delay - New Leads (unlock_nonexisting.html)",
    "unlock_existing": "Unlock Delay - Existing Leads (unlock_existing.html)",
    "calling_existing_null": "Calling Existing Null (calling_existing_null.html)",
    "calling_unlocked_movement": "Calling Unlocked Movement (calling_unlocked_movement.html)",
    "calling_report": "Calling Report - per campaign (calling-report.html)",
    "dispositions": "Call Disposition Dashboard - per campaign (dispositions.html)",
    "agent_performance": "Agent Performance (agent-performance.html)",
}
PAGE_ORDER = list(PAGE_CHOICES.keys())


def choose_pages():
    """Returns a set of PAGE_CHOICES keys to refresh this run.

    Supports two ways to choose, so this also works unattended
    (e.g. from Task Scheduler):
      python export_static_site.py --all
      python export_static_site.py --pages waterfall_new,dispositions
    With no arguments, it prompts interactively.
    """
    args = sys.argv[1:]
    if "--all" in args:
        return set(PAGE_ORDER)
    for arg in args:
        if arg.startswith("--pages="):
            keys = [k.strip() for k in arg.split("=", 1)[1].split(",") if k.strip()]
            invalid = [k for k in keys if k not in PAGE_CHOICES]
            if invalid:
                print(f"Unknown page key(s): {', '.join(invalid)}")
                print(f"Valid keys: {', '.join(PAGE_ORDER)}")
                sys.exit(1)
            return set(keys)

    print("Which pages do you want to refresh?")
    for i, key in enumerate(PAGE_ORDER, start=1):
        print(f"  {i}. {PAGE_CHOICES[key]}")
    print("  0. All of the above (default)")
    raw = input("Enter numbers separated by commas (e.g. 1,3,7), or press Enter for all: ").strip()

    if not raw or raw == "0":
        return set(PAGE_ORDER)

    selected = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit() or not (1 <= int(part) <= len(PAGE_ORDER)):
            print(f"Ignoring invalid choice: '{part}'")
            continue
        selected.add(PAGE_ORDER[int(part) - 1])

    if not selected:
        print("Nothing valid selected - refreshing all pages instead.")
        return set(PAGE_ORDER)
    return selected


# ---------------------------------------------------------------------------
# STEP 1 - refresh every report's cache, synchronously, right now.
# (Same underlying queries as the live app - nothing rewritten.)
# ---------------------------------------------------------------------------
def refresh_everything(selected):
    fixed_keys_selected = {k for k in selected if k in FIXED_REPORTS}
    if fixed_keys_selected:
        print("Refreshing fixed reports...")
        for key in fixed_keys_selected:
            print(f"  - {key}")
            cache_manager.refresh(key, FIXED_REPORTS[key], block=True)

    today = date.today().isoformat()
    need_dispositions = "dispositions" in selected
    need_calling_report = "calling_report" in selected

    campaigns = []
    if need_dispositions or need_calling_report:
        print("Refreshing campaign list...")
        cache_manager.refresh("campaigns", FIXED_REPORTS["campaigns"], block=True)
        campaigns_entry = get_report("campaigns")
        campaigns = [row["Campaign_Name"] for row in campaigns_entry.get("data") or []]
        if not campaigns:
            print("  WARNING: no campaigns found - dispositions/calling report pages will be empty.")

        for campaign in campaigns:
            is_olyv = str(campaign).strip().lower().startswith("olyv")
            if not is_olyv:
                continue
            if need_dispositions:
                print(f"Refreshing dispositions for '{campaign}' ({today})...")
                refresh_dispositions(campaign, today, block=True)
            if need_calling_report:
                print(f"Refreshing calling report for '{campaign}'...")
                refresh_calling_report(campaign, block=True)

    return campaigns, today


# ---------------------------------------------------------------------------
# STEP 2 - HTML generation. Plain string templates - no Flask/Jinja needed,
# so this script has no dependency on the app being able to run as a
# server (only on reports.py/db.py being importable, same as always).
# ---------------------------------------------------------------------------
PAGE_HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>{title}</title>
<link rel="stylesheet" href="static/style.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/xlsx/0.18.5/xlsx.full.min.js"></script>
<script src="static/report-utils.js"></script>
<style>
  .download-btn {{ display:inline-flex; align-items:center; gap:6px; font-size:13px; font-weight:600; color:#fff; background:var(--accent); border:none; border-radius:8px; padding:8px 14px; cursor:pointer; }}
  .download-btn:hover {{ background:var(--accent-dark); }}
  .download-btn:disabled {{ opacity:0.5; cursor:not-allowed; }}
  .toolbar {{ display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px; }}
</style>
</head>
<body>
<div class="topbar">
  <a class="brand" href="index.html"><span class="dot"></span>Reports Portal</a>
  <div class="session" style="color:#94a3b8;font-size:12px;">Static snapshot &middot; generated {generated}</div>
</div>
"""

PAGE_TAIL = """
</body>
</html>
"""


def report_page_html(page_title, subtitle, report_key, payload, format_key=None):
    format_key = format_key or report_key
    safe_key = safe_filename_part(report_key)
    generated_stamp = GENERATED_AT.strftime("%Y-%m-%d")
    return PAGE_HEAD.format(title=escape(page_title), generated=GENERATED_AT.strftime("%Y-%m-%d %H:%M")) + f"""
<div class="page">
  <a class="back-link" href="index.html">&larr; All reports</a>
  <h1 class="page-title">{escape(page_title)}</h1>
  <p class="page-subtitle">{escape(subtitle)}</p>

  <div class="toolbar">
    <div class="meta">
      <span id="timestamp">Data as of: {escape(GENERATED_AT.strftime("%Y-%m-%d %H:%M"))}</span>
    </div>
    <button class="download-btn" id="downloadBtn">&#8681; Download Excel</button>
  </div>

  <div id="legend" class="legend" style="display:none;">
    <span><i style="background:#c6f6d5;"></i> High (top third)</span>
    <span><i style="background:#fef9c3;"></i> Mid</span>
    <span><i style="background:#fecaca;"></i> Low (bottom third)</span>
  </div>

  <div id="emptyMsg" class="empty-msg" style="display:none;">
    <div>No data was cached for this report at export time.</div>
  </div>
  <div class="table-wrap">
    <table id="resultTable" style="display:none;">
      <thead><tr id="headRow"></tr></thead>
      <tbody id="resultBody"></tbody>
    </table>
  </div>
</div>

<script>
const PAYLOAD = {json_dumps(payload)};
renderStaticTable(
  PAYLOAD, "{format_key}",
  document.getElementById('resultTable'),
  document.getElementById('headRow'),
  document.getElementById('resultBody'),
  document.getElementById('emptyMsg'),
  document.getElementById('legend')
);
document.getElementById('downloadBtn').addEventListener('click', () => {{
  if (!PAYLOAD.data || !PAYLOAD.data.length) {{ alert('No data to download.'); return; }}
  downloadAsExcel(PAYLOAD.columns, PAYLOAD.data, '{safe_key}_' + '{generated_stamp}' + '.xlsx');
}});
</script>
""" + PAGE_TAIL


def campaign_picker_page_html(page_title, subtitle, format_key, campaign_payloads, extra_note=""):
    """For calling-report / dispositions: one HTML file, all campaigns'
    data embedded, a <select> switches which one is shown - all client
    side, no fetch calls at all."""
    options = "".join(
        f'<option value="{escape(c)}">{escape(c)}</option>' for c in campaign_payloads.keys()
    )
    safe_key = safe_filename_part(format_key)
    generated_stamp = GENERATED_AT.strftime("%Y-%m-%d")
    return PAGE_HEAD.format(title=escape(page_title), generated=GENERATED_AT.strftime("%Y-%m-%d %H:%M")) + f"""
<div class="page">
  <a class="back-link" href="index.html">&larr; All reports</a>
  <h1 class="page-title">{escape(page_title)}</h1>
  <p class="page-subtitle">{escape(subtitle)}</p>
  {extra_note}

  <div class="card filters">
    <div class="field">
      <label for="campaign">Campaign / Process</label>
      <select id="campaign">{options}</select>
    </div>
  </div>

  <div class="toolbar">
    <div class="meta">
      <span id="timestamp">Data as of: {escape(GENERATED_AT.strftime("%Y-%m-%d %H:%M"))}</span>
    </div>
    <button class="download-btn" id="downloadBtn">&#8681; Download Excel</button>
  </div>

  <div id="legend" class="legend" style="display:none;">
    <span><i style="background:#c6f6d5;"></i> High (top third)</span>
    <span><i style="background:#fef9c3;"></i> Mid</span>
    <span><i style="background:#fecaca;"></i> Low (bottom third)</span>
  </div>

  <div id="emptyMsg" class="empty-msg" style="display:none;">
    <div>No data was cached for this campaign at export time.</div>
  </div>
  <div class="table-wrap">
    <table id="resultTable" style="display:none;">
      <thead><tr id="headRow"></tr></thead>
      <tbody id="resultBody"></tbody>
    </table>
  </div>
</div>

<script>
const ALL_DATA = {json_dumps(campaign_payloads)};
const select = document.getElementById('campaign');
function renderCurrent() {{
  const payload = ALL_DATA[select.value];
  renderStaticTable(
    payload, "{format_key}",
    document.getElementById('resultTable'),
    document.getElementById('headRow'),
    document.getElementById('resultBody'),
    document.getElementById('emptyMsg'),
    document.getElementById('legend')
  );
}}
select.addEventListener('change', renderCurrent);
if (select.value) renderCurrent();
document.getElementById('downloadBtn').addEventListener('click', () => {{
  const payload = ALL_DATA[select.value];
  if (!payload || !payload.data || !payload.data.length) {{ alert('No data to download.'); return; }}
  downloadAsExcel(payload.columns, payload.data, '{safe_key}_' + safeFilenamePart(select.value) + '_{generated_stamp}.xlsx');
}});
</script>
""" + PAGE_TAIL


def agent_performance_page_html(saved_results):
    body = AGENT_PERFORMANCE_BODY.replace("__SAVED_JSON__", json_dumps(saved_results))
    return (
        PAGE_HEAD.format(title="Agent Performance", generated=GENERATED_AT.strftime("%Y-%m-%d %H:%M"))
        + AGENT_PERFORMANCE_STYLE
        + body
        + PAGE_TAIL
    )


INDEX_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Reports Portal</title>
<link rel="stylesheet" href="static/style.css">
<style>
  .hero {{ background: linear-gradient(135deg, #1e1b4b 0%, #312e81 45%, #4c1d95 100%); padding: 48px 32px 84px; }}
  .hero-inner {{ max-width: 1200px; margin: 0 auto; }}
  .hero .topbar-row {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:32px; font-size:13px; }}
  .hero .brand {{ display:flex; align-items:center; gap:8px; color:#fff; font-weight:700; }}
  .hero .brand .dot {{ width:8px; height:8px; border-radius:50%; background: linear-gradient(135deg, #818cf8, #06b6d4); }}
  .hero .session {{ color: rgba(255,255,255,0.6); font-size:12px; }}
  .hero h1 {{ color:#fff; font-size:34px; font-weight:800; letter-spacing:-0.02em; margin:0 0 8px; }}
  .hero p.tagline {{ color: rgba(255,255,255,0.65); font-size:15px; margin:0; max-width:560px; }}
  .content {{ max-width:1200px; margin:-46px auto 60px; padding:0 32px; position:relative; z-index:2; }}
  .section-label {{ font-size:12px; font-weight:700; text-transform:uppercase; letter-spacing:0.04em; color:#94a3b8; margin:26px 0 12px; }}
  .section-label:first-of-type {{ margin-top:0; }}
  .cards {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap:18px; }}
  a.report-card {{ display:block; background:#fff; border-radius:14px; padding:22px; text-decoration:none; color:inherit; box-shadow:0 4px 16px rgba(15,23,42,0.08); border:1px solid transparent; }}
  a.report-card:hover {{ border-color:#c7d2fe; }}
  .report-card .icon {{ width:38px; height:38px; border-radius:10px; display:flex; align-items:center; justify-content:center; margin-bottom:14px; }}
  .report-card .icon svg {{ width:18px; height:18px; }}
  .icon.purple {{ background: linear-gradient(135deg, #6366f1, #4f46e5); }}
  .icon.cyan   {{ background: linear-gradient(135deg, #06b6d4, #0891b2); }}
  .icon.pink   {{ background: linear-gradient(135deg, #ec4899, #db2777); }}
  .icon.amber  {{ background: linear-gradient(135deg, #f59e0b, #d97706); }}
  .badge {{ display:inline-block; font-size:10px; font-weight:700; letter-spacing:0.03em; color:#4f46e5; background:#eef2ff; padding:3px 8px; border-radius:999px; margin-bottom:10px; }}
  .report-card h2 {{ font-size:16px; margin:0 0 6px 0; }}
  .report-card p {{ font-size:13px; color:#64748b; margin:0; line-height:1.45; }}
</style>
</head>
<body>
  <div class="hero">
    <div class="hero-inner">
      <div class="topbar-row">
        <div class="brand"><span class="dot"></span>Reports Portal</div>
        <div class="session">Static snapshot &middot; generated {generated}</div>
      </div>
      <h1>Analytics &amp; Reports</h1>
      <p class="tagline">Read-only snapshot published from the live dashboard. Data does not auto-refresh here - it reflects whenever this was last published.</p>
    </div>
  </div>

  <div class="content">
    <div class="section-label">Call Center</div>
    <div class="cards">
      <a class="report-card" href="dispositions.html">
        <div class="icon purple"><svg viewBox="0 0 24 24" fill="none"><path d="M4 19V10M10 19V5M16 19V13M4 19H20" stroke="white" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></div>
        <div class="badge">RUNO</div>
        <h2>Call Disposition Dashboard</h2>
        <p>Per-process disposition summary, as of export time.</p>
      </a>
      <a class="report-card" href="calling-report.html">
        <div class="icon pink"><svg viewBox="0 0 24 24" fill="none"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.127.96.361 1.903.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.907.339 1.85.573 2.81.7A2 2 0 0 1 22 16.92z" stroke="white" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></div>
        <div class="badge">RUNO</div>
        <h2>Calling Report</h2>
        <p>Daily call activity by campaign, as of export time.</p>
      </a>
      <a class="report-card" href="calling_existing_null.html">
        <div class="icon pink"><svg viewBox="0 0 24 24" fill="none"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.127.96.361 1.903.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.907.339 1.85.573 2.81.7A2 2 0 0 1 22 16.92z" stroke="white" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></div>
        <div class="badge">MIS + RUNO</div>
        <h2>Calling Existing Null</h2>
        <p>Call connect/interest funnel, existing leads.</p>
      </a>
      <a class="report-card" href="calling_unlocked_movement.html">
        <div class="icon pink"><svg viewBox="0 0 24 24" fill="none"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.127.96.361 1.903.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.907.339 1.85.573 2.81.7A2 2 0 0 1 22 16.92z" stroke="white" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></div>
        <div class="badge">MIS + RUNO</div>
        <h2>Calling Unlocked Movement</h2>
        <p>Call connect/interest/FNI funnel, movement + unlocked leads.</p>
      </a>
    </div>

    <div class="section-label">Lead Funnels</div>
    <div class="cards">
      <a class="report-card" href="waterfall_new.html">
        <div class="icon cyan"><svg viewBox="0 0 24 24" fill="none"><path d="M3 6h18M3 12h12M3 18h6" stroke="white" stroke-width="2" stroke-linecap="round"/></svg></div>
        <div class="badge">MIS</div>
        <h2>New Leads Waterfall</h2>
        <p>Signup &rarr; unlock &rarr; apply &rarr; approve &rarr; agreement &rarr; disbursal funnel.</p>
      </a>
      <a class="report-card" href="waterfall_existing.html">
        <div class="icon cyan"><svg viewBox="0 0 24 24" fill="none"><path d="M3 6h18M3 12h12M3 18h6" stroke="white" stroke-width="2" stroke-linecap="round"/></svg></div>
        <div class="badge">MIS</div>
        <h2>Existing Leads Waterfall</h2>
        <p>Same funnel, filtered to existing leads.</p>
      </a>
      <a class="report-card" href="unlock_nonexisting.html">
        <div class="icon amber"><svg viewBox="0 0 24 24" fill="none"><circle cx="12" cy="12" r="9" stroke="white" stroke-width="2"/><path d="M12 7v5l3 3" stroke="white" stroke-width="2" stroke-linecap="round"/></svg></div>
        <div class="badge">MIS</div>
        <h2>Unlock Delay Report - New Leads</h2>
        <p>Daily unlock counts for non-existing leads.</p>
      </a>
      <a class="report-card" href="unlock_existing.html">
        <div class="icon amber"><svg viewBox="0 0 24 24" fill="none"><circle cx="12" cy="12" r="9" stroke="white" stroke-width="2"/><path d="M12 7v5l3 3" stroke="white" stroke-width="2" stroke-linecap="round"/></svg></div>
        <div class="badge">MIS</div>
        <h2>Unlock Delay Report - Existing Leads</h2>
        <p>Daily unlock counts for existing leads.</p>
      </a>
    </div>

    <div class="section-label">Tools</div>
    <div class="cards">
      <a class="report-card" href="agent-performance.html">
        <div class="icon cyan"><svg viewBox="0 0 24 24" fill="none"><path d="M12 3v12m0-12 4 4m-4-4-4 4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" stroke="white" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></div>
        <div class="badge">UPLOAD - RUNS IN YOUR BROWSER</div>
        <h2>Agent Performance</h2>
        <p>See the last saved results, or upload your own file to analyze (locally, not shared).</p>
      </a>
    </div>
  </div>
</body>
</html>
"""


def build_site(campaigns, today, selected):
    os.makedirs(os.path.join(OUT_DIR, "static"), exist_ok=True)

    # cheap, no DB calls - always keep these current so the nav/theme
    # never goes stale even on a partial refresh
    shutil.copy(os.path.join(BASE_DIR, "static", "style.css"), os.path.join(OUT_DIR, "static", "style.css"))
    shutil.copy(os.path.join(ASSETS_DIR, "report-utils.js"), os.path.join(OUT_DIR, "static", "report-utils.js"))
    shutil.copy(
        os.path.join(ASSETS_DIR, "agent-performance-static.js"),
        os.path.join(OUT_DIR, "static", "agent-performance-static.js"),
    )
    with open(os.path.join(OUT_DIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(INDEX_HTML_TEMPLATE.format(generated=GENERATED_AT.strftime("%Y-%m-%d %H:%M")))

    # simple fixed report pages - only the ones selected
    simple_pages = {
        "waterfall_new": "waterfall_new.html",
        "waterfall_existing": "waterfall_existing.html",
        "unlock_nonexisting": "unlock_nonexisting.html",
        "unlock_existing": "unlock_existing.html",
        "calling_existing_null": "calling_existing_null.html",
        "calling_unlocked_movement": "calling_unlocked_movement.html",
    }
    for key, filename in simple_pages.items():
        if key not in selected:
            continue
        info = REPORT_META[key]
        payload = get_report(key)
        html = report_page_html(info["title"], info["subtitle"], key, payload)
        with open(os.path.join(OUT_DIR, filename), "w", encoding="utf-8") as f:
            f.write(html)
        print(f"Wrote {filename}")

    if "calling_report" in selected:
        olyv_campaigns_cr = [c for c in campaigns if str(c).strip().lower().startswith("olyv")]
        if not olyv_campaigns_cr:
            print("  WARNING: no campaigns starting with 'Olyv' were found - calling-report page will be empty.")
        calling_payloads = {c: get_calling_report(c) for c in olyv_campaigns_cr}
        html = campaign_picker_page_html(
            "Calling Report",
            "Daily call activity by campaign - agent count, connects, dispositions, per-agent averages",
            "calling_report",
            calling_payloads,
        )
        with open(os.path.join(OUT_DIR, "calling-report.html"), "w", encoding="utf-8") as f:
            f.write(html)
        print("Wrote calling-report.html")

    if "dispositions" in selected:
        olyv_campaigns = [c for c in campaigns if str(c).strip().lower().startswith("olyv")]
        if not olyv_campaigns:
            print("  WARNING: no campaigns starting with 'Olyv' were found - dispositions page will be empty.")
        disposition_payloads = {c: get_dispositions(c, today) for c in olyv_campaigns}
        note = f'<p style="font-size:12px;color:#94a3b8;margin:-6px 0 18px;">Showing {escape(today)} only - this static snapshot does not support picking other dates.</p>'
        html = campaign_picker_page_html(
            "Call Disposition Dashboard",
            "Per-process disposition summary",
            "dispositions",
            disposition_payloads,
            extra_note=note,
        )
        with open(os.path.join(OUT_DIR, "dispositions.html"), "w", encoding="utf-8") as f:
            f.write(html)
        print("Wrote dispositions.html")

    if "agent_performance" in selected:
        processes = list_agent_performance_processes()
        saved_results = {p: get_agent_performance_result(p) for p in processes}
        html = agent_performance_page_html(saved_results)
        with open(os.path.join(OUT_DIR, "agent-performance.html"), "w", encoding="utf-8") as f:
            f.write(html)
        print("Wrote agent-performance.html")


if __name__ == "__main__":
    print("=" * 60)
    print("Exporting static snapshot for GitHub Pages...")
    print("=" * 60)
    selected = choose_pages()
    print(f"\nRefreshing: {', '.join(sorted(selected))}\n")
    campaigns, today = refresh_everything(selected)
    build_site(campaigns, today, selected)
    print("=" * 60)
    print(f"Done. Static site written to: {OUT_DIR}")
    skipped = set(PAGE_ORDER) - selected
    if skipped:
        print(f"Left unchanged (not selected): {', '.join(sorted(skipped))}")
        print("(If any of those pages have never been generated before,")
        print(" their file simply won't exist yet in docs/ until you run")
        print(" this again and select them.)")
    print("Next steps:")
    print("  git add docs")
    print('  git commit -m "Refresh dashboard snapshot"')
    print("  git push")
    print("(First time: enable GitHub Pages in repo Settings -> Pages ->")
    print(" Source: Deploy from branch -> main -> /docs)")
    print("=" * 60)
