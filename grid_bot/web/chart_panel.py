"""
grid_bot/web/chart_panel.py — панель графіка Grid Bot.

Додано кнопку «🔵 Маркери» (toggle всіх маркерів: історія + поточний).
"""


def render_block_chart(state: dict) -> str:
    return """
    <div class="card chart-card" id="chartCard">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:8px;">
        <div style="display:flex;gap:6px;align-items:center;">
          <span style="font-size:14px;font-weight:bold;color:#fff;" id="chartSymbol">—</span>
          <span style="font-size:12px;color:#8c93a3;" id="chartPrice">—</span>
        </div>
        <div style="display:flex;gap:4px;flex-wrap:wrap;align-items:center;">
          <button type="button" class="tf-btn btn-gray" data-tf="1" onclick="selectTf('1')">M1</button>
          <button type="button" class="tf-btn btn-gray" data-tf="5" onclick="selectTf('5')">M5</button>
          <button type="button" class="tf-btn btn-blue" data-tf="15" onclick="selectTf('15')">M15</button>
          <button type="button" class="tf-btn btn-gray" data-tf="60" onclick="selectTf('60')">H1</button>
          <button type="button" class="tf-btn btn-gray" data-tf="240" onclick="selectTf('240')">H4</button>
          <button type="button" class="btn-gray" id="chartMarkersBtn" onclick="toggleMarkers()" style="padding:6px 9px;font-size:11px;">🔵 Маркери</button>
          <button type="button" class="btn-gray" id="chartFullscreenBtn" onclick="toggleChartFullscreen()" style="padding:6px 9px;font-size:11px;">⛶ Розгорнути</button>
        </div>
      </div>
      <div class="chart-frame" id="chartFrame">
        <div id="chart"></div>
        <canvas id="chartOverlay"></canvas>
        <div id="chartTooltip"></div>
      </div>
      <div class="legend">
        <span><b style="color:#f59e0b;">┄</b> Safety</span>
        <span><b style="color:#3b82f6;">━</b> Avg</span>
        <span><b style="color:#089981;">┄</b> TP</span>
        <span><b style="color:#f23645;">┄</b> SL</span>
        <span><b style="color:#3b82f6;">▲/▼</b> Вхід</span>
        <span><b style="color:#f59e0b;">▲/▼</b> Safety filled</span>
        <span><b style="color:#089981;">$</b> TP exit</span>
        <span><b style="color:#f23645;">✕</b> SL exit</span>
      </div>
    </div>
    """
