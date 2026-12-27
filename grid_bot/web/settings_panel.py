"""
grid_bot/web/settings_panel.py — форма налаштувань активного бота.

render_block_sidebar(state) → HTML:
- Блок «Активний бот» з id="activeBotInfo" (оновлюється з JS)
- Плече, маржа, ризик, крок safety, множник, кількість safety,
  макс. ліміток на біржі, TP-відступ, SL, no_sl, пауза, тип базового ордера,
  ціна ліміту, макс. дрейф ліміту
- Кнопка «Зберегти»
- Підказка про те, що плече/маржа застосуються з наступного циклу

Поля мають id (f_leverage, f_margin_mode, ...) — JS використовує їх для
підтягування налаштувань активного бота через /api/state.
"""


def render_block_sidebar(state: dict) -> str:
    s = state.get("settings") or {}
    symbol = state.get("symbol") or ""
    direction = state.get("direction") or ""
    dir_color = "#089981" if direction == "LONG" else "#f23645"

    return f"""
    <div class="card">
      <h2>⚙ Налаштування</h2>
      <div id="activeBotInfo" style="margin-bottom:10px;padding:8px;background:#0f131a;border:1px solid #262b38;border-radius:6px;font-size:12px;">
        <div style="color:#8c93a3;margin-bottom:3px;">Активний бот:</div>
        <div style="font-size:14px;font-weight:bold;color:#fff;">
          {symbol or '—'} <span style="color:{dir_color};">{direction or ''}</span>
        </div>
      </div>
      <div class="rule-row"><span>Плече</span><input type="number" id="f_leverage" value="{s.get('leverage', 10)}" step="1"></div>
      <div class="rule-row"><span>Маржа</span>
        <select id="f_margin_mode">
          <option value="CROSS" {'selected' if s.get('margin_mode') == 'CROSS' else ''}>CROSS</option>
          <option value="ISOLATED" {'selected' if s.get('margin_mode') == 'ISOLATED' else ''}>ISOLATED</option>
        </select>
      </div>
      <div class="rule-row"><span>Ризик %</span><input type="number" id="f_risk_pct" value="{s.get('risk_pct', 2.0)}" step="0.1"></div>
      <div class="rule-row"><span>Крок safety %</span><input type="number" id="f_step_pct" value="{s.get('step_pct', 1.5)}" step="0.1"></div>
      <div class="rule-row"><span>Множник safety</span><input type="number" id="f_multiplier" value="{s.get('multiplier', 1.5)}" step="0.1"></div>
      <div class="rule-row"><span>Кількість safety</span><input type="number" id="f_safety_count" value="{s.get('safety_count', 5)}" step="1" min="1" max="10"></div>
      <div class="rule-row"><span>Макс. ліміток на біржі</span><input type="number" id="f_max_active_limits" value="{s.get('max_active_limits', 3)}" step="1" min="1" max="20"></div>
      <div class="rule-row"><span>TP відступ %</span><input type="number" id="f_tp_offset_pct" value="{s.get('tp_offset_pct', 1.1)}" step="0.1"></div>
      <div class="rule-row"><span>SL %</span><input type="number" id="f_sl_pct" value="{s.get('sl_pct', 9.8)}" step="0.1"></div>
      <label class="chk-row"><input type="checkbox" id="f_no_sl" {'checked' if s.get('no_sl') else ''}> Без SL</label>
      <div class="rule-row"><span>Пауза між циклами (сек)</span><input type="number" id="f_pause_sec" value="{s.get('pause_sec', 5)}" step="1"></div>
      <div class="rule-row"><span>Тип базового ордера</span>
        <select id="f_base_order_type">
          <option value="Market" {'selected' if s.get('base_order_type') == 'Market' else ''}>Market</option>
          <option value="Limit" {'selected' if s.get('base_order_type') == 'Limit' else ''}>Limit</option>
        </select>
      </div>
      <div class="rule-row"><span>Ціна ліміту (0=ринок)</span><input type="number" id="f_base_limit_price" value="{s.get('base_limit_price', 0.0)}" step="0.0001"></div>
      <div class="rule-row"><span>Макс. дрейф ліміту %</span><input type="number" id="f_base_limit_max_drift_pct" value="{s.get('base_limit_max_drift_pct', 0.2)}" step="0.05" min="0"></div>
      <button type="button" class="btn-blue" onclick="saveSettings()" style="width:100%;margin-top:8px;">💾 Зберегти</button>
      <div style="font-size:11px;color:#8c93a3;margin-top:6px;line-height:1.4;">
        ⚠ Зміни плеча, маржі, TP, SL застосуються з наступного циклу (поточний цикл уже використовує старі значення).
      </div>
    </div>
    """
