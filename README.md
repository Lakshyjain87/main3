# Reports Site

A Flask website, gated behind a login page, with a home hub linking to nine
pages. **Report pages never execute SQL on load** - every page reads from an
in-memory cache. SQL only runs during the daily scheduled refresh, or when a
user clicks that report's "Run Refresh" button. The Agent Performance tool
is the one exception - it works off an uploaded file, not SQL Server.

## Pages

- **`/login`** — required before anything else is reachable.
- **`/`** — home hub, cards linking to each report/tool.
- **`/dispositions`** — Call Disposition Dashboard (RUNO), filter by campaign + date.
- **`/waterfall/new`** / **`/waterfall/existing`** — Leads Waterfall (MIS).
- **`/unlock/nonexisting`** / **`/unlock/existing`** — Unlock Delay Report (MIS).
- **`/calling/existing-null`** — Calling Existing Null (MIS + RUNO).
- **`/calling/unlocked-movement`** — Calling Unlocked Movement (MIS + RUNO).
- **`/calling-report`** — Calling Report (RUNO), filter by campaign.
- **`/agent-performance`** — upload a file, see files disbursed per agent per day (no SQL, no cache).

Every page and every `/api/*` endpoint is behind login.

## Conditional formatting (green / yellow / red)

Applies only to percentage/rate columns that are explicitly listed per
report in `static/report.js` → `REPORT_FORMAT_COLUMNS`. Raw counts (leads,
attempts, agent counts, `Attempt`, `UNQ_Attempt`, etc.) are intentionally
never colored — there's no shared scale to judge a count against, so
coloring them would be misleading. This is name-based rather than
auto-detected because some legitimate rate columns (e.g. `Per_agent_attempt`,
`INT_PCT`) come back from SQL as plain decimals like `18.92` rather than
`"18.92%"` strings, and a plain decimal can't reliably be told apart from a
raw count by its shape alone.

**To format a new report or column**: add its cache key and column names to
`REPORT_FORMAT_COLUMNS` in `static/report.js`. That's the only place this
needs to change.

The rule itself, in `computeColumnThresholds` + `conditionalCellColor`:

1. For each allow-listed column, take whatever values are actually present
   in the rows currently on screen (skipping `TOTAL`/`GRAND TOTAL`, and
   skipping individual blank/NULL cells rather than disqualifying the whole
   column — several of these ratio columns are NULL on rows where the
   denominator was zero).
2. Sort them and split into thirds: bottom third red, middle third yellow,
   top third green.
3. Accepts both `"62.50%"` strings and plain numbers like `18.92` for an
   allow-listed column — a trailing `%` is stripped if present, otherwise
   the number is used as-is.

**Strictly per-column**: a cell's color depends only on where its value
sits within that same column's own values — never on another column, never
on a fixed universal cutoff. Small result sets (3-4 rows) skew toward
yellow/green since there's little room for a genuine "bottom third" with so
few data points — this becomes more meaningful with more rows.

Currently configured: `unlocks_per_signed_pct` through
`disbursed_per_agreement_pct` on both Waterfall reports; the 12 percentage
columns (`leads_called_P` through `EVER_CONNECTED_FNI`) on Calling Unlocked
Movement; `Per_agent_attempt` through `DNS_PCT` (4 per-agent ratios + 4
percentages) on Calling Report; and `Percentage` on the Disposition
Dashboard.

## Security note: DB credentials

`db.py` reads `DB_SERVER`/`DB_DATABASE`/`DB_USERNAME`/`DB_PASSWORD` from
environment variables — nothing is hardcoded in the file. If you're testing
locally and it's tempting to just paste your server/username/password
directly into `get_connection()` to save a step, keep in mind this file is
part of what gets zipped up and shared — set the env vars instead (see
below) so credentials never end up sitting in a shareable file.

## Calling Report — heads up on the hardcoded month

`QUERY_CALLING_REPORT` (in `queries.py`) has `MONTH(TRY_CAST(End_Stamp AS
DATE)) = 7` exactly as supplied — it only ever returns July data, and will
silently return nothing once August starts. The `Campaign_Name = ''` filter
was parameterized the same way as `DISPOSITION_QUERY` (a `DECLARE
@Campaign_Name` up top) so it works for whichever campaign is selected in
the UI — that part mirrors the disposition report as asked. Say the word
if you'd like the month swapped for "current month" instead.

## Agent Performance (file upload, no SQL, per-process shared results)

