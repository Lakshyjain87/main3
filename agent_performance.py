"""
Agent Performance - parses an uploaded spreadsheet (xlsx/xls/csv/tsv) and
computes, per agent per period, how many loans/files were disbursed.

Flow (all steps stateless except the final save, which is now persisted -
see the store section below; the browser re-sends the file for each step):

1. list_sheets()   - for Excel files with multiple sheets, lets the user
   pick which one to read (CSV/TSV and single-sheet Excel skip this).
2. inspect_file()  - scans the chosen sheet's columns, suggests an agent
   column and a date column, lists every date-like column as a fallback.
3. analyze_file()  - groups files-done by agent, either per calendar day
   ("daily") or into 4 buckets per month ("weekly": 1-7, 8-14, 15-21,
   22-end), for whichever agent/date columns were chosen.

Results are then saved per PROCESS in a small in-memory + disk-backed
store (see save_result/get_result/list_processes below) - one admin's
upload is visible to every logged-in user (admin or visitor) until a new
upload for that same process replaces it, and also to export_static_site.py
when publishing the static snapshot.
"""

import calendar
import threading
from datetime import datetime
from io import BytesIO
from typing import Optional

import pandas as pd

SUPPORTED_EXTENSIONS = {"xlsx", "xls", "xlsm", "csv", "tsv"}
EXCEL_EXTENSIONS = {"xlsx", "xls", "xlsm"}


def _find_column(columns, *keywords: str) -> Optional[str]:
    """Case-insensitive: first column whose name contains all given keywords."""
    for col in columns:
        lower = str(col).lower()
        if all(kw in lower for kw in keywords):
            return col
    return None


