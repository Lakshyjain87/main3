AGENT_PERFORMANCE_STYLE = """
<style>
  .role-note { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--muted); background: #f1f5f9; padding: 4px 10px; border-radius: 999px; }
  .upload-zone { border: 2px dashed var(--border); border-radius: var(--radius); background: var(--card); padding: 32px; text-align: center; transition: border-color 0.15s, background 0.15s; margin-bottom: 16px; }
  .upload-zone.dragover { border-color: var(--accent); background: var(--accent-light); }
  .upload-zone svg { opacity: 0.4; margin-bottom: 10px; }
  .upload-zone p { margin: 4px 0; color: var(--muted); font-size: 13px; }
  .upload-zone .filename { font-weight: 700; color: var(--ink); font-size: 14px; }
  .upload-zone input[type=file] { display: none; }
  .upload-zone label.pick-btn { display: inline-block; margin-top: 10px; padding: 8px 16px; background: var(--accent-light); color: var(--accent); border-radius: 8px; font-size: 13px; font-weight: 600; cursor: pointer; }
  .upload-zone label.pick-btn:hover { background: #e0e5ff; }
  .config-card { margin-bottom: 16px; }
  .config-card .filters { margin-bottom: 0; }
  .hint { font-size: 11px; color: var(--muted); margin-top: 4px; }
  .grouping-toggle { display: inline-flex; background: #eef0f6; border-radius: 8px; padding: 3px; gap: 2px; }
  .grouping-toggle button { border: none; background: transparent; padding: 7px 14px; font-size: 13px; font-weight: 600; color: var(--muted); border-radius: 6px; cursor: pointer; transition: background 0.15s, color 0.15s; }
  .grouping-toggle button.active { background: #fff; color: var(--accent); box-shadow: 0 1px 3px rgba(15,23,42,0.12); }
  .summary-bar { display: flex; gap: 20px; flex-wrap: wrap; font-size: 13px; color: var(--muted); margin-bottom: 16px; align-items: center; }
  .summary-bar strong { color: var(--ink); }
  .rank-badge { display: inline-flex; align-items: center; justify-content: center; width: 20px; height: 20px; border-radius: 50%; background: #eef2ff; color: var(--accent); font-size: 11px; font-weight: 700; margin-right: 8px; }
  .rank-badge.gold { background: #fef3c7; color: #b45309; }
  .rank-badge.silver { background: #e5e7eb; color: #4b5563; }
  .rank-badge.bronze { background: #fed7aa; color: #9a3412; }
  .section-divider { margin: 40px 0 20px; padding-top: 24px; border-top: 1px solid var(--border); }
  .local-note { font-size: 12px; color: #b45309; background: #fffbeb; border: 1px solid #fde68a; padding: 8px 12px; border-radius: 8px; margin-bottom: 16px; }
</style>
"""

