"""
grid_bot/web/__init__.py — повний рендер сторінки Grid Bot.

v1.08:
- картка бота показує trade_id (унікальний id) замість cycle_id
- у верхній панелі «Цикл:» — trade_id
- активний бот: header з trade_id
- історія: колонка «Trade ID» (замість «Цикл»)
- решта: маркери OPEN/SAFETY/CLOSE на canvas, кнопка 🔵 Маркери,
  fullscreen, тултіп UTC, P1 і Live лінії прибрані
"""

from grid_bot.web.account_bar import render_block_account
from grid_bot.web.settings_panel import render_block_sidebar
from grid_bot.web.bots_panel import render_block_bots
from grid_bot.web.chart_panel import render_block_chart
from grid_bot.web.history_panel import render_block_history
from grid_bot.web.logs_panel import render_block_logs


def render_grid_bot_page(state: dict) -> str:
    account_html = render_block_account(state)
    sidebar_html = render_block_sidebar(state)
    bots_html = render_block_bots(state)
    chart_html = render_block_chart(state)
    history_html = render_block_history(state)
    logs_html = render_block_logs(state)

    template = r"""<!DOCTYPE html>
<html lang="uk">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Grid Bot</title>
<script src="https://unpkg.com/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"></script>
<style>
  * { box-sizing: border-box; }
  body { background: #0f131a; color: #e1e3ea; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 10px; }
  .page { max-width: 1600px; margin: 0 auto; display: flex; flex-direction: column; gap: 12px; }
  .card { background: #181c27; border: 1px solid #262b38; border-radius: 10px; padding: 12px; }
  h2 { font-size: 13px; margin: 0 0 10px 0; color: #8c93a3; text-transform: uppercase; letter-spacing: 0.5px; }
  input[type="number"], input[type="text"], select { background: #0f131a; border: 1px solid #323846; color: #fff; padding: 6px 8px; border-radius: 6px; font-size: 12px; }
  button { border: none; border-radius: 6px; padding: 7px 11px; font-size: 12px; font-weight: 600; cursor: pointer; color: #fff; }
  button:hover { opacity: 0.9; }
  .btn-blue { background: #2962ff; }
  .btn-green { background: #089981; }
  .btn-red { background: #f23645; }
  .btn-gray { background: #2c313f; }
  .rule-row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 7px; font-size: 12px; }
  .rule-row input { width: 100px; }
  .chk-row { display: flex; align-items: center; gap: 8px; margin-bottom: 7px; font-size: 12px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th, td { text-align: left; padding: 7px 8px; border-bottom: 1px solid #262b38; }
  th { color: #8c93a3; font-weight: 600; }
  .log-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
  .log-actions { display: flex; gap: 6px; flex-wrap: wrap; }
  .log-btn { padding: 5px 9px; font-size: 11px; }
  .log-box { background: #0f131a; border: 1px solid #262b38; border-radius: 8px; padding: 9px; height: 200px; overflow-y: auto; font-family: monospace; font-size: 11.5px; line-height: 1.55; word-break: break-word; overflow-wrap: anywhere; white-space: pre-wrap; }
  .log-box.expanded { height: 70vh; }
  .log-textarea { width: 100%; min-height: 220px; background: #0f131a; color: #e1e3ea; border: 1px solid #323846; border-radius: 8px; padding: 9px; font-family: monospace; font-size: 11.5px; line-height: 1.55; margin-top: 8px; resize: vertical; white-space: pre-wrap; word-break: break-word; }
  .log-copy-status { font-size: 11px; color: #8c93a3; margin-top: 6px; min-height: 14px; }
  .chart-frame { position: relative; width: 100%; height: 400px; background: #0f131a; border: 1px solid #323846; border-radius: 8px; overflow: hidden; }
  #chart { position: absolute; left: 0; top: 0; width: 100%; height: 100%; }
  #chartOverlay { position: absolute; left: 0; top: 0; pointer-events: none; z-index: 5; }
  .legend { display: flex; flex-wrap: wrap; gap: 12px; font-size: 11px; color: #8c93a3; margin-top: 6px; }
  #chartTooltip {
    position: absolute;
    top: 8px;
    left: 8px;
    z-index: 30;
    display: none;
    background: rgba(15, 19, 26, 0.92);
    border: 1px solid #323846;
    border-radius: 6px;
    padding: 5px 8px;
    font-family: monospace;
    font-size: 11px;
    line-height: 1.45;
    color: #e1e3ea;
    pointer-events: none;
    white-space: nowrap;
  }
  .chart-card.fullscreen {
    position: fixed;
    inset: 0;
    z-index: 9999;
    border-radius: 0;
    background: #0f131a;
    display: flex;
    flex-direction: column;
    height: 100vh;
    width: 100vw;
    padding: 10px;
  }
  .chart-card.fullscreen .chart-frame {
    flex: 1 1 auto;
    height: auto !important;
    min-height: 0;
  }

  .bot-list { display: flex; flex-direction: column; gap: 6px; }
  .bot-item { background: #0f131a; border: 1px solid #262b38; border-radius: 8px; padding: 8px 10px; cursor: pointer; transition: all 0.15s; }
  .bot-item:hover { background: #1a1f2b; border-color: #323846; }
  .bot-item.bot-active { background: #1a2236; border-color: #2962ff; box-shadow: 0 0 0 1px #2962ff; }
  .bot-line { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .bot-line + .bot-line { margin-top: 5px; }
  .bot-key { font-size: 13px; font-weight: bold; color: #fff; }
  .bot-dir-long { color: #089981; font-weight: bold; }
  .bot-dir-short { color: #f23645; font-weight: bold; }
  .bot-status { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: bold; }
  .bot-st-running { background: rgba(8,153,129,0.22); color: #3ddbb6; border: 1px solid #089981; }
  .bot-st-wait { background: rgba(245,158,11,0.22); color: #fbbf24; border: 1px solid #f59e0b; }
  .bot-st-paused { background: rgba(140,147,163,0.22); color: #a8b0c2; border: 1px solid #5a6478; }
  .bot-st-idle { background: rgba(140,147,163,0.18); color: #8c93a3; border: 1px solid #5a6478; }
  .bot-meta { font-size: 11px; color: #8c93a3; }
  .bot-btns { display: flex; gap: 4px; }
  .bot-btn { padding: 4px 8px; font-size: 11px; min-width: 28px; }
  .bot-settings { font-size: 11px; color: #a8b0c2; margin-top: 5px; padding: 5px 7px; background: #131826; border: 1px solid #262b38; border-radius: 5px; line-height: 1.55; }
  .bot-settings b { color: #e1e3ea; font-weight: 600; }
  .trade-id { font-family: monospace; font-size: 11px; color: #7db4ff; }

  .stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 8px; }
  .stat-box { background: #0f131a; border: 1px solid #262b38; border-radius: 8px; padding: 9px; }
  .stat-lbl { font-size: 11px; color: #8c93a3; }
  .stat-val { font-size: 15px; font-weight: bold; color: #fff; margin-top: 3px; }

  @media (max-width: 900px) {
    .layout-main { grid-template-columns: 1fr !important; }
  }
</style>
</head>
<body>
<div class="page">
  <div id="jsErrorBanner" style="display:none; background:#3a1115; border:1px solid #f23645; color:#ffb3b9; padding:10px; border-radius:8px; font-family:monospace; font-size:12px; white-space:pre-wrap; word-break:break-word;"></div>
  __ACCOUNT__
  <div style="display:grid;grid-template-columns:320px 1fr;gap:12px;" class="layout-main">
    <div style="display:flex;flex-direction:column;gap:12px;">
      __SIDEBAR__
    </div>
    <div style="display:flex;flex-direction:column;gap:12px;">
      __BOTS__
      __CHART__
      __HISTORY__
      __LOGS__
    </div>
  </div>
</div>

<script>
const GRID_BASE = "/grid_bot";
let currentTf = "15";
let chart = null;
let candleSeries = null;
let priceLines = [];
let currentData = null;
let latestLogs = [];
window._gridLoading = false;
window._lastActiveKey = undefined;
window._chartKey = null;
window._showMarkers = true;
let overlayCanvas = null;
let resizeObserver = null;

function showBanner(msg) {
  const b = document.getElementById('jsErrorBanner');
  if (!b) return;
  b.style.display = 'block';
  b.innerText = String(msg || '');
}

window.addEventListener('error', function(ev) {
  showBanner('JS ERROR: ' + (ev.message || ev.error) + ' @ ' + (ev.filename || '') + ':' + (ev.lineno || ''));
});
window.addEventListener('unhandledrejection', function(ev) {
  const r = ev.reason;
  showBanner('JS PROMISE ERROR: ' + ((r && (r.stack || r.message)) || r));
});

async function apiFetch(path, opts) {
  let r;
  try {
    r = await fetch(path, opts);
  } catch (e) {
    showBanner('FETCH ERROR ' + path + ': ' + e);
    throw e;
  }
  const text = await r.text();
  if (!r.ok) {
    showBanner('API ' + path + ' -> HTTP ' + r.status + '\n' + text.slice(0, 1200));
    throw new Error('HTTP ' + r.status);
  }
  try {
    return JSON.parse(text);
  } catch (e) {
    showBanner('API ' + path + ' invalid JSON (HTTP ' + r.status + '):\n' + text.slice(0, 1200));
    throw e;
  }
}

function escapeHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function pad2(n) { return String(n).padStart(2, '0'); }

function logsToText(logs) {
  return (logs || []).map(l => {
    const t = l.time || '';
    const cat = l.category ? '[' + l.category + ']' : '';
    const key = l.key ? '[' + l.key + ']' : '';
    const text = l.text || '';
    return '[' + t + '] ' + cat + ' ' + key + ' ' + text;
  }).join('\n');
}

function renderLogs(logs) {
  latestLogs = logs || [];
  const box = document.getElementById('logBox');
  if (box) {
    box.innerHTML = latestLogs.map(l =>
      '<div><span style="color:#6c7588;">[' + escapeHtml(l.time || '') + ']</span> ' + escapeHtml(l.text || '') + '</div>'
    ).join('');
  }
  const ta = document.getElementById('logTextarea');
  if (ta && ta.style.display !== 'none') {
    ta.value = logsToText(latestLogs.slice().reverse());
  }
}

function setLogCopyStatus(msg, ok) {
  const st = document.getElementById('logCopyStatus');
  if (!st) return;
  st.innerText = msg || '';
  st.style.color = ok ? '#089981' : '#f23645';
  if (ok) {
    setTimeout(() => { st.innerText = ''; }, 4000);
  }
}

async function copyLogs() {
  const text = logsToText(latestLogs.slice().reverse());
  if (!text) {
    setLogCopyStatus('Журнал порожній', false);
    return;
  }
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      setLogCopyStatus('Логи скопійовано (' + text.length + ' симв.)', true);
      return;
    }
  } catch (e) {}

  try {
    const ta = document.getElementById('logTextarea');
    if (ta) {
      ta.style.display = 'block';
      ta.value = text;
      ta.focus();
      ta.select();
      ta.setSelectionRange(0, ta.value.length);
      const ok = document.execCommand('copy');
      if (ok) {
        setLogCopyStatus('Логи скопійовано', true);
        return;
      }
    }
  } catch (e) {}

  setLogCopyStatus('Автокопіювання недоступне — натисніть «Текстом» і виділіть вручну', false);
}

function toggleLogsText() {
  const ta = document.getElementById('logTextarea');
  if (!ta) return;
  const visible = ta.style.display !== 'none';
  if (visible) {
    ta.style.display = 'none';
  } else {
    ta.style.display = 'block';
    ta.value = logsToText(latestLogs.slice().reverse());
    ta.focus();
  }
}

function toggleLogsExpanded() {
  const box = document.getElementById('logBox');
  const btn = document.getElementById('logExpandBtn');
  if (!box) return;
  const expanded = box.classList.toggle('expanded');
  if (btn) btn.innerText = expanded ? '🔼 Згорнути' : '🔽 Розгорнути';
}

function selectTf(tf) {
  currentTf = tf;
  document.querySelectorAll('.tf-btn').forEach(b => {
    b.className = (b.dataset.tf === tf) ? 'tf-btn btn-blue' : 'tf-btn btn-gray';
  });
  window._chartKey = null;
  loadChart();
}

async function loadChart() {
  try {
    const data = await apiFetch(GRID_BASE + '/api/chart_data?tf=' + currentTf + '&limit=300');
    if (data.error) showBanner('chart_data error: ' + data.error + '\n' + (data.traceback || ''));
    currentData = data;
    drawChart(data);
  } catch (e) {}
}

function clearPriceLines() {
  if (!candleSeries) return;
  priceLines.forEach(pl => {
    try { candleSeries.removePriceLine(pl); } catch (e) {}
  });
  priceLines = [];
}

function toggleChartFullscreen() {
  const card = document.getElementById('chartCard');
  const btn = document.getElementById('chartFullscreenBtn');
  if (!card) return;
  const on = card.classList.toggle('fullscreen');
  if (btn) btn.innerText = on ? '🗗 Згорнути' : '⛶ Розгорнути';
  document.body.style.overflow = on ? 'hidden' : '';
  setTimeout(() => {
    if (chart) {
      chart.timeScale().applyOptions({ rightOffset: 3 });
      if (currentData) drawChart(currentData);
    }
  }, 80);
}

// ===== Overlay canvas для точних маркерів =====

function ensureOverlayCanvas() {
  if (!overlayCanvas) {
    overlayCanvas = document.getElementById('chartOverlay');
  }
  return overlayCanvas;
}

function setupOverlayResize() {
  const frame = document.getElementById('chartFrame');
  if (!frame || resizeObserver) return;
  try {
    resizeObserver = new ResizeObserver(() => {
      requestAnimationFrame(drawOverlayMarkers);
    });
    resizeObserver.observe(frame);
  } catch (e) {}
}

function timeToXPrecise(tsSec) {
  if (!chart || !candleSeries || !currentData) return null;
  const candles = currentData.candles || [];
  if (!candles.length) return null;
  const t = Number(tsSec);
  if (!t || isNaN(t) || t <= 0) return null;

  const times = candles.map(c => c.time);
  const first = times[0];
  const last = times[times.length - 1];
  if (t < first) return null;
  const avgStep = times.length > 1 ? (last - first) / (times.length - 1) : 60;
  if (t > last + avgStep * 2) return null;

  let lo = 0, hi = times.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (times[mid] <= t) lo = mid;
    else hi = mid - 1;
  }

  const x1 = chart.timeScale().timeToCoordinate(times[lo]);
  if (x1 === null || x1 === undefined) return null;

  if (lo === times.length - 1) {
    return x1;
  }

  const x2 = chart.timeScale().timeToCoordinate(times[lo + 1]);
  if (x2 === null || x2 === undefined) return null;

  const dt = times[lo + 1] - times[lo];
  const frac = dt > 0 ? (t - times[lo]) / dt : 0;
  return x1 + (x2 - x1) * frac;
}

function priceToYPrecise(price) {
  if (!candleSeries) return null;
  const p = Number(price);
  if (!p || isNaN(p)) return null;
  const y = candleSeries.priceToCoordinate(p);
  if (y === null || y === undefined) return null;
  return y;
}

function drawTriangleUp(ctx, cx, cy, r, fill, stroke) {
  ctx.beginPath();
  ctx.moveTo(cx, cy - r);
  ctx.lineTo(cx - r, cy + r * 0.7);
  ctx.lineTo(cx + r, cy + r * 0.7);
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill();
  if (stroke) {
    ctx.strokeStyle = stroke;
    ctx.lineWidth = 1;
    ctx.stroke();
  }
}

function drawTriangleDown(ctx, cx, cy, r, fill, stroke) {
  ctx.beginPath();
  ctx.moveTo(cx, cy + r);
  ctx.lineTo(cx - r, cy - r * 0.7);
  ctx.lineTo(cx + r, cy - r * 0.7);
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill();
  if (stroke) {
    ctx.strokeStyle = stroke;
    ctx.lineWidth = 1;
    ctx.stroke();
  }
}

function drawCircleWithText(ctx, cx, cy, r, fill, stroke, text, textColor) {
  ctx.beginPath();
  ctx.arc(cx, cy, r, 0, Math.PI * 2);
  ctx.fillStyle = fill;
  ctx.fill();
  if (stroke) {
    ctx.strokeStyle = stroke;
    ctx.lineWidth = 1;
    ctx.stroke();
  }
  if (text) {
    ctx.fillStyle = textColor || '#ffffff';
    ctx.font = 'bold ' + Math.round(r * 1.25) + 'px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, cx, cy + 1);
  }
}

function drawOverlayMarkers() {
  const canvas = ensureOverlayCanvas();
  if (!canvas || !chart || !candleSeries || !currentData) return;
  const frame = canvas.parentElement;
  if (!frame) return;

  const dpr = window.devicePixelRatio || 1;
  const W = frame.clientWidth;
  const H = frame.clientHeight;
  if (W < 10 || H < 10) return;

  canvas.width = Math.round(W * dpr);
  canvas.height = Math.round(H * dpr);
  canvas.style.width = W + 'px';
  canvas.style.height = H + 'px';

  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);

  if (!window._showMarkers) return;

  const markers = currentData.markers || [];
  markers.forEach(m => {
    if (!m || !m.ts || !m.price) return;
    const x = timeToXPrecise(m.ts);
    const y = priceToYPrecise(m.price);
    if (x === null || y === null) return;

    if (m.type === 'OPEN') {
      const r = 7;
      if ((m.direction || '').toUpperCase() === 'LONG') drawTriangleUp(ctx, x, y, r, '#3b82f6', '#ffffff');
      else drawTriangleDown(ctx, x, y, r, '#3b82f6', '#ffffff');
    } else if (m.type === 'SAFETY') {
      const r = 5;
      if ((m.direction || '').toUpperCase() === 'LONG') drawTriangleUp(ctx, x, y, r, '#f59e0b', null);
      else drawTriangleDown(ctx, x, y, r, '#f59e0b', null);
    } else if (m.type === 'CLOSE') {
      const r = 8;
      const reason = String(m.reason || '').toUpperCase();
      if (reason === 'TP') {
        drawCircleWithText(ctx, x, y, r, '#089981', '#ffffff', '$', '#ffffff');
      } else if (reason === 'SL') {
        drawCircleWithText(ctx, x, y, r, '#f23645', '#ffffff', '✕', '#ffffff');
      } else {
        drawCircleWithText(ctx, x, y, r, '#6c7588', '#ffffff', '?', '#ffffff');
      }
    }
  });
}

function toggleMarkers() {
  window._showMarkers = !window._showMarkers;
  try { localStorage.setItem('grid_show_markers', window._showMarkers ? '1' : '0'); } catch (e) {}
  updateMarkersBtn();
  drawOverlayMarkers();
}

function updateMarkersBtn() {
  const btn = document.getElementById('chartMarkersBtn');
  if (!btn) return;
  btn.innerText = window._showMarkers ? '🔵 Маркери' : '⚪ Маркери';
  btn.className = window._showMarkers ? 'btn-blue' : 'btn-gray';
}

function drawChart(data) {
  const candles = data.candles || [];
  const container = document.getElementById('chart');
  if (!chart) {
    chart = LightweightCharts.createChart(container, {
      autoSize: true,
      layout: { background: { type: "solid", color: "#0f131a" }, textColor: "#8c93a3" },
      grid: { vertLines: { color: "#1f2430" }, horzLines: { color: "#1f2430" } },
      timeScale: {
        visible: true,
        borderColor: "#323846",
        borderVisible: true,
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 3
      },
      rightPriceScale: { borderColor: "#323846", borderVisible: true, scaleMargins: { top: 0.06, bottom: 0.20 } },
      crosshair: { mode: 0 }
    });
    candleSeries = chart.addCandlestickSeries({
      upColor: "#089981", downColor: "#f23645", borderVisible: false, wickUpColor: "#089981", wickDownColor: "#f23645"
    });

    chart.subscribeCrosshairMove(param => {
      const tip = document.getElementById('chartTooltip');
      if (!tip) return;
      if (!param || !param.time || !param.point || !candleSeries) {
        tip.style.display = 'none';
        return;
      }
      const d = param.seriesData ? param.seriesData.get(candleSeries) : null;
      if (!d) {
        tip.style.display = 'none';
        return;
      }
      const dt = new Date(param.time * 1000);
      const timeStr =
        pad2(dt.getUTCDate()) + '.' + pad2(dt.getUTCMonth() + 1) +
        ' ' + pad2(dt.getUTCHours()) + ':' + pad2(dt.getUTCMinutes());
      tip.innerHTML =
        'Час (UTC): ' + escapeHtml(timeStr) +
        '<br>O: ' + Number(d.open).toFixed(4) +
        ' H: ' + Number(d.high).toFixed(4) +
        ' L: ' + Number(d.low).toFixed(4) +
        ' C: ' + Number(d.close).toFixed(4);
      tip.style.display = 'block';
    });

    chart.timeScale().subscribeVisibleLogicalRangeChange(() => {
      requestAnimationFrame(drawOverlayMarkers);
    });

    setupOverlayResize();
  }
  candleSeries.setData(candles);

  clearPriceLines();

  const c = data.cycle || {};
  const filledSet = new Set(c.filled_safety || []);
  const activeSet = new Set(c.active_safety_indices || []);
  const entryPrice = Number(c.entry_price || c.p1 || 0);
  const avgPrice = Number(c.avg_price || 0);
  const safetyLevels = c.safety_levels || [];

  const lines = [];

  // P1 лінія прибрана (її замінює маркер OPEN).

  if (avgPrice > 0 && Math.abs(avgPrice - entryPrice) > 1e-6) {
    lines.push({
      price: avgPrice,
      color: "#06b6d4",
      lineWidth: 2,
      lineStyle: 0,
      axisLabelVisible: true,
      title: "Avg"
    });
  }

  safetyLevels.forEach((lv, i) => {
    let color, style, width, title;
    if (filledSet.has(i)) {
      color = "#8c93a3";
      style = 2;
      width = 1;
      title = "S" + (i + 1) + " ✓";
    } else if (activeSet.has(i)) {
      color = "#f59e0b";
      style = 0;
      width = 2;
      title = "S" + (i + 1);
    } else {
      color = "rgba(245,158,11,0.4)";
      style = 2;
      width = 1;
      title = "S" + (i + 1);
    }
    lines.push({
      price: lv,
      color: color,
      lineWidth: width,
      lineStyle: style,
      axisLabelVisible: true,
      title: title
    });
  });

  if (c.tp) lines.push({ price: c.tp, color: "#089981", lineWidth: 2, lineStyle: 2, axisLabelVisible: true, title: "TP" });
  if (c.sl) lines.push({ price: c.sl, color: "#f23645", lineWidth: 2, lineStyle: 2, axisLabelVisible: true, title: "SL" });

  lines.forEach(l => {
    const pl = candleSeries.createPriceLine(l);
    priceLines.push(pl);
  });

  candleSeries.setMarkers([]);

  const total = candles.length;
  const chartKey = (data.symbol || '') + '|' + (data.tf || '') + '|' + (data.key || '');
  if (total > 0 && window._chartKey !== chartKey) {
    window._chartKey = chartKey;
    const visibleBars = Math.min(total, 160);
    chart.timeScale().setVisibleLogicalRange({
      from: Math.max(0, total - visibleBars),
      to: total + 3
    });
  }

  const symEl = document.getElementById('chartSymbol');
  if (symEl) {
    symEl.innerText = (data.symbol || '—') + (data.direction ? ' ' + data.direction : '');
  }
  document.getElementById('chartPrice').innerText = data.current_price ? ('$' + Number(data.current_price).toFixed(4)) : '—';

  requestAnimationFrame(drawOverlayMarkers);
}

function applyActiveBotHeader(key, symbol, direction, trade_id) {
  const el = document.getElementById('activeBotInfo');
  if (!el) return;
  const dirColor = direction === 'LONG' ? '#089981' : '#f23645';
  const sym = escapeHtml(symbol || '—');
  const dir = escapeHtml(direction || '');
  const tid = trade_id ? '<div style="margin-top:4px;font-family:monospace;font-size:11px;color:#7db4ff;">' + escapeHtml(trade_id) + '</div>' : '';
  el.innerHTML =
    '<div style="color:#8c93a3;margin-bottom:3px;">Активний бот:</div>' +
    '<div style="font-size:14px;font-weight:bold;color:#fff;">' +
    sym + ' <span style="color:' + dirColor + ';">' + dir + '</span>' +
    '</div>' + tid;
}

function applySettingsToForm(s) {
  if (!s || typeof s !== 'object') return;
  function setVal(id, val) {
    const el = document.getElementById(id);
    if (el) el.value = (val === null || val === undefined) ? '' : val;
  }
  function setChk(id, val) {
    const el = document.getElementById(id);
    if (el) el.checked = !!val;
  }
  setVal('f_leverage', s.leverage !== undefined ? s.leverage : 10);
  setVal('f_margin_mode', s.margin_mode || 'CROSS');
  setVal('f_risk_pct', s.risk_pct !== undefined ? s.risk_pct : 2.0);
  setVal('f_step_pct', s.step_pct !== undefined ? s.step_pct : 1.5);
  setVal('f_multiplier', s.multiplier !== undefined ? s.multiplier : 1.5);
  setVal('f_safety_count', s.safety_count !== undefined ? s.safety_count : 5);
  setVal('f_max_active_limits', s.max_active_limits !== undefined ? s.max_active_limits : 3);
  setVal('f_tp_offset_pct', s.tp_offset_pct !== undefined ? s.tp_offset_pct : 1.1);
  setVal('f_sl_pct', s.sl_pct !== undefined ? s.sl_pct : 9.8);
  setChk('f_no_sl', s.no_sl);
  setVal('f_pause_sec', s.pause_sec !== undefined ? s.pause_sec : 5);
  setVal('f_base_order_type', s.base_order_type || 'Market');
  setVal('f_base_limit_price', s.base_limit_price !== undefined ? s.base_limit_price : 0.0);
  setVal('f_base_limit_max_drift_pct', s.base_limit_max_drift_pct !== undefined ? s.base_limit_max_drift_pct : 0.2);
}

function renderBotSettingsLine(b) {
  const s = b.settings || {};
  const lev = (s.leverage !== undefined && s.leverage !== null) ? Math.round(Number(s.leverage)) : '?';
  const mm = s.margin_mode || '?';
  const risk = (s.risk_pct !== undefined && s.risk_pct !== null) ? s.risk_pct : '?';
  const step = (s.step_pct !== undefined && s.step_pct !== null) ? s.step_pct : '?';
  const mult = (s.multiplier !== undefined && s.multiplier !== null) ? s.multiplier : '?';
  const sc = (s.safety_count !== undefined && s.safety_count !== null) ? s.safety_count : '?';
  const tp = (s.tp_offset_pct !== undefined && s.tp_offset_pct !== null) ? s.tp_offset_pct : '?';
  const sl = (s.sl_pct !== undefined && s.sl_pct !== null) ? s.sl_pct : '?';
  const baseType = s.base_order_type || '?';
  const maxLim = (s.max_active_limits !== undefined && s.max_active_limits !== null) ? s.max_active_limits : '?';
  const noSl = s.no_sl ? ' <b style="color:#f23645;">(без SL)</b>' : '';
  return (
    '<b>' + escapeHtml(String(lev)) + 'x</b> ' + escapeHtml(mm) +
    ' · ризик <b>' + escapeHtml(String(risk)) + '%</b>' +
    ' · крок <b>' + escapeHtml(String(step)) + '%</b>' +
    ' · множ <b>' + escapeHtml(String(mult)) + '</b>' +
    ' · S×<b>' + escapeHtml(String(sc)) + '</b>' +
    ' · TP <b>' + escapeHtml(String(tp)) + '%</b>' +
    ' · SL <b>' + escapeHtml(String(sl)) + '%</b>' + noSl +
    ' · <b>' + escapeHtml(baseType) + '</b>' +
    ' · лімітів <b>' + escapeHtml(String(maxLim)) + '</b>'
  );
}

function renderBotList(bots, activeKey, loading) {
  const container = document.getElementById('botsList');
  if (!container) return;

  if ((!bots || !bots.length) && loading) {
    container.innerHTML = '<div style="color:#8c93a3;padding:12px;">⏳ Завантаження стану з Google Диска...</div>';
    return;
  }

  const statusOrder = {
    'RUNNING': 0, 'WAITING_BASE_FILL': 1, 'WAITING_TRAILING': 2,
    'PAUSED': 3, 'IDLE': 4
  };
  const sorted = (bots || []).slice().sort((a, b) => {
    if (a.key === activeKey && b.key !== activeKey) return -1;
    if (a.key !== activeKey && b.key === activeKey) return 1;
    const sa = statusOrder[a.status] ?? 99;
    const sb = statusOrder[b.status] ?? 99;
    if (sa !== sb) return sa - sb;
    return a.key.localeCompare(b.key);
  });

  if (!sorted.length) {
    container.innerHTML = '<div style="color:#8c93a3;padding:12px;">Немає ботів. Натисніть "+ Новий бот" або "🔄 Перечитати".</div>';
    return;
  }

  container.innerHTML = sorted.map(b => {
    const cls = b.key === activeKey ? 'bot-item bot-active' : 'bot-item';
    const dirCls = b.direction === 'LONG' ? 'bot-dir-long' : 'bot-dir-short';
    const statusCls = {
      'RUNNING': 'bot-st-running',
      'WAITING_BASE_FILL': 'bot-st-wait',
      'WAITING_TRAILING': 'bot-st-wait',
      'PAUSED': 'bot-st-paused',
      'IDLE': 'bot-st-idle',
    }[b.status] || 'bot-st-idle';

    const pos = b.position;
    const posStr = pos
      ? ' · поз: <b>' + escapeHtml(String(pos.size)) + '</b> @ <b>' + escapeHtml(String(pos.avg)) + '</b>' +
        ' · PnL <b style="color:' + ((Number(pos.pnl) || 0) >= 0 ? '#089981' : '#f23645') + ';">' + escapeHtml(String(pos.pnl)) + '$</b>'
      : '';

    const tradeLabel = b.trade_id
      ? '<span class="trade-id">' + escapeHtml(b.trade_id) + '</span>'
      : '<span style="color:#5a6478;">—</span>';

    return `
      <div class="${cls}" onclick="selectBot('${b.key}')">
        <div class="bot-line">
          <span class="bot-key">${escapeHtml(b.symbol)} <span class="${dirCls}">${escapeHtml(b.direction)}</span></span>
          <span class="bot-status ${statusCls}">${escapeHtml(b.status)}</span>
        </div>
        <div class="bot-settings">${renderBotSettingsLine(b)}</div>
        <div class="bot-line">
          <span class="bot-meta">Trade: ${tradeLabel}${posStr}</span>
          <div class="bot-btns" onclick="event.stopPropagation()">
            <button type="button" class="bot-btn btn-green" onclick="botStart('${b.key}')">▶</button>
            <button type="button" class="bot-btn btn-gray" onclick="botPause('${b.key}')">⏸</button>
            <button type="button" class="bot-btn btn-red" onclick="botStop('${b.key}')">⏹</button>
            <button type="button" class="bot-btn btn-gray" onclick="botDelete('${b.key}')">🗑</button>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

async function refreshState() {
  try {
    const data = await apiFetch(GRID_BASE + '/api/state');
    if (data.error) {
      showBanner('state error: ' + data.error + '\n' + (data.traceback || ''));
    }
    window._gridLoading = !!data.loading;

    document.getElementById('accBalance').innerText = '$' + (data.balance || 0).toFixed(2);
    document.getElementById('accPosition').innerText = data.position ? (data.position.size + ' @ ' + data.position.avg) : '—';
    document.getElementById('accPnl').innerText = data.position ? (data.position.pnl + '$') : '—';
    document.getElementById('accStatus').innerText = data.status;
    document.getElementById('accCycle').innerText = data.trade_id || ('#' + (data.cycle_id || 0));

    const activeKeyNow = data.active_key || null;
    if (window._lastActiveKey !== activeKeyNow) {
      window._lastActiveKey = activeKeyNow;
      applyActiveBotHeader(data.key, data.symbol, data.direction, data.trade_id);
      applySettingsToForm(data.settings || {});
    }

    renderBotList(data.bots || [], data.active_key || null, !!data.loading);

    const sb = document.getElementById('statsBox');
    if (sb) {
      const st = data.stats || {};
      const per = st.per_symbol || {};
      let perHtml = '';
      for (const [k, v] of Object.entries(per)) {
        perHtml += '<div>' + escapeHtml(k) + ': ' + (v.cycles || 0) + ' цикл., ' + (v.wins || 0) + ' перем., PnL ' + (v.pnl || 0) + '$</div>';
      }
      sb.innerHTML = `
        <div class="stat-box"><div class="stat-lbl">Усього циклів</div><div class="stat-val">${st.total_cycles || 0}</div></div>
        <div class="stat-box"><div class="stat-lbl">Закрито</div><div class="stat-val">${st.closed_cycles || 0}</div></div>
        <div class="stat-box"><div class="stat-lbl">Перемог</div><div class="stat-val" style="color:#089981;">${st.wins || 0}</div></div>
        <div class="stat-box"><div class="stat-lbl">Збитків</div><div class="stat-val" style="color:#f23645;">${st.losses || 0}</div></div>
        <div class="stat-box"><div class="stat-lbl">Загальний PnL</div><div class="stat-val" style="color:${(st.total_pnl || 0) >= 0 ? '#089981' : '#f23645'};">${st.total_pnl || 0}$</div></div>
        ${perHtml ? '<div class="stat-box" style="grid-column:1/-1;"><div class="stat-lbl">По ботах</div><div style="font-size:12px;margin-top:4px;">' + perHtml + '</div></div>' : ''}
      `;
    }

    const hb = document.getElementById('historyBody');
    if (hb) {
      const hist = data.history || [];
      if (!hist.length) {
        hb.innerHTML = '<tr><td colspan="12" style="color:#8c93a3;padding:12px;">Немає угод.</td></tr>';
      } else {
        hb.innerHTML = hist.slice().reverse().map(h => `
          <tr>
            <td><span class="trade-id">${escapeHtml(h.trade_id || ('#' + (h.cycle_id || 0)))}</span></td>
            <td>${escapeHtml(h.symbol || '')}</td>
            <td>${escapeHtml(h.direction || '')}</td>
            <td>${h.p1}</td>
            <td>${h.avg_price}</td>
            <td>${h.tp}</td>
            <td>${h.sl || '—'}</td>
            <td>${h.filled_safety}</td>
            <td style="color:${(h.pnl || 0) >= 0 ? '#089981' : '#f23645'};">${(h.pnl >= 0 ? '+' : '')}${h.pnl}</td>
            <td style="color:${(h.pnl || 0) >= 0 ? '#089981' : '#f23645'};">${(h.pnl >= 0 ? '+' : '')}${h.pnl_pct}%</td>
            <td>${escapeHtml(h.reason || '')}</td>
            <td>${escapeHtml(h.time || '')}</td>
          </tr>
        `).join('');
      }
    }

    renderLogs(data.logs || []);
  } catch (e) {
    showBanner('refreshState failed: ' + e);
  }
}

async function forceReloadState() {
  try {
    await apiFetch(GRID_BASE + '/api/state?force=1');
  } catch (e) {}
  window._lastActiveKey = undefined;
  window._chartKey = null;
  await refreshState();
  loadChart();
}

async function startBot() {
  const data = await apiFetch(GRID_BASE + '/api/start', { method: 'POST' });
  if (!data.ok) {
    alert('Не вдалося стартувати. Можливо, досягнуто ліміт активних ботів або немає активного інстансу.');
  }
  refreshState();
  loadChart();
}

async function pauseBot() {
  await apiFetch(GRID_BASE + '/api/pause', { method: 'POST' });
  refreshState();
}

async function stopBot() {
  if (!confirm('Закрити поточний цикл активного бота і зупинити його?')) return;
  await apiFetch(GRID_BASE + '/api/stop', { method: 'POST' });
  refreshState();
  loadChart();
}

async function closeResetBot() {
  if (!confirm('Закрити позицію по ринку, скасувати ордери та скинути цикл активного бота?')) return;
  await apiFetch(GRID_BASE + '/api/close_reset', { method: 'POST' });
  refreshState();
  loadChart();
}

async function selectBot(key) {
  if (!key) return;
  await apiFetch(GRID_BASE + '/api/bot/select', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ key: key })
  });
  location.reload();
}

async function botStart(key) {
  await apiFetch(GRID_BASE + '/api/start?key=' + encodeURIComponent(key), { method: 'POST' });
  refreshState();
  loadChart();
}

async function botPause(key) {
  await apiFetch(GRID_BASE + '/api/pause?key=' + encodeURIComponent(key), { method: 'POST' });
  refreshState();
}

async function botStop(key) {
  if (!confirm('Закрити поточний цикл бота ' + key + '?')) return;
  await apiFetch(GRID_BASE + '/api/stop?key=' + encodeURIComponent(key), { method: 'POST' });
  refreshState();
  loadChart();
}

async function botDelete(key) {
  if (!confirm('Видалити бота ' + key + '? (тільки якщо IDLE або PAUSED)')) return;
  const data = await apiFetch(GRID_BASE + '/api/bot/delete', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ key: key })
  });
  if (!data.ok) {
    alert('Не вдалося видалити. Можливо, бот не в стані IDLE або PAUSED.');
    return;
  }
  location.reload();
}

async function createBot() {
  const symbol = prompt('Символ (наприклад BTCUSDT):');
  if (!symbol) return;
  const dirInput = prompt('Напрямок (LONG / SHORT):', 'SHORT');
  if (!dirInput) return;
  const direction = dirInput.trim().toUpperCase();
  if (direction !== 'LONG' && direction !== 'SHORT') {
    alert('Напрямок має бути LONG або SHORT');
    return;
  }
  const data = await apiFetch(GRID_BASE + '/api/bot/create', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ symbol: symbol.trim().toUpperCase(), direction: direction })
  });
  if (!data.ok) {
    alert('Помилка: ' + (data.error || 'невідома'));
    return;
  }
  await apiFetch(GRID_BASE + '/api/bot/select', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ key: data.key })
  });
  location.reload();
}

async function saveSettings() {
  const s = {};
  ['leverage','risk_pct','step_pct','multiplier','safety_count','max_active_limits',
   'tp_offset_pct','sl_pct','pause_sec','base_limit_price','base_limit_max_drift_pct'].forEach(k => {
    const el = document.getElementById('f_' + k);
    if (el) s[k] = parseFloat(el.value);
  });
  s.margin_mode = document.getElementById('f_margin_mode').value;
  s.base_order_type = document.getElementById('f_base_order_type').value;
  s.no_sl = document.getElementById('f_no_sl').checked;

  const data = await apiFetch(GRID_BASE + '/api/settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(s)
  });
  if (!data.ok) {
    alert('Помилка: ' + (data.error || 'невідома'));
    return;
  }
  window._lastActiveKey = undefined;
  refreshState();
  loadChart();
}

async function pollState() {
  try { await refreshState(); } catch (e) {}
  const ms = window._gridLoading ? 2000 : 3000;
  setTimeout(pollState, ms);
}

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    const card = document.getElementById('chartCard');
    if (card && card.classList.contains('fullscreen')) toggleChartFullscreen();
  }
});

window.addEventListener('resize', () => {
  requestAnimationFrame(drawOverlayMarkers);
});

window.addEventListener('load', () => {
  try {
    window._showMarkers = localStorage.getItem('grid_show_markers') !== '0';
  } catch (e) {
    window._showMarkers = true;
  }
  updateMarkersBtn();
  pollState();
  setInterval(loadChart, 5000);
  loadChart();
});
</script>
</body>
</html>"""

    return (template
            .replace("__ACCOUNT__", account_html)
            .replace("__SIDEBAR__", sidebar_html)
            .replace("__BOTS__", bots_html)
            .replace("__CHART__", chart_html)
            .replace("__HISTORY__", history_html)
            .replace("__LOGS__", logs_html))