`/agent-performance` is intentionally outside the cache/scheduler system —
there's no SQL query behind it. Results are organized **by process**: pick
a process first, and you either land on the already-uploaded result for it,
or (admins only) get the upload flow to create one.

**Uploading (admin only):**

1. **Pick or create a process** — a name like `HDFC PA`. The dropdown lists
   every process that already has data; admins can also type a new one.
2. **Upload → `/api/agent-performance/sheets`** — if the file is an Excel
   workbook with more than one sheet, you're asked which one to read
   before anything else happens (CSV/TSV and single-sheet workbooks skip
   this automatically).
3. **`/api/agent-performance/inspect`** — scans the chosen sheet's columns,
   suggests an agent column and a date column (keyword-matched,
   case-insensitive — `disbursed_date` matches just as well as
   `loan_disbursed_date`), and lists every date-like column as a fallback.
   Numeric columns (loan amounts, phone numbers, row counts) are excluded
   from that list — pandas would otherwise misread plain numbers as epoch
   timestamps and flag them as false date-column positives.
4. **`/api/agent-performance/analyze`** — computes files-done per agent
   **both** ways at once (no need to pick one up front):
   - **Daily** — one period per calendar date.
   - **Weekly** — one period per day-of-month bucket: **1–7, 8–14, 15–21,
     22–end of month**, labeled with month/year (e.g. `Jul 2026 · Week 1
     (1-7)`) so different months don't collapse together.

   If a lead/loan ID column is found, it counts **distinct** IDs per agent
   per period (protects against a file with multiple rows per loan, e.g.
   one row per call attempt); otherwise it falls back to counting rows.
   The result is then **saved under that process name**, replacing
   whatever was there before.

**Viewing (any signed-in user — admin or visitor):** open the process from
the dropdown and the stored result renders immediately — no upload
involved, no SQL involved. The Daily/Weekly toggle and the period filter
both work instantly against the already-computed data. Visitors who pick a
process with no upload yet just see a "no data uploaded, ask an admin"
message — no upload UI is shown to them, and the underlying
sheets/inspect/analyze endpoints all reject visitor requests with a 403
even if called directly.

Storage is the same in-memory, per-key pattern as `cache_manager.py`
(`agent_performance.py` → `save_result`/`get_result`/`list_processes`) —
survives across users and sessions while the app is running, resets on
restart, replaced wholesale by the next upload for that process.

## Access levels

Two shared logins, not per-user accounts:

- **Admin** (`ADMIN_USERNAME`/`ADMIN_PASSWORD`) — every page, including
  uploading on Agent Performance.
- **Visitor** (`VISITOR_USERNAME`/`VISITOR_PASSWORD`) — **Agent Performance
  only, view-only**. Visiting any other page redirects back to Agent
  Performance; hitting any other `/api/*` endpoint returns 403. The upload
  endpoints (`sheets`/`inspect`/`analyze`) are admin-only too — the
  read-only ones (`processes`/`result`) are open to any signed-in user.
  Enforced in `app.py` by the `admin_required` decorator (vs the lighter
  `login_required` — any signed-in user, either role).

## Frontend

`static/style.css` is a small shared design system (colors, buttons,
tables, top bar) loaded by every report page and the home page, so they
stay visually consistent — edit it once to reflect everywhere. `login.html`
keeps its own self-contained dark/glass look since it's a distinct
"outside the app" moment. The home page (`/`) has a gradient hero header
with the main heading, and a card grid for the reports themselves.

## Caching architecture

- **`cache_manager.py`** — generic, reusable, thread-safe in-memory cache.
  Each report gets its own key with its own data/columns/status/timestamp/
  error, so refreshing one report never blocks or affects another. This file
  has no idea what SQL Server or a "report" even is — it just runs whatever
  zero-arg function it's given and stores the result. Nothing about it needs
  to change when you add a new report.
- **`db.py`** — the only file that talks to SQL Server (`get_connection` +
  `run_query_get_rows`), unchanged from before.
- **`queries.py`** — every report's SQL, copied verbatim, untouched.
- **`reports.py`** — the registry: maps each report to its cache key and a
  function that runs its (unmodified) query. **This is the only file you
  touch to add a new report** — see "Adding a new report" below.
- **`scheduler.py`** — APScheduler background job that refreshes every
  registered report once a day at a configurable time.