# The {saved_json} placeholder is filled with the currently-saved
# per-process results (read-only, from the live app's cache at export
# time). The upload/analyze tool below it is fully client-side and does
# NOT write back to that data - it's local-only, per visitor.
AGENT_PERFORMANCE_BODY = """
<div class="page narrow">
  <a class="back-link" href="index.html">&larr; All reports</a>
  <h1 class="page-title">Agent Performance</h1>
  <p class="page-subtitle">Files disbursed per agent, by process - daily or weekly</p>

  <div class="card process-card" style="display:flex;align-items:flex-end;gap:14px;flex-wrap:wrap;margin-bottom:20px;">
    <div class="field">
      <label for="processSelect">Saved results (as of export time)</label>
      <select id="processSelect" style="min-width:240px;"><option value="">Select a process...</option></select>
    </div>
  </div>
  <div id="savedArea"></div>

  <div class="section-divider">
    <h2 style="font-size:18px;margin:0 0 6px;">Analyze your own file</h2>
    <p class="page-subtitle" style="margin:0 0 14px;">Runs entirely in your browser - your file is never uploaded anywhere.</p>
    <div class="local-note">Results below are only visible in this browser tab and are not saved or shared with anyone else. Reloading the page clears them.</div>

    <div class="upload-zone" id="dropZone">
      <svg width="32" height="32" viewBox="0 0 24 24" fill="none"><path d="M12 3v12m0-12 4 4m-4-4-4 4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" stroke="#64748b" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
      <p id="dropText">Drag a file here, or</p>
      <label class="pick-btn" for="fileInput">Choose file</label>
      <input type="file" id="fileInput" accept=".xlsx,.xls,.xlsm,.csv,.tsv">
      <p style="font-size:11px;">.xlsx, .xls, .csv, or .tsv</p>
    </div>
    <div id="status" class="empty-msg" style="display:none;"></div>
    <div id="sheetArea" style="display:none;"></div>
    <div id="configArea" style="display:none;"></div>
    <div id="localResultArea"></div>
  </div>
</div>

<script src="static/agent-performance-static.js"></script>
<script>
const SAVED_RESULTS = __SAVED_JSON__;

// ---------------------------------------------------------------------
// Saved (read-only) results, embedded at export time.
// ---------------------------------------------------------------------
const processSelect = document.getElementById('processSelect');
const savedArea = document.getElementById('savedArea');

Object.keys(SAVED_RESULTS).forEach(p => {
  const opt = document.createElement('option');
  opt.value = p; opt.textContent = p;
  processSelect.appendChild(opt);
});
if (Object.keys(SAVED_RESULTS).length === 1) {
  processSelect.value = Object.keys(SAVED_RESULTS)[0];
  renderSavedResult(processSelect.value);
}
processSelect.addEventListener('change', () => {
  if (processSelect.value) renderSavedResult(processSelect.value);
  else savedArea.innerHTML = '';
});

function renderResultTable(container, result) {
  container.innerHTML = `
    <div class="summary-bar">
      <div>Uploaded by <strong>${result.uploaded_by || 'unknown'}</strong> on <strong>${formatTimestamp(result.uploaded_at)}</strong></div>
      <div>Rows: <strong>${result.total_rows}</strong></div>
    </div>
    <div class="card filters" style="margin-bottom:16px;">
      <div class="field">
        <label>Group By</label>
        <div class="grouping-toggle">
          <button type="button" class="dailyBtn active">Daily</button>
          <button type="button" class="weeklyBtn">Weekly (1-7, 8-14, 15-21, 22-end)</button>
        </div>
      </div>
      <div class="field">
        <label>Period</label>
        <select class="periodFilter"><option value="__all__">All periods</option></select>
      </div>
      <button class="download-btn downloadBtn" style="align-self:flex-end;">&#8681; Download Excel</button>
    </div>
    <div class="table-wrap">
      <table><thead><tr><th>Agent</th><th>Files Done</th></tr></thead><tbody class="resultBody"></tbody></table>
    </div>
  `;
  const periodFilter = container.querySelector('.periodFilter');
  const dailyBtn = container.querySelector('.dailyBtn');
  const weeklyBtn = container.querySelector('.weeklyBtn');
  const resultBody = container.querySelector('.resultBody');
  const downloadBtn = container.querySelector('.downloadBtn');
  let grouping = 'daily';
  let currentRanked = []; // [{Agent, "Files Done"}, ...] - kept in sync for the download button

  function currentView() { return grouping === 'weekly' ? result.weekly : result.daily; }
  function populatePeriods() {
    const view = currentView();
    periodFilter.innerHTML = '<option value="__all__">All periods</option>' +
      view.periods.map(p => `<option value="${p}">${p}</option>`).join('');
    periodFilter.value = '__all__';
  }
  function renderTable() {
    const view = currentView();
    const selected = periodFilter.value;
    const relevant = selected === '__all__' ? view.data : view.data.filter(r => r.period === selected);
    const totals = {};
    relevant.forEach(r => { totals[r.agent] = (totals[r.agent] || 0) + r.files_done; });
    const ranked = Object.entries(totals).sort((a, b) => b[1] - a[1]);
    const grandTotal = ranked.reduce((sum, [, count]) => sum + count, 0);
    currentRanked = ranked.map(([agent, count]) => ({ Agent: agent, "Files Done": count }));
    if (!ranked.length) {
      resultBody.innerHTML = '<tr><td colspan="2" style="color:#94a3b8;">No files disbursed in this period.</td></tr>';
      return;
    }
    resultBody.innerHTML = ranked.map(([agent, count], i) => `<tr><td>${rankBadge(i)}${agent}</td><td>${count}</td></tr>`).join('')
      + `<tr><td>TOTAL</td><td>${grandTotal}</td></tr>`;
  }
  dailyBtn.addEventListener('click', () => { grouping='daily'; dailyBtn.classList.add('active'); weeklyBtn.classList.remove('active'); populatePeriods(); renderTable(); });
  weeklyBtn.addEventListener('click', () => { grouping='weekly'; weeklyBtn.classList.add('active'); dailyBtn.classList.remove('active'); populatePeriods(); renderTable(); });
  periodFilter.addEventListener('change', renderTable);
  downloadBtn.addEventListener('click', () => {
    if (!currentRanked.length) { alert('No data to download.'); return; }
    const periodLabel = periodFilter.value === '__all__' ? 'all_periods' : periodFilter.value;
    downloadAsExcel(
      ['Agent', 'Files Done'],
      currentRanked,
      `agent_performance_${grouping}_${safeFilenamePart(periodLabel)}.xlsx`
    );
  });
  populatePeriods();
  renderTable();
}

function renderSavedResult(process) {
  const result = SAVED_RESULTS[process];
  if (!result) { savedArea.innerHTML = '<div class="empty-msg">No saved result for this process.</div>'; return; }
  renderResultTable(savedArea, result);
}

// ---------------------------------------------------------------------
// Client-side upload + analyze tool (SheetJS, runs in-browser only).
// ---------------------------------------------------------------------
const dropZone = document.getElementById('dropZone');
const fileInput = document.getElementById('fileInput');
const dropText = document.getElementById('dropText');
const statusEl = document.getElementById('status');
const sheetArea = document.getElementById('sheetArea');
const configArea = document.getElementById('configArea');
const localResultArea = document.getElementById('localResultArea');

let currentWorkbook = null;
let currentRows = null;

['dragover', 'dragenter'].forEach(evt => dropZone.addEventListener(evt, e => { e.preventDefault(); dropZone.classList.add('dragover'); }));
['dragleave', 'drop'].forEach(evt => dropZone.addEventListener(evt, e => { e.preventDefault(); dropZone.classList.remove('dragover'); }));
dropZone.addEventListener('drop', e => { if (e.dataTransfer.files.length) handleFile(e.dataTransfer.files[0]); });
fileInput.addEventListener('change', () => { if (fileInput.files.length) handleFile(fileInput.files[0]); });

async function handleFile(file) {
  sheetArea.style.display = 'none';
  configArea.style.display = 'none';
  localResultArea.innerHTML = '';
  dropText.textContent = 'Reading ' + file.name + '...';
  statusEl.innerHTML = '<div>Reading file...</div>';
  statusEl.style.display = 'block';
  try {
    currentWorkbook = await apReadWorkbook(file);
    dropText.innerHTML = 'Loaded <span class="filename">' + file.name + '</span> - drop another file to replace it';
    statusEl.style.display = 'none';

    if (currentWorkbook.SheetNames.length > 1) {
      sheetArea.innerHTML = `
        <div class="card config-card">
          <div class="filters">
            <div class="field"><label for="sheetSelect">Sheet</label>
              <select id="sheetSelect">${currentWorkbook.SheetNames.map(s => `<option value="${s}">${s}</option>`).join('')}</select>
            </div>
            <button class="primary" id="sheetGo">Use this sheet</button>
          </div>
        </div>`;
      sheetArea.style.display = 'block';
      document.getElementById('sheetGo').addEventListener('click', () => runInspect(document.getElementById('sheetSelect').value));
    } else {
      runInspect(currentWorkbook.SheetNames[0]);
    }
  } catch (e) {
    dropText.textContent = 'Drag a file here, or';
    renderEmptyState(statusEl, e.message, true);
  }
}

function runInspect(sheetName) {
  try {
    currentRows = apSheetToRows(currentWorkbook, sheetName);
    const info = apInspect(currentRows);
    renderConfig(info);
  } catch (e) {
    renderEmptyState(statusEl, e.message, true);
    statusEl.style.display = 'block';
  }
}

function renderConfig(info) {
  configArea.innerHTML = `
    <div class="card config-card">
      <div class="filters">
        <div class="field"><label for="agentColumnSelect">Agent Column</label>
          <select id="agentColumnSelect">${info.columns.map(c => `<option value="${c}" ${c === info.suggested_agent_column ? 'selected' : ''}>${c}</option>`).join('')}</select>
        </div>
        <div class="field"><label for="dateColumnSelect">Date Column</label>
          <select id="dateColumnSelect">${info.date_columns.map(c => `<option value="${c}" ${c === info.suggested_date_column ? 'selected' : ''}>${c}</option>`).join('')}</select>
          <div class="hint">${info.date_columns.length ? `Detected ${info.date_columns.length} date-like column(s).` : 'No date-like column auto-detected - pick manually.'}</div>
        </div>
        <button class="primary" id="analyzeBtn">Analyze</button>
      </div>
      <div class="hint" style="margin-top:10px;">Both daily and weekly views are calculated - switch freely on the results below.</div>
    </div>`;
  configArea.style.display = 'block';

  document.getElementById('analyzeBtn').addEventListener('click', () => {
    const btn = document.getElementById('analyzeBtn');
    btn.disabled = true; btn.textContent = 'Analyzing...';
    try {
      const agentCol = document.getElementById('agentColumnSelect').value;
      const dateCol = document.getElementById('dateColumnSelect').value;
      const result = apAnalyzeBoth(currentRows, agentCol, dateCol);
      result.uploaded_by = 'you (local only)';
      result.uploaded_at = new Date().toISOString();
      renderResultTable(localResultArea, result);
    } catch (e) {
      renderEmptyState(statusEl, e.message, true);
      statusEl.style.display = 'block';
    } finally {
      btn.disabled = false; btn.textContent = 'Analyze';
    }
  });
}
</script>
"""
