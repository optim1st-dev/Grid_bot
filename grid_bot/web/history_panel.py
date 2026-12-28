"""
grid_bot/web/history_panel.py — панель статистики та історії угод.

render_block_history(state) → HTML:
- «Статистика» з контейнером statsBox (заповнюється з JS)
- «Історія виконаних угод» — таблиця historyBody (12 колонок)

v1.08: перша колонка перейменована з «Цикл» на «Trade ID»
       (значення беруться з trade_id або #cycle_id для старих записів).
"""


def render_block_history(state: dict) -> str:
    return """
    <div class="card">
      <h2>📊 Статистика</h2>
      <div id="statsBox" class="stats-grid">
        <div class="stat-box"><div class="stat-lbl">Завантаження...</div></div>
      </div>
    </div>

    <div class="card">
      <h2>📜 Історія виконаних угод</h2>
      <div style="overflow-x:auto;max-height:260px;overflow-y:auto;">
        <table>
          <thead>
            <tr>
              <th>Trade ID</th>
              <th>Символ</th>
              <th>Напрям</th>
              <th>P1</th>
              <th>Avg</th>
              <th>TP</th>
              <th>SL</th>
              <th>Safety</th>
              <th>PnL $</th>
              <th>PnL %</th>
              <th>Причина</th>
              <th>Час</th>
            </tr>
          </thead>
          <tbody id="historyBody">
            <tr><td colspan="12" style="color:#8c93a3;padding:12px;">Немає угод.</td></tr>
          </tbody>
        </table>
      </div>
    </div>
    """
