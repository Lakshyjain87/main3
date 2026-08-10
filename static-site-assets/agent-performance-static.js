/**
 * Client-side re-implementation of agent_performance.py, for the static
 * site. Uses SheetJS (loaded via CDN in agent-performance.html) to parse
 * the uploaded file entirely in the browser - nothing is uploaded
 * anywhere. Mirrors the same column-detection and grouping logic as the
 * Python version so results match the live app.
 *
 * IMPORTANT: results here are NOT saved or shared - they exist only in
 * this browser tab, for this visitor. Reloading the page loses them.
 * That's the necessary tradeoff of running with no backend.
 */

function apFindColumn(columns, keywords) {
  for (const col of columns) {
    const lower = String(col).toLowerCase();
    if (keywords.every((kw) => lower.includes(kw))) return col;
  }
  return null;
}

function apWeekBucket(d) {
  // d: a JS Date. Returns [label, sortKey] matching the Python 1-7/8-14/15-21/22-end buckets.
  const day = d.getDate();
  const lastDay = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
  const monthNames = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
  const monthName = `${monthNames[d.getMonth()]} ${d.getFullYear()}`;
  if (day <= 7) return [`${monthName} \u00b7 Week 1 (1-7)`, [d.getFullYear(), d.getMonth(), 1]];
  if (day <= 14) return [`${monthName} \u00b7 Week 2 (8-14)`, [d.getFullYear(), d.getMonth(), 2]];
  if (day <= 21) return [`${monthName} \u00b7 Week 3 (15-21)`, [d.getFullYear(), d.getMonth(), 3]];
  return [`${monthName} \u00b7 Week 4 (22-${lastDay})`, [d.getFullYear(), d.getMonth(), 4]];
}

function apIsoDate(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

/** Reads a File into a SheetJS workbook. cellDates:true gives real Date objects for date cells. */
function apReadWorkbook(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = (e) => {
      try {
        const wb = XLSX.read(e.target.result, { type: "array", cellDates: true });
        resolve(wb);
      } catch (err) {
        reject(new Error("Could not read the file: " + err.message));
      }
    };
    reader.onerror = () => reject(new Error("Could not read the file."));
    reader.readAsArrayBuffer(file);
  });
}

function apSheetToRows(workbook, sheetName) {
  const sheet = workbook.Sheets[sheetName || workbook.SheetNames[0]];
  const rows = XLSX.utils.sheet_to_json(sheet, { defval: null, raw: true });
  if (!rows.length) throw new Error("The file has no rows.");
  return rows;
}

function apColumns(rows) {
  const cols = [];
  const seen = new Set();
  rows.forEach((r) => Object.keys(r).forEach((k) => { if (!seen.has(k)) { seen.add(k); cols.push(k); } }));
  return cols;
}

/** Columns where >=70% of non-null values are Date objects or date-parseable strings. */
function apDetectDateColumns(rows, columns) {
  const candidates = [];
  columns.forEach((col) => {
    const values = rows.map((r) => r[col]).filter((v) => v !== null && v !== undefined && v !== "");
    if (!values.length) return;
    // skip columns that are purely numeric (matches the pandas numeric-dtype skip)
    const allNumeric = values.every((v) => typeof v === "number");
    if (allNumeric) return;
    let parseable = 0;
    values.forEach((v) => {
      if (v instanceof Date && !isNaN(v)) parseable++;
      else if (typeof v === "string" && !isNaN(Date.parse(v))) parseable++;
    });
    if (parseable / values.length >= 0.7) candidates.push(col);
  });
  return candidates;
}

function apInspect(rows) {
  const columns = apColumns(rows);
  const dateCandidates = apDetectDateColumns(rows, columns);
  const suggestedAgent = apFindColumn(columns, ["agent", "name"]) || apFindColumn(columns, ["agent"]);
  const suggestedDate =
    apFindColumn(columns, ["loan", "disburs", "date"]) ||
    apFindColumn(columns, ["disburs", "date"]) ||
    (dateCandidates.length ? dateCandidates[0] : null);
  return {
    columns,
    date_columns: dateCandidates.length ? dateCandidates : columns,
    suggested_agent_column: suggestedAgent,
    suggested_date_column: suggestedDate,
    total_rows: rows.length,
  };
}

