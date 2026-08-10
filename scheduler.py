"""
Background scheduler: refreshes every registered report once a day at a
configurable time. Uses APScheduler so it runs inside the same process as
Flask, on its own thread - no separate service needed for a single-server
deployment.
"""

import logging
import os
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from reports import (
    FIXED_REPORTS,
    refresh_all_calling_reports,
    refresh_all_dispositions_for_today,
    refresh_fixed_report,
)

logger = logging.getLogger("scheduler")

# Configurable via env vars, e.g. REFRESH_HOUR=7 REFRESH_MINUTE=0 (24h clock,
# server local time).
REFRESH_HOUR = int(os.environ.get("REFRESH_HOUR", "7"))
REFRESH_MINUTE = int(os.environ.get("REFRESH_MINUTE", "0"))

_scheduler: Optional[BackgroundScheduler] = None


def refresh_all_reports() -> None:
    """
    Runs every fixed report's query, then (once campaigns are fresh) warms
    today's disposition cache and the Calling Report cache for every
    campaign. Used both by the daily cron job and by the one-time startup
    warm-up.

    Runs synchronously (block=True) on whatever thread calls it - the
    scheduler already runs jobs off the main thread, and startup wraps this
    call in its own thread, so this never blocks Flask from serving
    requests.
    """
    logger.info("Scheduled refresh starting for all reports")
    for key in FIXED_REPORTS:
        refresh_fixed_report(key, block=True)
    refresh_all_dispositions_for_today(block=True)
    refresh_all_calling_reports(block=True)
    logger.info("Scheduled refresh finished for all reports")


def start_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is not None:
        return _scheduler

    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.add_job(
        refresh_all_reports,
        trigger=CronTrigger(hour=REFRESH_HOUR, minute=REFRESH_MINUTE),
        id="daily_report_refresh",
        replace_existing=True,
        misfire_grace_time=3600,
    )
    _scheduler.start()
    logger.info("Scheduler started - daily refresh at %02d:%02d", REFRESH_HOUR, REFRESH_MINUTE)
    return _scheduler
