"""
Report registry.

This is the ONLY file you touch to add a new report to the caching system.
Register it here with a cache key, a title/subtitle for the UI, and a
zero-arg function that runs its (unmodified) SQL and returns (columns, rows).
The cache manager, scheduler, and Flask routes are all generic and pick up
new entries automatically - see README.md.

Dispositions and the Calling Report are the two exceptions: both are
parameterized by campaign (dispositions also by date), so each gets one
cache entry PER PARAMETER COMBINATION instead of a single fixed one - see
the helper functions below FIXED_REPORTS/REPORT_META.

Conditional formatting (green/yellow/red) needs no configuration here at
all - static/report.js applies it automatically to every numeric or
percentage column it finds in whatever a report returns, based only on
that column's own values. See computeColumnThresholds in report.js.
"""

from datetime import date

from cache_manager import cache_manager
from db import run_query_get_rows
from queries import (
    CAMPAIGNS_QUERY,
    DISPOSITION_QUERY,
    QUERY_CALLING_EXISTING_NULL,
    QUERY_CALLING_REPORT,
    QUERY_CALLING_UNLOCKED_MOVEMENT,
    UNLOCK_QUERIES,
    WATERFALL_QUERIES,
)

# ---------------------------------------------------------------------------
# Fixed (non-parameterized) reports - one cache entry each.
# To add a new report: add one line here, and one line in REPORT_META below.
# ---------------------------------------------------------------------------
FIXED_REPORTS = {
    "campaigns": lambda: run_query_get_rows(CAMPAIGNS_QUERY),
    "waterfall_new": lambda: run_query_get_rows(WATERFALL_QUERIES["new"]["sql"]),
    "waterfall_existing": lambda: run_query_get_rows(WATERFALL_QUERIES["existing"]["sql"]),
    "unlock_nonexisting": lambda: run_query_get_rows(UNLOCK_QUERIES["nonexisting"]["sql"]),
    "unlock_existing": lambda: run_query_get_rows(UNLOCK_QUERIES["existing"]["sql"]),
    "calling_existing_null": lambda: run_query_get_rows(QUERY_CALLING_EXISTING_NULL),
    "calling_unlocked_movement": lambda: run_query_get_rows(QUERY_CALLING_UNLOCKED_MOVEMENT),
}

REPORT_META = {
    "waterfall_new": {
        "title": WATERFALL_QUERIES["new"]["title"],
        "subtitle": WATERFALL_QUERIES["new"]["subtitle"],
    },
    "waterfall_existing": {
        "title": WATERFALL_QUERIES["existing"]["title"],
        "subtitle": WATERFALL_QUERIES["existing"]["subtitle"],
    },
    "unlock_nonexisting": {
        "title": UNLOCK_QUERIES["nonexisting"]["title"],
        "subtitle": UNLOCK_QUERIES["nonexisting"]["subtitle"],
    },
    "unlock_existing": {
        "title": UNLOCK_QUERIES["existing"]["title"],
        "subtitle": UNLOCK_QUERIES["existing"]["subtitle"],
    },
    "calling_existing_null": {
        "title": "Calling Existing Null",
        "subtitle": "Existing leads, unlocked >100 days pre-lead, expiry day 30 \u00b7 last 30 days",
    },
    "calling_unlocked_movement": {
        "title": "Calling Unlocked Movement",
        "subtitle": "Existing/movement leads \u00b7 lead_created_at 2026-06-01 to 2026-08-01",
    },
}


def refresh_fixed_report(key: str, block: bool = False) -> bool:
    if key not in FIXED_REPORTS:
        raise ValueError(f"Unknown report key: {key}")
    return cache_manager.refresh(key, FIXED_REPORTS[key], block=block)


def get_report(key: str) -> dict:
    return cache_manager.get(key)


def _known_campaigns() -> list:
    campaigns_entry = get_report("campaigns")
    return [row["Campaign_Name"] for row in campaigns_entry.get("data") or []]


# ---------------------------------------------------------------------------
# Dispositions - parameterized by campaign + date, so it gets one cache
# entry PER (campaign, date) combination instead of a single fixed one.
# ---------------------------------------------------------------------------
def dispositions_cache_key(campaign: str, call_date: str) -> str:
    return f"dispositions::{campaign}::{call_date}"


def fetch_dispositions(campaign: str, call_date: str):
    return run_query_get_rows(DISPOSITION_QUERY, (campaign, call_date))


def refresh_dispositions(campaign: str, call_date: str, block: bool = False) -> bool:
    key = dispositions_cache_key(campaign, call_date)
    return cache_manager.refresh(key, lambda: fetch_dispositions(campaign, call_date), block=block)


def get_dispositions(campaign: str, call_date: str) -> dict:
    return cache_manager.get(dispositions_cache_key(campaign, call_date))


def refresh_all_dispositions_for_today(block: bool = False) -> None:
    """
    Called by the scheduler after the campaigns cache is refreshed: warms
    today's disposition cache for every known campaign, so the dashboard
    has same-day data ready without anyone needing to hit Run first.
    """
    today = date.today().isoformat()
    for campaign in _known_campaigns():
        refresh_dispositions(campaign, today, block=block)


# ---------------------------------------------------------------------------
# Calling Report - parameterized by campaign only (the query itself covers
# a fixed month), so one cache entry PER campaign, same pattern as
# dispositions minus the date dimension.
# ---------------------------------------------------------------------------
def calling_report_cache_key(campaign: str) -> str:
    return f"calling_report::{campaign}"


def fetch_calling_report(campaign: str):
    return run_query_get_rows(QUERY_CALLING_REPORT, (campaign,))


def refresh_calling_report(campaign: str, block: bool = False) -> bool:
    key = calling_report_cache_key(campaign)
    return cache_manager.refresh(key, lambda: fetch_calling_report(campaign), block=block)


def get_calling_report(campaign: str) -> dict:
    return cache_manager.get(calling_report_cache_key(campaign))


def refresh_all_calling_reports(block: bool = False) -> None:
    """Same idea as refresh_all_dispositions_for_today: warm every campaign."""
    for campaign in _known_campaigns():
        refresh_calling_report(campaign, block=block)
