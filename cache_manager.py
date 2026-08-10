"""
Generic in-memory cache manager.

Every report (fixed, or parameterized like dispositions-by-campaign-by-date)
is stored under its own string key. Each key has its own CacheEntry with its
own lock, so refreshing one report never blocks or interferes with another.

This module knows nothing about SQL Server, Flask, or any specific report -
it just runs whatever zero-arg callable it's given and stores the outcome.
That's what makes it reusable: adding a new report never means touching this
file.
"""

import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("cache_manager")

STATUS_IDLE = "Idle"          # never refreshed since the app started
STATUS_RUNNING = "Running"
STATUS_COMPLETED = "Completed"
STATUS_FAILED = "Failed"


@dataclass
class CacheEntry:
    data: Optional[List[dict]] = None
    columns: Optional[List[str]] = None
    last_refreshed: Optional[datetime] = None
    status: str = STATUS_IDLE
    error: Optional[str] = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot(self) -> dict:
        """A plain-dict, JSON-safe view of this entry (used by the API)."""
        return {
            "data": self.data if self.data is not None else [],
            "columns": self.columns if self.columns is not None else [],
            "last_refreshed": self.last_refreshed.isoformat() if self.last_refreshed else None,
            "status": self.status,
            "error": self.error,
        }


class CacheManager:
    """
    Thread-safe, in-memory, per-key cache with independent refresh tracking.

    Usage:
        cache_manager.refresh("waterfall_new", lambda: run_query_get_rows(sql))
        cache_manager.get("waterfall_new")  -> dict snapshot, never touches SQL
    """

    def __init__(self):
        self._entries: Dict[str, CacheEntry] = {}
        self._store_lock = threading.Lock()  # protects the entries dict itself

    def _get_entry(self, key: str) -> CacheEntry:
        with self._store_lock:
            entry = self._entries.get(key)
            if entry is None:
                entry = CacheEntry()
                self._entries[key] = entry
            return entry

    def get(self, key: str) -> dict:
        """Returns the current cached snapshot for `key`. Never runs SQL."""
        entry = self._get_entry(key)
        with entry.lock:
            return entry.snapshot()

    def is_running(self, key: str) -> bool:
        entry = self._get_entry(key)
        with entry.lock:
            return entry.status == STATUS_RUNNING

    def refresh(
        self,
        key: str,
        fetch_func: Callable[[], Tuple[List[str], List[dict]]],
        *,
        block: bool = False,
    ) -> bool:
        """
        Executes fetch_func() (expected to return (columns, rows)) and
        updates the cache entry for `key` on success.

        - If a refresh for this key is already running, this is a no-op
          (returns False) so duplicate clicks / overlapping triggers don't
          stack up concurrent queries against SQL Server.
        - On failure, the previous data/columns/last_refreshed are left
          untouched - only status/error change - so users keep seeing the
          last good result.
        - block=True runs synchronously on the calling thread (used by the
          scheduler and the startup warm-up, which already run off the
          Flask request thread). block=False spawns a daemon thread and
          returns immediately (used by the manual Run button's HTTP call).
        """
        entry = self._get_entry(key)

        with entry.lock:
            if entry.status == STATUS_RUNNING:
                logger.info("Refresh for '%s' already running, skipping", key)
                return False
            entry.status = STATUS_RUNNING
            entry.error = None

        def _run():
            try:
                columns, rows = fetch_func()
                with entry.lock:
                    entry.data = rows
                    entry.columns = columns
                    entry.last_refreshed = datetime.now()
                    entry.status = STATUS_COMPLETED
                    entry.error = None
                logger.info("Refresh completed for '%s' (%d rows)", key, len(rows))
            except Exception as e:
                with entry.lock:
                    entry.status = STATUS_FAILED
                    entry.error = str(e)
                    # data / columns / last_refreshed intentionally left as-is
                logger.exception("Refresh FAILED for '%s': %s", key, e)

        if block:
            _run()
        else:
            threading.Thread(target=_run, daemon=True).start()
        return True

    def keys(self) -> List[str]:
        with self._store_lock:
            return list(self._entries.keys())


# Single shared instance used by the whole app.
cache_manager = CacheManager()
