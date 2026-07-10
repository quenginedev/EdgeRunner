"""Stdlib local web UI — chart + P&L panel (A-12, A-13)."""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from edgerunner.ui.state import SessionState

log = logging.getLogger(__name__)

_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>EdgeRunner</title>
<script src="https://unpkg.com/lightweight-charts@4.2.0/dist/lightweight-charts.standalone.production.js"></script>
<style>
  * { box-sizing: border-box; margin: 0; }
  body { font-family: system-ui, sans-serif; background: #0d1117; color: #e6edf3; }
  header { padding: 12px 16px; border-bottom: 1px solid #30363d; display: flex; gap: 24px; flex-wrap: wrap; }
  .stat { font-size: 13px; }
  .stat b { color: #58a6ff; }
  #chart { height: 420px; width: 100%; }
  #status { padding: 8px 16px; font-size: 12px; color: #8b949e; }
</style>
</head>
<body>
<header>
  <div class="stat">Equity <b id="equity">—</b></div>
  <div class="stat">Session P&L <b id="pnl">—</b></div>
  <div class="stat">Risk <b id="risk">—</b></div>
  <div class="stat">Spread <b id="spread">—</b></div>
  <div class="stat">Gate <b id="gate">—</b></div>
  <div class="stat">Position <b id="pos">—</b></div>
</header>
<div id="chart"></div>
<div id="status">connecting…</div>
<script>
const chartEl = document.getElementById('chart');
const chart = LightweightCharts.createChart(chartEl, {
  layout: { background: { color: '#0d1117' }, textColor: '#8b949e' },
  grid: { vertLines: { color: '#21262d' }, horzLines: { color: '#21262d' } },
  timeScale: { timeVisible: true, secondsVisible: false },
});
const candles = chart.addCandlestickSeries({
  upColor: '#3fb950', downColor: '#f85149', borderVisible: false,
  wickUpColor: '#3fb950', wickDownColor: '#f85149',
});
const levelLines = [];
const markers = [];

function clearLevels() {
  levelLines.forEach(l => chart.removeSeries(l));
  levelLines.length = 0;
}

function setLevels(lv) {
  clearLevels();
  if (!lv) return;
  for (const [price, color] of [
    [lv.session_high, '#d29922'], [lv.session_low, '#d29922'],
    [lv.range_high, '#a371f7'], [lv.range_low, '#a371f7'],
  ]) {
    const s = chart.addLineSeries({ color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
    s.setData([{ time: lv.bar_time, value: price }, { time: lv.bar_time + 3600, value: price }]);
    levelLines.push(s);
  }
}

function buildMarkers(data) {
  const out = [];
  for (const sig of data.signals || []) {
    out.push({
      time: sig.time,
      position: sig.direction === 'long' ? 'belowBar' : 'aboveBar',
      color: sig.direction === 'long' ? '#3fb950' : '#f85149',
      shape: sig.direction === 'long' ? 'arrowUp' : 'arrowDown',
      text: sig.direction,
    });
  }
  for (const tr of data.trades || []) {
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

async function tick() {
  try {
    const r = await fetch('/api/state');
    const d = await r.json();
    document.getElementById('equity').textContent = d.equity.toFixed(2);
    const pnl = d.session_pnl;
    const pel = document.getElementById('pnl');
    pel.textContent = (pnl >= 0 ? '+' : '') + pnl.toFixed(2);
    pel.style.color = pnl >= 0 ? '#3fb950' : '#f85149';
    document.getElementById('risk').textContent = d.risk_pct.toFixed(2) + '%';
    document.getElementById('spread').textContent = d.spread_pips.toFixed(2) + ' (' + d.spread_source + ')';
    document.getElementById('gate').textContent = d.gate_open ? 'open' : 'closed';
    document.getElementById('gate').style.color = d.gate_open ? '#3fb950' : '#f85149';
    const p = d.position;
    document.getElementById('pos').textContent = p
      ? p.direction + ' @ ' + p.entry_price.toFixed(5) : 'flat';
    candles.setData((d.bars || []).map(b => ({
      time: b.time, open: b.open, high: b.high, low: b.low, close: b.close,
    })));
    setLevels(d.levels);
    candles.setMarkers(buildMarkers(d));
    document.getElementById('status').textContent =
      'ingress=' + d.ingress_state + ' | log=' + (d.session_dir || '—');
  } catch (e) {
    document.getElementById('status').textContent = 'poll error: ' + e;
  }
}
setInterval(tick, 1000);
tick();
</script>
</body>
</html>
"""


def start_ui(state: SessionState, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    snap = state

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            log.debug(fmt, *args)

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                body = _PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/state":
                body = json.dumps(snap.to_json()).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_error(404)

    srv = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log.info("ui http://%s:%d", host, port)
    return srv
