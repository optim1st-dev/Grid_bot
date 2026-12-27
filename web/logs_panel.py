"""
grid_bot/web/logs_panel.py — панель журналу Grid Bot.

render_block_logs(state) → HTML:
- Заголовок «Журнал»
- Кнопки: Скопіювати / Текстом / Розгорнути
- Контейнер logBox (HTML-відображення)
- Приховане logTextarea (для копіювання текстом)
- Індикатор статусу копіювання logCopyStatus
"""


def render_block_logs(state: dict) -> str:
    return """
    <div class="card" id="logsCard">
      <div class="log-head">
        <h2 style="margin:0;">📝 Журнал</h2>
        <div class="log-actions">
          <button type="button" class="btn-blue log-btn" onclick="copyLogs()">📋 Скопіювати</button>
          <button type="button" class="btn-gray log-btn" onclick="toggleLogsText()">📄 Текстом</button>
          <button type="button" class="btn-gray log-btn" onclick="toggleLogsExpanded()" id="logExpandBtn">🔽 Розгорнути</button>
        </div>
      </div>
      <div id="logBox" class="log-box"></div>
      <textarea id="logTextarea" class="log-textarea" readonly style="display:none;"></textarea>
      <div id="logCopyStatus" class="log-copy-status"></div>
    </div>
    """
