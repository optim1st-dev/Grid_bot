"""
grid_bot/web/account_bar.py — верхня панель Grid Bot.

render_block_account(state) → HTML:
- Баланс / Позиція / PnL / Статус / Цикл (оновлюються з JS)
- Кнопки: Старт / Пауза / Стоп / Закрити і скинути / Головна
"""


def render_block_account(state: dict) -> str:
    return """
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
        <div>
          <span style="font-size:17px;font-weight:bold;color:#fff;">📊 Grid Bot</span>
          <div style="margin-top:4px;display:flex;gap:12px;flex-wrap:wrap;font-size:12px;color:#8c93a3;">
            <span>Баланс: <b id="accBalance" style="color:#fff;">—</b></span>
            <span>Позиція: <b id="accPosition" style="color:#fff;">—</b></span>
            <span>PnL: <b id="accPnl" style="color:#fff;">—</b></span>
            <span>Статус: <b id="accStatus" style="color:#fff;">—</b></span>
            <span>Цикл: <b id="accCycle" style="color:#fff;">—</b></span>
          </div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn-green" onclick="startBot()">▶ Старт</button>
          <button type="button" class="btn-gray" onclick="pauseBot()">⏸ Пауза</button>
          <button type="button" class="btn-red" onclick="stopBot()">⏹ Стоп</button>
          <button type="button" class="btn-red" onclick="closeResetBot()">🧹 Закрити і скинути</button>
          <button type="button" class="btn-gray" onclick="window.location='/'">← Головна</button>
        </div>
      </div>
    </div>
    """