function apToDate(v) {
  if (v instanceof Date && !isNaN(v)) return v;
  if (typeof v === "string") {
    const d = new Date(v);
    if (!isNaN(d)) return d;
  }
  return null;
}

function apAnalyze(rows, agentColumn, dateColumn, grouping) {
  if (!rows.some((r) => agentColumn in r)) throw new Error(`Column '${agentColumn}' not found in the file.`);
  if (!rows.some((r) => dateColumn in r)) throw new Error(`Column '${dateColumn}' not found in the file.`);

  const columns = apColumns(rows);
  const idCol =
    apFindColumn(columns, ["lead", "id"]) ||
    apFindColumn(columns, ["loan", "id"]) ||
    apFindColumn(columns, ["file", "id"]);

  const work = [];
  rows.forEach((r) => {
    const agent = r[agentColumn];
    const d = apToDate(r[dateColumn]);
    if (agent === null || agent === undefined || agent === "" || !d) return;
    work.push({ agent, date: d, id: idCol ? r[idCol] : null });
  });

  if (!work.length) {
    throw new Error(
      `No rows had both a valid agent name in '${agentColumn}' and a parseable date in '${dateColumn}'.`
    );
  }

  work.forEach((w) => {
    if (grouping === "weekly") {
      const [label, sortKey] = apWeekBucket(w.date);
      w.period = label;
      w.sort = sortKey;
    } else {
      w.period = apIsoDate(w.date);
      w.sort = [w.date.getFullYear(), w.date.getMonth(), w.date.getDate()];
    }
  });

  // group by (agent, period) - distinct id values if an id column was found, else row count
  const groups = new Map(); // key "agent||period" -> {agent, period, set/count}
  work.forEach((w) => {
    const key = `${w.agent}||${w.period}`;
    if (!groups.has(key)) groups.set(key, { agent: w.agent, period: w.period, ids: idCol ? new Set() : null, count: 0 });
    const g = groups.get(key);
    if (idCol) g.ids.add(w.id);
    else g.count++;
  });

  const data = [...groups.values()]
    .map((g) => ({ agent: g.agent, period: g.period, files_done: idCol ? g.ids.size : g.count }))
    .sort((a, b) => String(a.agent).localeCompare(String(b.agent)));

  function compareSortKeys(a, b) {
    for (let i = 0; i < Math.max(a.length, b.length); i++) {
      const av = a[i] ?? 0;
      const bv = b[i] ?? 0;
      if (av !== bv) return av < bv ? -1 : 1;
    }
    return 0;
  }

  const periodOrder = [];
  const seenPeriods = new Set();
  work
    .slice()
    .sort((a, b) => compareSortKeys(a.sort, b.sort))
    .forEach((w) => {
      if (!seenPeriods.has(w.period)) {
        seenPeriods.add(w.period);
        periodOrder.push(w.period);
      }
    });

  return {
    agent_column: agentColumn,
    date_column: dateColumn,
    id_column: idCol,
    grouping,
    periods: periodOrder,
    data,
    total_rows: rows.length,
  };
}

/** Runs both daily and weekly grouping in one call, matching the combined shape the live app saves/returns. */
function apAnalyzeBoth(rows, agentColumn, dateColumn) {
  const daily = apAnalyze(rows, agentColumn, dateColumn, "daily");
  const weekly = apAnalyze(rows, agentColumn, dateColumn, "weekly");
  return {
    agent_column: daily.agent_column,
    date_column: daily.date_column,
    id_column: daily.id_column,
    total_rows: daily.total_rows,
    daily: { periods: daily.periods, data: daily.data },
    weekly: { periods: weekly.periods, data: weekly.data },
  };
}
