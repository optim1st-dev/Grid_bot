"""
grid_bot/web/bots_panel.py — панель списку ботів.

render_block_bots(state) → HTML:
- Заголовок «Боти»
- Кнопки «Перечитати» і «+ Новий бот»
- Контейнер botsList (заповнюється з JS)
"""


def render_block_bots(state: dict) -> str:
    return """
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px;">
        <h2 style="margin:0;">🤖 Боти</h2>
        <div style="display:flex;gap:6px;">
          <button type="button" class="btn-gray" onclick="forceReloadState()" style="padding:6px 10px;font-size:11px;">🔄 Перечитати</button>
          <button type="button" class="btn-green" onclick="createBot()" style="padding:6px 10px;font-size:11px;">+ Новий бот</button>
        </div>
      </div>
      <div class="bot-list" id="botsList">
        <div style="color:#8c93a3;padding:12px;">Завантаження...</div>
      </div>
    </div>
    """