- **`app.py`** — Flask routes only. Reads are `cache_manager.get(...)`
  (never touches SQL). The Run button calls `cache_manager.refresh(...)`
  in a background thread and returns immediately; the page polls for
  completion.

### Adding a new report

1. Add its SQL to `queries.py` (or wherever makes sense).
2. In `reports.py`, add one line to `FIXED_REPORTS` (cache key → zero-arg
   fetch function) and one to `REPORT_META` (title/subtitle).
3. Add a Flask route + template if it needs its own page — copy the pattern
   in `waterfall_page()` / `unlock_page()` in `app.py`.

That's it — the cache manager, the scheduler, and the generic
`/api/report/<key>` and `/api/report/<key>/refresh` endpoints pick it up
automatically. No other file changes.

### Status lifecycle

Each cached report is one of: `Idle` (never refreshed since the app
started), `Running`, `Completed`, or `Failed`. On failure, the previous
`data`/`columns`/`last_refreshed` are left untouched — only `status` and
`error` change — so users keep seeing the last good result, and the error is
logged (`cache_manager` logger) rather than surfaced as a broken page.

### Dispositions is a special case

Unlike the other four reports, dispositions is parameterized by
campaign + date, so instead of one fixed cache entry it gets one entry
**per (campaign, date) combination** (`reports.py` →
`dispositions_cache_key`). The daily scheduled job refreshes campaigns
first, then warms today's disposition cache for every campaign it finds
(`refresh_all_dispositions_for_today`), so the dashboard has same-day data
ready without anyone needing to click Run first. Older dates are only
populated on demand via the Run button.

## 1. Install requirements

You need the **ODBC Driver 17 for SQL Server** installed on your machine
(download from Microsoft if you don't have it), then:

```bash
pip install -r requirements.txt
```

## 2. Set your environment variables

```
# Login (two shared logins - see "Access levels" above)
ADMIN_USERNAME=your_choice
ADMIN_PASSWORD=your_choice
VISITOR_USERNAME=your_choice
VISITOR_PASSWORD=your_choice
SECRET_KEY=some_long_random_string

# Database
DB_SERVER=YOUR_SERVER_NAME
DB_DATABASE=RUNO
DB_USERNAME=your_sql_user
DB_PASSWORD=your_sql_password
# DB_TRUSTED_CONNECTION=yes   # instead of DB_USERNAME/DB_PASSWORD, if using Windows Auth

# Scheduled refresh time (24h clock, server local time) - default 7:00 AM
REFRESH_HOUR=7
REFRESH_MINUTE=0

# Leave unset/false in normal use. Only set true for local debugging -
# the debug reloader is handled correctly (bootstrap runs once, not twice)
# but it's simpler to just run without it day-to-day.
FLASK_DEBUG=false
```

If you skip `ADMIN_USERNAME`/`ADMIN_PASSWORD`, it defaults to `admin`/`admin`;
skip `VISITOR_USERNAME`/`VISITOR_PASSWORD` and it defaults to
`visitor`/`visitor` — fine to test with, but change both if this is
reachable by anyone else.

Note: the waterfall/unlock queries hit the `mis` database while the
disposition query hits `RUNO`. Both go over the same connection — make sure
the SQL login you use has access to both databases.

## 3. Run it

```bash
python app.py
```

On startup, the app:
1. Starts serving pages immediately (login → home).
2. Kicks off a one-time cache warm-up in the background (so you're not
   staring at "No data cached yet" all morning waiting for 7am).
3. Starts the daily scheduler for `REFRESH_HOUR:REFRESH_MINUTE`.

Open **http://localhost:5000**.

## Notes / things you may want to adjust

- **Auth is a single shared login**, not per-user accounts — fine for an
  internal tool on your own network. For the public internet, add HTTPS and
  consider real per-user accounts.
- Cache is **in-memory** — it resets on app restart (by design, per the
  single-server scope of this refactor). The startup warm-up covers that:
  every restart re-primes the cache before anyone hits an empty report.
- Data is stored as plain Python lists of dicts (JSON-friendly) rather than
  pandas DataFrames. If you'd rather store DataFrames internally, only
  `cache_manager.py`'s `CacheEntry.data` type and `db.run_query_get_rows`'s
  return shape need to change — nothing else depends on the exact type.
- For production, run behind a proper WSGI server (e.g. `waitress` or
  `gunicorn`) instead of Flask's dev server, and keep secrets in a proper
  secrets manager rather than plain env vars long-term.
