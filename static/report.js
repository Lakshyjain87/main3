/**
 * Shared logic for any report page: load cached data on page open, and
 * drive the manual Run/Refresh button + status polling. Used by
 * waterfall.html (waterfall + unlock reports) and dispositions.html.
 *
 * IMPORTANT: loadOnce() only ever GETs the data endpoint - it never
 * triggers a SQL query. Only runRefresh() (POST) does, and only when the
 * user clicks the button.
 */

const STATUS_COLORS = {
  Idle: "#999",
  Running: "#f39c12",
  Completed: "#16a34a",
  Failed: "#c0392b",
};

function statusBadgeHTML(status) {
  const color = STATUS_COLORS[status] || "#999";
  const runningClass = status === "Running" ? " is-running" : "";
  return `<span class="status-badge${runningClass}" style="background:${color};">${status}</span>`;
}

function formatTimestamp(iso) {
  if (!iso) return "Never";
  const d = new Date(iso);
  return d.toLocaleString();
}

/**
 * Renders the empty-state box with either the neutral "no data yet" icon
 * or a red error icon + message. Used by every report page's catch blocks
 * so errors look consistent instead of falling back to plain text.
 */
function renderEmptyState(el, message, isError) {
  const icon = isError
    ? '<svg width="32" height="32" viewBox="0 0 24 24" fill="none" style="margin-bottom:8px;"><circle cx="12" cy="12" r="9" stroke="#dc2626" stroke-width="1.5"/><path d="M12 8v5M12 16h.01" stroke="#dc2626" stroke-width="1.5" stroke-linecap="round"/></svg>'
    : '<svg width="32" height="32" viewBox="0 0 24 24" fill="none" style="margin-bottom:8px;opacity:0.4;"><path d="M9 17v-6M15 17v-2M12 17v-4M6 21h12a2 2 0 0 0 2-2V7l-5-5H6a2 2 0 0 0-2 2v15a2 2 0 0 0 2 2z" stroke="#64748b" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const color = isError ? "#dc2626" : "inherit";
  el.innerHTML = `${icon}<div style="color:${color};">${message}</div>`;
  el.style.display = "block";
}

/**
 * Conditional formatting (green/yellow/red) for report tables.
 *
 * Applies ONLY to columns explicitly listed for that report in
 * REPORT_FORMAT_COLUMNS below - percentage/rate metrics, never raw counts
 * (leads, attempts, agent counts, etc.). A few of these columns come back
 * from SQL as plain decimals (e.g. 18.92) rather than "18.92%" strings, so
 * the parser accepts both - it strips a trailing % if present, otherwise
 * reads the number as-is. Plain numeric columns can't be told apart from
 * raw counts automatically, which is why this is name-based rather than
 * auto-detected.
 *
 * STRICTLY per-column: a cell's color comes only from where its value
 * falls within that SAME column's own values across rows (33rd/67th
 * percentile split) - never compared against any other column. Uses
 * whatever values are actually present - a column with some blank/NULL
 * cells (common for ratio columns with a zero denominator) still gets
 * formatted using whichever rows do have a value. Text/date/label columns
 * and "TOTAL"/"GRAND TOTAL" rows are never colored.
 */
const FORMAT_COLORS = {
  green: "#c6f6d5",
  yellow: "#fef9c3",
  red: "#fecaca",
};

// Exact column names (as returned by each report's query) to apply
// conditional formatting to. Add a report's key here (see reports.py /
// app.py route for the key) with its percentage/rate columns to enable
// formatting on a new report - everything else is automatic from there.
const REPORT_FORMAT_COLUMNS = {
  waterfall_new: [
    "unlocks_per_signed_pct",
    "applies_per_unlocks_pct",
    "approves_per_kyc_pct",
    "agreement_per_approves_pct",
    "disbursed_per_agreement_pct",
  ],
  waterfall_existing: [
    "unlocks_per_signed_pct",
    "applies_per_unlocks_pct",
    "approves_per_kyc_pct",
    "agreement_per_approves_pct",
    "disbursed_per_agreement_pct",
  ],
  calling_unlocked_movement: [
    "leads_called_P",
    "CONNECTED_P",
    "FIRST_CONNECTED_INT",
    "FIRST_CONNECTED_INT_APP",
    "FIRST_CONNECTED_Follow",
    "FIRST_CONNECTED_Follow_APP",
    "EVER_CONNECTED_INT",
    "EVER_CONNECTED_INT_APP",
    "EVER_CONNECTED_Follow",
    "EVER_CONNECTED_Follow_MOV",
    "FIRST_CONNECTED_FNI",
    "EVER_CONNECTED_FNI",
  ],
  calling_report: [
    "Per_agent_attempt",
    "Per_agent_attempt_unique",
    "Per_agent_Connected",
    "Per_agent_unique_Connected",
    "INT_PCT",
    "FOLLOWUP_PCT",
    "FNI_PCT",
    "DNS_PCT",
  ],
  dispositions: ["Percentage"],
};

