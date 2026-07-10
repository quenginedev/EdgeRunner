"""Stdlib dashboard HTTP — read-only session APIs (E2-A-01, E2-A-04, E2-A-14)."""

from __future__ import annotations

import json
import logging
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from edgerunner.dashboard.analytics import aggregate, enrich_session
from edgerunner.dashboard.index import load_session, scan_sessions

log = logging.getLogger(__name__)
_SESSION_ID = re.compile(r"^[A-Za-z0-9._-]+$")

_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>EdgeRunner Dashboard</title>
<script src="https://unpkg.com/lightweight-charts@4.2.0/dist/lightweight-charts.standalone.production.js"></script>
<style>
  * { box-sizing: border-box; margin: 0; }
  body { font-family: system-ui, sans-serif; background: #0d1117; color: #e6edf3; padding: 16px; }
  h1 { font-size: 18px; margin-bottom: 12px; }
  h2 { font-size: 14px; color: #8b949e; margin: 16px 0 8px; font-weight: 600; }
  .toolbar { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin-bottom: 16px; font-size: 13px; }
  .toolbar label { display: flex; gap: 6px; align-items: center; color: #8b949e; }
  .toolbar input, .toolbar select { background: #161b22; border: 1px solid #30363d; color: #e6edf3; padding: 6px 8px; border-radius: 4px; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: 8px; margin-bottom: 16px; }
  .kpi { background: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: 10px; }
  .kpi .lbl { font-size: 11px; color: #8b949e; }
  .kpi .val { font-size: 16px; margin-top: 4px; color: #58a6ff; }
  #eq-chart { height: 280px; width: 100%; margin-bottom: 8px; border: 1px solid #30363d; border-radius: 6px; }
  .overlays { display: flex; flex-wrap: wrap; gap: 8px; font-size: 12px; margin-bottom: 16px; }
  .overlays label { display: flex; gap: 4px; align-items: center; cursor: pointer; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; margin-bottom: 16px; }
  th, td { text-align: left; padding: 8px; border-bottom: 1px solid #30363d; }
  th { color: #8b949e; }
  a { color: #58a6ff; text-decoration: none; }
  a:hover { text-decoration: underline; }
  .warn { color: #d29922; font-size: 12px; }
  #detail-eq-chart, #detail-price-chart { height: 240px; width: 100%; margin-bottom: 8px; border: 1px solid #30363d; border-radius: 6px; }
  .limited { padding: 24px; text-align: center; color: #8b949e; background: #161b22; border: 1px dashed #30363d; border-radius: 6px; margin-bottom: 16px; }
  th.sortable { cursor: pointer; user-select: none; }
  th.sortable:hover { color: #e6edf3; }
  .back { font-size: 13px; margin-bottom: 12px; display: inline-block; }
  #status { font-size: 12px; color: #8b949e; margin-bottom: 12px; }
</style>
</head>
<body>
<div id="main-view">
<h1>Trade analytics</h1>
<div class="toolbar">
  <label>From <input type="date" id="f-from"/></label>
  <label>To <input type="date" id="f-to"/></label>
  <label>Sort
    <select id="f-sort">
      <option value="date-desc">Date ↓</option>
      <option value="date-asc">Date ↑</option>
      <option value="pnl-desc">P&amp;L ↓</option>
      <option value="pnl-asc">P&amp;L ↑</option>
    </select>
  </label>
  <button id="f-apply" style="background:#238636;border:none;color:#fff;padding:6px 12px;border-radius:4px;cursor:pointer">Apply</button>
</div>
<div class="kpis" id="kpis"></div>
<h2>Equity</h2>
<div id="eq-chart"></div>
<div class="overlays" id="overlays"></div>
<h2>Sessions</h2>
<div id="status">loading…</div>
<table>
  <thead><tr>
    <th>Session</th><th>Start</th><th>Trades</th><th>Net P&amp;L</th><th>Data</th><th></th>
  </tr></thead>
  <tbody id="rows"></tbody>
</table>
</div>
<div id="detail-view" style="display:none">
  <a class="back" href="/">← All sessions</a>
  <h1 id="detail-title">Session</h1>
  <div id="detail-status" style="font-size:12px;color:#8b949e;margin-bottom:12px"></div>
  <div class="kpis" id="detail-kpis"></div>
  <h2>Equity</h2>
  <div id="detail-eq-chart"></div>
  <h2>Price</h2>
  <div id="detail-price-wrap">
    <div id="detail-price-chart"></div>
    <div id="detail-price-limited" class="limited" style="display:none">No bar snapshots — price chart unavailable (legacy session).</div>
  </div>
  <h2>Trades</h2>
  <div class="toolbar">
    <label>From <input type="date" id="t-from"/></label>
    <label>To <input type="date" id="t-to"/></label>
    <label>Sort
      <select id="t-sort">
        <option value="entry-desc">Entry ↓</option>
        <option value="entry-asc">Entry ↑</option>
        <option value="exit-desc">Exit ↓</option>
        <option value="exit-asc">Exit ↑</option>
        <option value="pnl-desc">P&amp;L ↓</option>
        <option value="pnl-asc">P&amp;L ↑</option>
      </select>
    </label>
    <button id="t-apply" style="background:#238636;border:none;color:#fff;padding:6px 12px;border-radius:4px;cursor:pointer">Apply</button>
  </div>
  <table>
    <thead><tr>
      <th>Dir</th><th>Entry</th><th>Exit</th><th>Lots</th>
      <th>Gross</th><th>Net</th><th>Reason</th><th>State</th>
    </tr></thead>
    <tbody id="trade-rows"></tbody>
  </table>
</div>
<script>
const KPI_LABELS = [
  ['total_trades','Trades'], ['win_rate','Win %'], ['net_pnl','Net P&L'],
  ['avg_win','Avg win'], ['avg_loss','Avg loss'], ['profit_factor','Profit factor'],
  ['max_drawdown','Max DD'], ['avg_hold_time_sec','Avg hold (s)'],
];
const chartEl = document.getElementById('eq-chart');
const chart = LightweightCharts.createChart(chartEl, {
  layout: { background: { color: '#0d1117' }, textColor: '#8b949e' },
  grid: { vertLines: { color: '#21262d' }, horzLines: { color: '#21262d' } },
  timeScale: { timeVisible: true, secondsVisible: false },
});
const cumSeries = chart.addLineSeries({ color: '#58a6ff', lineWidth: 2, title: 'Cumulative' });
const overlaySeries = {};
const OVERLAY_COLORS = ['#3fb950','#f85149','#d29922','#a371f7','#79c0ff','#ffa657'];

function fmtTs(ts) {
  if (!ts) return '—';
  return new Date(ts * 1000).toISOString().slice(0, 19).replace('T', ' ');
}
function flags(s) {
  const f = [];
  if (s.has_trades) f.push('trades');
  if (s.has_equity) f.push('equity');
  if (s.has_snapshots) f.push('snapshots');
  return f.join(', ') || '—';
}
function fmtVal(key, v) {
  if (v == null) return '—';
  if (key === 'win_rate') return v.toFixed(1) + '%';
  if (typeof v === 'number') return v.toFixed(2);
  return String(v);
}
function dateToTs(id, endOfDay) {
  const el = document.getElementById(id);
  if (!el.value) return '';
  const d = new Date(el.value + 'T00:00:00');
  let ts = Math.floor(d.getTime() / 1000);
  if (endOfDay) ts += 86399;
  return ts;
}
function queryParams() {
  const sortVal = document.getElementById('f-sort').value.split('-');
  const p = new URLSearchParams();
  const from = dateToTs('f-from', false);
  const to = dateToTs('f-to', true);
  if (from) p.set('from', from);
  if (to) p.set('to', to);
  p.set('sort', sortVal[0]);
  p.set('order', sortVal[1]);
  return p;
}
function renderKpis(kpis) {
  const el = document.getElementById('kpis');
  el.innerHTML = KPI_LABELS.map(([k, lbl]) =>
    '<div class="kpi"><div class="lbl">' + lbl + '</div><div class="val">' + fmtVal(k, kpis[k]) + '</div></div>'
  ).join('');
}
function clearOverlays() {
  Object.keys(overlaySeries).forEach(id => {
    chart.removeSeries(overlaySeries[id]);
    delete overlaySeries[id];
  });
}
function savedOverlayState() {
  const s = {};
  document.querySelectorAll('#overlays input[type=checkbox]').forEach(inp => {
    s[inp.dataset.sid] = inp.checked;
  });
  return s;
}
function renderEquity(equity, overlayState) {
  cumSeries.setData((equity.cumulative || []).map(p => ({ time: p.time, value: p.value })));
  clearOverlays();
  const box = document.getElementById('overlays');
  box.innerHTML = '';
  const sessions = equity.sessions || {};
  let i = 0;
  for (const [sid, pts] of Object.entries(sessions)) {
    const color = OVERLAY_COLORS[i++ % OVERLAY_COLORS.length];
    const cb = document.createElement('label');
    const inp = document.createElement('input');
    inp.type = 'checkbox';
    inp.dataset.sid = sid;
    cb.appendChild(inp);
    cb.appendChild(document.createTextNode(sid));
    cb.style.color = color;
    inp.addEventListener('change', () => toggleOverlay(sid, pts, color, inp.checked));
    box.appendChild(cb);
    if (overlayState && overlayState[sid]) {
      inp.checked = true;
      toggleOverlay(sid, pts, color, true);
    }
  }
}
function toggleOverlay(sid, pts, color, on) {
  if (!on) {
    if (overlaySeries[sid]) { chart.removeSeries(overlaySeries[sid]); delete overlaySeries[sid]; }
    return;
  }
  const s = chart.addLineSeries({ color, lineWidth: 1, title: sid });
  s.setData(pts.map(p => ({ time: p.time, value: p.value })));
  overlaySeries[sid] = s;
}
async function refreshAnalytics() {
  const overlayState = savedOverlayState();
  const r = await fetch('/api/analytics?' + queryParams());
  const d = await r.json();
  renderKpis(d.kpis);
  renderEquity(d.equity, overlayState);
  const tbody = document.getElementById('rows');
  tbody.innerHTML = '';
  for (const s of d.sessions) {
    const tr = document.createElement('tr');
    const warn = (s.warnings || []).length ? '<div class="warn">' + s.warnings.length + ' warn</div>' : '';
    const live = s.live ? ' <span style="color:#3fb950">● live</span>' : '';
    tr.innerHTML = '<td>' + s.session_id + live + warn + '</td>'
      + '<td>' + fmtTs(s.start_ts) + '</td>'
      + '<td>' + (s.trade_count ?? '—') + '</td>'
      + '<td>' + (s.net_pnl != null ? s.net_pnl.toFixed(2) : '—') + '</td>'
      + '<td>' + flags(s) + '</td>'
      + '<td><a href="/?id=' + encodeURIComponent(s.session_id) + '">view</a></td>';
    tbody.appendChild(tr);
  }
  const liveN = d.sessions.filter(s => s.live).length;
  document.getElementById('status').textContent =
    d.sessions.length + ' sessions (filtered)' + (liveN ? ' · ' + liveN + ' live' : '') + ' · poll 1s';
}
async function refreshDetail(id) {
  const r = await fetch('/api/sessions/' + encodeURIComponent(id));
  if (!r.ok) {
    document.getElementById('main-view').style.display = 'none';
    document.getElementById('detail-view').style.display = 'block';
    document.getElementById('detail-title').textContent = 'Session not found';
    document.getElementById('detail-status').textContent = '';
    return;
  }
  detailData = await r.json();
  document.getElementById('main-view').style.display = 'none';
  document.getElementById('detail-view').style.display = 'block';
  document.getElementById('detail-title').textContent = 'Session ' + id;
  renderDetailKpis(detailData.kpis);
  renderDetailEquity(detailData.equity_series || []);
  renderDetailPrice(detailData);
  renderTradeTable();
  document.getElementById('detail-status').textContent =
    'poll 1s' + (detailData.live ? ' · live' : '');
}
document.getElementById('f-apply').addEventListener('click', refreshAnalytics);
document.getElementById('t-apply').addEventListener('click', renderTradeTable);
const params = new URLSearchParams(location.search);
const sid = params.get('id');
async function tick() {
  try {
    if (sid) await refreshDetail(sid);
    else await refreshAnalytics();
  } catch (e) {
    const el = document.getElementById(sid ? 'detail-status' : 'status');
    if (el) el.textContent = 'poll error: ' + e;
  }
}
setInterval(tick, 1000);
tick();

let detailData = null;
let detailEqChart = null;
let detailEqSeries = null;
let detailPriceChart = null;
let detailCandles = null;
const detailLevelLines = [];

function renderDetailKpis(kpis) {
  const el = document.getElementById('detail-kpis');
  el.innerHTML = KPI_LABELS.map(([k, lbl]) =>
    '<div class="kpi"><div class="lbl">' + lbl + '</div><div class="val">' + fmtVal(k, kpis[k]) + '</div></div>'
  ).join('');
}

function ensureDetailEqChart() {
  if (detailEqChart) return;
  const el = document.getElementById('detail-eq-chart');
  detailEqChart = LightweightCharts.createChart(el, {
    layout: { background: { color: '#0d1117' }, textColor: '#8b949e' },
    grid: { vertLines: { color: '#21262d' }, horzLines: { color: '#21262d' } },
    timeScale: { timeVisible: true, secondsVisible: false },
  });
  detailEqSeries = detailEqChart.addLineSeries({ color: '#58a6ff', lineWidth: 2, title: 'Equity' });
}

function renderDetailEquity(series) {
  ensureDetailEqChart();
  detailEqSeries.setData(series.map(p => ({ time: p.time, value: p.value })));
}

function clearDetailLevels() {
  detailLevelLines.forEach(l => detailPriceChart.removeSeries(l));
  detailLevelLines.length = 0;
}

function setDetailLevels(lv) {
  clearDetailLevels();
  if (!lv || !detailPriceChart) return;
  for (const [price, color] of [
    [lv.session_high, '#d29922'], [lv.session_low, '#d29922'],
    [lv.range_high, '#a371f7'], [lv.range_low, '#a371f7'],
  ]) {
    const s = detailPriceChart.addLineSeries({ color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
    s.setData([{ time: lv.bar_time, value: price }, { time: lv.bar_time + 3600, value: price }]);
    detailLevelLines.push(s);
  }
}

function buildDetailMarkers(data) {
  const out = [];
  for (const sig of (data.snapshots && data.snapshots.signals) || []) {
    out.push({
      time: sig.time,
      position: sig.direction === 'long' ? 'belowBar' : 'aboveBar',
      color: sig.direction === 'long' ? '#3fb950' : '#f85149',
      shape: sig.direction === 'long' ? 'arrowUp' : 'arrowDown',
      text: sig.direction,
    });
  }
  for (const tr of data.round_trips || []) {
    if (tr.entry_time) {
      out.push({
        time: tr.entry_time,
        position: tr.direction === 'long' ? 'belowBar' : 'aboveBar',
        color: '#79c0ff',
        shape: 'circle',
        text: 'in',
      });
    }
    if (tr.exit_time) {
      out.push({
        time: tr.exit_time,
        position: 'inBar',
        color: '#58a6ff',
        shape: 'circle',
        text: tr.net_pnl != null ? tr.net_pnl.toFixed(2) : 'x',
      });
    }
  }
  return out.sort((a, b) => a.time - b.time);
}

function ensureDetailPriceChart() {
  if (detailPriceChart) return;
  const el = document.getElementById('detail-price-chart');
  detailPriceChart = LightweightCharts.createChart(el, {
    layout: { background: { color: '#0d1117' }, textColor: '#8b949e' },
    grid: { vertLines: { color: '#21262d' }, horzLines: { color: '#21262d' } },
    timeScale: { timeVisible: true, secondsVisible: false },
  });
  detailCandles = detailPriceChart.addCandlestickSeries({
    upColor: '#3fb950', downColor: '#f85149', borderVisible: false,
    wickUpColor: '#3fb950', wickDownColor: '#f85149',
  });
}

function renderDetailPrice(data) {
  const limited = document.getElementById('detail-price-limited');
  const chartEl = document.getElementById('detail-price-chart');
  if (data.chart_mode !== 'full') {
    chartEl.style.display = 'none';
    limited.style.display = 'block';
    return;
  }
  chartEl.style.display = 'block';
  limited.style.display = 'none';
  ensureDetailPriceChart();
  const bars = (data.snapshots && data.snapshots.bars) || [];
  const deduped = {};
  for (const b of bars) deduped[b.time] = b;
  const candleData = Object.values(deduped).sort((a, b) => a.time - b.time).map(b => ({
    time: b.time, open: b.open, high: b.high, low: b.low, close: b.close,
  }));
  detailCandles.setData(candleData);
  const levels = (data.snapshots && data.snapshots.levels) || [];
  const latest = levels.length ? levels[levels.length - 1] : null;
  setDetailLevels(latest);
  detailCandles.setMarkers(buildDetailMarkers(data));
}

function tradeDateTs(id, endOfDay) {
  const el = document.getElementById(id);
  if (!el.value) return null;
  const d = new Date(el.value + 'T00:00:00');
  let ts = Math.floor(d.getTime() / 1000);
  if (endOfDay) ts += 86399;
  return ts;
}

function filterTrades(rows) {
  const from = tradeDateTs('t-from', false);
  const to = tradeDateTs('t-to', true);
  return rows.filter(t => {
    const et = t.entry_time;
    if (et == null) return false;
    if (from != null && et < from) return false;
    if (to != null && et > to) return false;
    return true;
  });
}

function sortTrades(rows) {
  const [key, order] = document.getElementById('t-sort').value.split('-');
  const rev = order === 'desc' ? -1 : 1;
  return [...rows].sort((a, b) => {
    let av, bv;
    if (key === 'pnl') {
      av = a.net_pnl != null ? a.net_pnl : (a.open ? -Infinity : 0);
      bv = b.net_pnl != null ? b.net_pnl : (b.open ? -Infinity : 0);
    } else if (key === 'exit') {
      av = a.exit_time || 0;
      bv = b.exit_time || 0;
    } else {
      av = a.entry_time || 0;
      bv = b.entry_time || 0;
    }
    return av === bv ? 0 : (av < bv ? -1 : 1) * rev;
  });
}

function renderTradeTable() {
  if (!detailData) return;
  const rows = sortTrades(filterTrades(detailData.round_trips || []));
  const tbody = document.getElementById('trade-rows');
  tbody.innerHTML = rows.map(t => {
    const state = t.open ? 'open' : 'closed';
    const entry = fmtTs(t.entry_time) + (t.entry_price != null ? ' @ ' + t.entry_price.toFixed(5) : '');
    const exit = t.exit_time
      ? fmtTs(t.exit_time) + (t.exit_price != null ? ' @ ' + t.exit_price.toFixed(5) : '')
      : '—';
    return '<tr>'
      + '<td>' + (t.direction || '—') + '</td>'
      + '<td>' + entry + '</td>'
      + '<td>' + exit + '</td>'
      + '<td>' + (t.lots != null ? t.lots : '—') + '</td>'
      + '<td>' + (t.gross_pnl != null ? t.gross_pnl.toFixed(2) : '—') + '</td>'
      + '<td>' + (t.net_pnl != null ? t.net_pnl.toFixed(2) : '—') + '</td>'
      + '<td>' + (t.exit_reason || '—') + '</td>'
      + '<td>' + state + '</td>'
      + '</tr>';
  }).join('');
}
</script>
</body>
</html>
"""


def _int_qs(qs: dict, key: str) -> int | None:
    vals = qs.get(key)
    if not vals or not vals[0]:
        return None
    try:
        return int(vals[0])
    except ValueError:
        return None


def start_dashboard(
    logs_root: Path,
    host: str = "127.0.0.1",
    port: int = 8766,
) -> ThreadingHTTPServer:
    root = logs_root.resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            log.debug(fmt, *args)

        def _json(self, code: int, payload: object) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path in ("/", "/index.html"):
                body = _PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/api/analytics":
                sort_key = (qs.get("sort") or ["date"])[0]
                order = (qs.get("order") or ["desc"])[0]
                if sort_key not in ("date", "pnl"):
                    sort_key = "date"
                if order not in ("asc", "desc"):
                    order = "desc"
                payload = aggregate(
                    root,
                    from_ts=_int_qs(qs, "from"),
                    to_ts=_int_qs(qs, "to"),
                    sort_key=sort_key,
                    order=order,
                )
                self._json(200, payload)
                return
            if path == "/api/sessions":
                sort_key = (qs.get("sort") or ["date"])[0]
                order = (qs.get("order") or ["desc"])[0]
                payload = aggregate(
                    root,
                    from_ts=_int_qs(qs, "from"),
                    to_ts=_int_qs(qs, "to"),
                    sort_key=sort_key if sort_key in ("date", "pnl") else "date",
                    order=order if order in ("asc", "desc") else "desc",
                )
                self._json(200, {"sessions": payload["sessions"]})
                return
            if path.startswith("/api/sessions/"):
                sid = unquote(path.split("/api/sessions/", 1)[1].strip("/"))
                if not sid or not _SESSION_ID.fullmatch(sid):
                    self.send_error(400)
                    return
                detail = load_session(sid, root)
                if detail is None:
                    self.send_error(404)
                    return
                self._json(200, enrich_session(detail))
                return
            self.send_error(404)

    srv = ThreadingHTTPServer((host, port), Handler)
    log.info("dashboard http://%s:%d logs=%s", host, port, root)
    return srv
