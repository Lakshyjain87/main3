/**
 * Static-site version of report.js's table-formatting helpers.
 * No fetch(), no refresh button, no polling - this site is a read-only
 * snapshot. Pages embed their data directly as JSON and call these
 * functions to render + conditionally color the table.
 */

const FORMAT_COLORS = {
  green: "#c6f6d5",
  yellow: "#fef9c3",
  red: "#fecaca",
};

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

const NUMERIC_OR_PERCENT_PATTERN = /^-?\d+(\.\d+)?%?$/;

function parseFormatValue(raw) {
  if (raw === null || raw === undefined || raw === "") return null;
  if (typeof raw === "number") return raw;
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!NUMERIC_OR_PERCENT_PATTERN.test(trimmed)) return null;
  return parseFloat(trimmed.replace("%", ""));
}

function computeColumnThresholds(rows, columns, reportKey) {
  const thresholds = {};
  const allowedColumns = REPORT_FORMAT_COLUMNS[reportKey] || [];
  const nonTotalRows = rows.filter((r) => !isTotalRow(r, columns));

  allowedColumns.forEach((col) => {
    if (!columns.includes(col)) return;
    const values = nonTotalRows
      .map((r) => parseFormatValue(r[col]))
      .filter((v) => v !== null);
    if (values.length < 2) return;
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

function formatCell(val) {
  return val === null || val === undefined ? "" : val;
}

function formatTimestamp(iso) {
  if (!iso) return "Never";
  const d = new Date(iso);
  return d.toLocaleString();
}

function rankBadge(index) {
  if (index === 0) return '<span class="rank-badge gold">1</span>';
  if (index === 1) return '<span class="rank-badge silver">2</span>';
  if (index === 2) return '<span class="rank-badge bronze">3</span>';
  return `<span class="rank-badge">${index + 1}</span>`;
}

/**
 * Downloads rows as a proper .xlsx file - one Excel column per key in
 * `columns`, in that order (not everything crammed into one cell).
 * Requires SheetJS (window.XLSX) to already be loaded on the page.
 */
function downloadAsExcel(columns, rows, filename) {
  if (typeof XLSX === "undefined") {
    alert("Excel export isn't available right now (the export library didn't load). Check your internet connection and try again.");
    return;
  }
  const cleanRows = rows.map((row) => {
    const out = {};
    columns.forEach((col) => { out[col] = row[col] === undefined ? "" : row[col]; });
    return out;
  });
  const worksheet = XLSX.utils.json_to_sheet(cleanRows, { header: columns });
  const workbook = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(workbook, worksheet, "Report");
  XLSX.writeFile(workbook, filename.endsWith(".xlsx") ? filename : `${filename}.xlsx`);
}

function safeFilenamePart(s) {
  return String(s).replace(/[^a-z0-9]+/gi, "_").replace(/^_+|_+$/g, "") || "report";
}

/** Renders payload.data/columns into the given table + empty-state elements. */
function renderStaticTable(payload, reportKey, table, headRow, tbody, emptyMsg, legend) {
  if (!payload.data || !payload.data.length) {
    table.style.display = "none";
    emptyMsg.style.display = "block";
    return;
  }
  emptyMsg.style.display = "none";
  const columns = payload.columns;
  const thresholds = computeColumnThresholds(payload.data, columns, reportKey);

  headRow.innerHTML = columns.map((c) => `<th>${c}</th>`).join("");
  tbody.innerHTML = payload.data
    .map(
      (row) => `
    <tr>${columns
      .map((c) => {
        const color = conditionalCellColor(c, row[c], thresholds, row, columns);
        const style = color ? ` style="background:${color};"` : "";
        return `<td${style}>${formatCell(row[c])}</td>`;
      })
      .join("")}</tr>
  `
    )
    .join("");
  table.style.display = "table";
  if (legend) legend.style.display = Object.keys(thresholds).length ? "flex" : "none";
}