function isTotalRow(row, columns) {
  const firstVal = row[columns[0]];
  if (typeof firstVal !== "string") return false;
  const v = firstVal.trim().toLowerCase();
  return v === "total" || v === "grand total";
}

// Accepts "62.50%" (strips the %) or a plain number like 18.92 - both are
// valid for a column that's been explicitly allow-listed above.
const NUMERIC_OR_PERCENT_PATTERN = /^-?\d+(\.\d+)?%?$/;

function parseFormatValue(raw) {
  if (raw === null || raw === undefined || raw === "") return null;
  if (typeof raw === "number") return raw;
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!NUMERIC_OR_PERCENT_PATTERN.test(trimmed)) return null;
  return parseFloat(trimmed.replace("%", ""));
}

/**
 * One pass over the current rows, building a { colName: {low, high} }
 * percentile split for every allow-listed column present in this result.
 * Call once per render, reuse for every cell in that render.
 *
 * @param {string} reportKey - key into REPORT_FORMAT_COLUMNS (e.g.
 *   "waterfall_new", "calling_report"). Pass null/undefined for reports
 *   with no formatting configured - returns {} (nothing gets colored).
 */
function computeColumnThresholds(rows, columns, reportKey) {
  const thresholds = {};
  const allowedColumns = REPORT_FORMAT_COLUMNS[reportKey] || [];
  const nonTotalRows = rows.filter((r) => !isTotalRow(r, columns));

  allowedColumns.forEach((col) => {
    if (!columns.includes(col)) return; // not present in this result - skip quietly

    // Use whatever values ARE present - a ratio column often has some
    // blank/NULL cells (e.g. divide-by-zero guarded to NULL in SQL) and
    // that shouldn't disqualify the whole column from being formatted.
    const values = nonTotalRows
      .map((r) => parseFormatValue(r[col]))
      .filter((v) => v !== null);

    if (values.length < 2) return; // not enough data points for a 3-way split

    values.sort((a, b) => a - b);
    thresholds[col] = {
      low: values[Math.floor(values.length * 0.33)],
      high: values[Math.floor(values.length * 0.67)],
    };
  });
  return thresholds;
}

function conditionalCellColor(col, rawValue, thresholds, row, columns) {
  const t = thresholds[col];
  if (!t || isTotalRow(row, columns)) return null;
  const value = parseFormatValue(rawValue);
  if (value === null) return null;
  if (value >= t.high) return FORMAT_COLORS.green;
  if (value >= t.low) return FORMAT_COLORS.yellow;
  return FORMAT_COLORS.red;
}

/**
 * Creates a controller for one report's UI.
 *
 * @param {object} opts
 * @param {() => string} opts.dataUrl - returns the current GET endpoint (can depend on filters)
 * @param {() => string} opts.refreshUrl - returns the current POST endpoint
 * @param {(payload) => void} opts.onData - called with the latest snapshot to render
 * @param {HTMLElement} opts.runButton
 * @param {HTMLElement} opts.statusEl - shows the status badge
 * @param {HTMLElement} opts.timestampEl - shows "Last refreshed: ..."
 */
function createReportController(opts) {
  let polling = null;

  function renderMeta(payload) {
    opts.statusEl.innerHTML = statusBadgeHTML(payload.status);
    opts.timestampEl.textContent = "Last refreshed: " + formatTimestamp(payload.last_refreshed);
    const running = payload.status === "Running";
    opts.runButton.disabled = running;
    opts.runButton.textContent = running ? "Refreshing..." : "Run Refresh";
    if (payload.status === "Failed" && payload.error) {
      opts.timestampEl.title = "Last error: " + payload.error;
    } else {
      opts.timestampEl.title = "";
    }
  }

  async function loadOnce() {
    const res = await fetch(opts.dataUrl());
    const payload = await res.json();
    if (payload.error && !("status" in payload)) {
      throw new Error(payload.error);
    }
    renderMeta(payload);
    opts.onData(payload);
    return payload;
  }

  function stopPolling() {
    if (polling) {
      clearInterval(polling);
      polling = null;
    }
  }

  function startPolling() {
    stopPolling();
    polling = setInterval(async () => {
      const payload = await loadOnce();
      if (payload.status !== "Running") {
        stopPolling();
      }
    }, 1500);
  }

  async function init() {
    const payload = await loadOnce();
    // If a scheduled refresh happens to be running when the page loads,
    // start polling automatically so the UI updates itself when it finishes.
    if (payload.status === "Running") {
      startPolling();
    }
  }

  async function runRefresh() {
    opts.runButton.disabled = true;
    opts.runButton.textContent = "Refreshing...";
    await fetch(opts.refreshUrl(), { method: "POST" });
    startPolling();
  }

  opts.runButton.addEventListener("click", runRefresh);

  function destroy() {
    stopPolling();
    opts.runButton.removeEventListener("click", runRefresh);
  }

  return { init, loadOnce, runRefresh, destroy };
}