def list_sheets(file_bytes: bytes, filename: str) -> list:
    """Returns sheet names for an Excel file, or [] for CSV/TSV (which have
    no concept of sheets) or a single-sheet workbook - the caller can skip
    the sheet-picker step in either case."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in EXCEL_EXTENSIONS:
        return []
    try:
        xl = pd.ExcelFile(BytesIO(file_bytes))
    except Exception as e:
        raise ValueError(f"Could not read the file: {e}")
    return xl.sheet_names


def _read_dataframe(file_bytes: bytes, filename: str, sheet_name: Optional[str] = None) -> pd.DataFrame:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type \".{ext}\" - upload a .xlsx, .xls, .csv, or .tsv file."
        )

    buf = BytesIO(file_bytes)
    try:
        if ext in EXCEL_EXTENSIONS:
            df = pd.read_excel(buf, sheet_name=sheet_name if sheet_name else 0)
        elif ext == "tsv":
            df = pd.read_csv(buf, sep="\t")
        else:
            df = pd.read_csv(buf)
    except Exception as e:
        raise ValueError(f"Could not read the file: {e}")

    if df.empty:
        raise ValueError("The file has no rows.")
    return df


def _detect_date_columns(df: pd.DataFrame) -> list:
    """Columns where most non-null values parse as a date - candidates to
    offer the user, not a hard guarantee (false positives are still
    possible and fine, since the user picks the final one).

    Numeric dtype columns (int64/float64) are skipped: pandas' to_datetime
    silently reinterprets plain numbers as epoch timestamps rather than
    failing, which would otherwise flag things like loan amounts or phone
    numbers as "dates" just because they technically parsed.
    """
    candidates = []
    for col in df.columns:
        if pd.api.types.is_numeric_dtype(df[col]):
            continue
        sample = df[col].dropna()
        if sample.empty:
            continue
        parsed = pd.to_datetime(sample, errors="coerce")
        if parsed.notna().mean() >= 0.7:
            candidates.append(str(col))
    return candidates


def inspect_file(file_bytes: bytes, filename: str, sheet_name: Optional[str] = None) -> dict:
    """
    Returns column info for the upload UI to build its "which column is
    the date?" picker from - does no grouping yet.
    """
    df = _read_dataframe(file_bytes, filename, sheet_name)
    columns = [str(c) for c in df.columns]
    date_candidates = _detect_date_columns(df)

    suggested_agent = _find_column(df.columns, "agent", "name") or _find_column(df.columns, "agent")
    suggested_date = (
        _find_column(df.columns, "loan", "disburs", "date")
        or _find_column(df.columns, "disburs", "date")
        or (date_candidates[0] if date_candidates else None)
    )

    return {
        "columns": columns,
        "date_columns": date_candidates if date_candidates else columns,
        "suggested_agent_column": str(suggested_agent) if suggested_agent else None,
        "suggested_date_column": str(suggested_date) if suggested_date else None,
        "total_rows": int(len(df)),
    }


def _week_bucket(d) -> tuple:
    """
    Buckets a date into one of 4 day-of-month ranges: 1-7, 8-14, 15-21,
    22-end. Returns (label, sort_key) - label includes month/year so
    different months' buckets don't get merged together.
    """
    day = d.day
    last_day = calendar.monthrange(d.year, d.month)[1]
    month_name = d.strftime("%b %Y")
    if day <= 7:
        return f"{month_name} \u00b7 Week 1 (1-7)", (d.year, d.month, 1)
    if day <= 14:
        return f"{month_name} \u00b7 Week 2 (8-14)", (d.year, d.month, 2)
    if day <= 21:
        return f"{month_name} \u00b7 Week 3 (15-21)", (d.year, d.month, 3)
    return f"{month_name} \u00b7 Week 4 (22-{last_day})", (d.year, d.month, 4)


def analyze_file(
    file_bytes: bytes,
    filename: str,
    agent_column: str,
    date_column: str,
    grouping: str = "daily",
    sheet_name: Optional[str] = None,
) -> dict:
    """
    grouping: "daily" (one period per calendar date) or "weekly" (one
    period per day-of-month bucket, see _week_bucket).
    """
    df = _read_dataframe(file_bytes, filename, sheet_name)

    if agent_column not in df.columns:
        raise ValueError(f"Column '{agent_column}' not found in the file.")
    if date_column not in df.columns:
        raise ValueError(f"Column '{date_column}' not found in the file.")

    id_col = (
        _find_column(df.columns, "lead", "id")
        or _find_column(df.columns, "loan", "id")
        or _find_column(df.columns, "file", "id")
    )

    keep_cols = [agent_column, date_column] + ([id_col] if id_col else [])
    work = df[keep_cols].copy()
    work[date_column] = pd.to_datetime(work[date_column], errors="coerce")
    work = work.dropna(subset=[date_column, agent_column])

    if work.empty:
        raise ValueError(
            f"No rows had both a valid agent name in '{agent_column}' and a "
            f"parseable date in '{date_column}'."
        )

    if grouping == "weekly":
        buckets = work[date_column].dt.date.map(_week_bucket)
        work["period"] = buckets.map(lambda t: t[0])
        work["_sort"] = buckets.map(lambda t: t[1])
    else:
        work["period"] = work[date_column].dt.date.astype(str)
        work["_sort"] = work[date_column].dt.date.map(lambda d: (d.year, d.month, d.day))

    if id_col:
        # Distinct loans/leads per agent per period - protects against a
        # file with multiple rows per loan (e.g. one row per call attempt).
        grouped = (
            work.groupby([agent_column, "period"])[id_col]
            .nunique()
            .reset_index(name="files_done")
        )
    else:
        grouped = work.groupby([agent_column, "period"]).size().reset_index(name="files_done")

    grouped = grouped.rename(columns={agent_column: "agent"})
    grouped["files_done"] = grouped["files_done"].astype(int)

    period_order = (
        work[["period", "_sort"]].drop_duplicates().sort_values("_sort")["period"].tolist()
    )

    data = grouped.sort_values("agent").to_dict(orient="records")

    return {
        "agent_column": str(agent_column),
        "date_column": str(date_column),
        "id_column": str(id_col) if id_col else None,
        "grouping": grouping,
        "periods": period_order,
        "data": data,
        "total_rows": int(len(df)),
    }


# ---------------------------------------------------------------------------
# Per-process result store. One admin's upload for a process is visible to
# every logged-in user (admin or visitor) until a new upload for that same
# process replaces it. Backed by a small JSON file next to this script (see
# _STORE_PATH below) so that (a) results survive an app restart, and (b)
# export_static_site.py - which runs as a completely separate process - can
# see what was uploaded through the live app. Reads/writes still go through
# the in-memory _results dict first for speed; the file is just how that
# state gets shared across process boundaries.
# ---------------------------------------------------------------------------
import json
import os

_store_lock = threading.Lock()
_STORE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent_performance_results.json")


def _load_from_disk() -> dict:
    if not os.path.exists(_STORE_PATH):
        return {}
    try:
        with open(_STORE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _save_to_disk(data: dict) -> None:
    try:
        with open(_STORE_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        pass  # non-fatal - the in-memory copy for this process still works


_results: dict = _load_from_disk()  # process name -> result dict + upload metadata


def save_result(process: str, result: dict, uploaded_by: str) -> None:
    with _store_lock:
        _results[process] = {
            **result,
            "uploaded_by": uploaded_by,
            "uploaded_at": datetime.now().isoformat(),
        }
        _save_to_disk(_results)


def get_result(process: str) -> Optional[dict]:
    with _store_lock:
        entry = _results.get(process)
        return dict(entry) if entry is not None else None


def list_processes() -> list:
    with _store_lock:
        return sorted(_results.keys())
