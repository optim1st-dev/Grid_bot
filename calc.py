"""
grid_bot/calc.py — чиста математика Grid Bot.

Жодних запитів до біржі чи Диска. Тільки розрахунки.

Містить:
- step_decimals, format_step, round_down, round_price
- _norm_dir
- calc_safety_levels, calc_safety_qtys
- calc_avg_price, calc_tp, calc_sl
- calc_base_qty
"""

from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP


def step_decimals(step) -> int:
    """Повертає кількість знаків після коми в кроці (0.001 → 3)."""
    if not step or step <= 0:
        return 0
    d = Decimal(str(step)).normalize()
    exp = -d.as_tuple().exponent
    return max(0, exp)


def format_step(value, step) -> str:
    """Форматує число з точністю кроку (для API Bybit)."""
    dec = step_decimals(step)
    return f"{float(value):.{dec}f}"


def round_down(value, step) -> float:
    """Заокруглює вниз до кроку (для qty, щоб не перевищити ризик)."""
    if step <= 0:
        return value
    d_val = Decimal(str(value))
    d_step = Decimal(str(step))
    res = (d_val / d_step).to_integral_value(rounding=ROUND_DOWN) * d_step
    return float(format_step(res, step))


def round_price(value, tick) -> float:
    """Заокруглює до тіку (для цін)."""
    if tick <= 0:
        return value
    d_val = Decimal(str(value))
    d_tick = Decimal(str(tick))
    res = (d_val / d_tick).to_integral_value(rounding=ROUND_HALF_UP) * d_tick
    return float(format_step(res, tick))


def _norm_dir(direction) -> str:
    """Нормалізує напрямок ('LONG'/'SHORT', дефолт 'SHORT')."""
    d = (direction or "SHORT").upper()
    if d not in ("SHORT", "LONG"):
        d = "SHORT"
    return d


def calc_safety_levels(p1, step_pct, count, tick, direction="SHORT"):
    """
    Розраховує цінові рівні для safety-ліміток.

    SHORT: рівні ВИЩЕ P1 (доливаємо на відкаті).
    LONG:  рівні НИЖЧЕ P1 (доливаємо на просадці).
    """
    d = _norm_dir(direction)
    sign = 1.0 if d == "SHORT" else -1.0
    levels = []
    for i in range(1, count + 1):
        raw = p1 * (1 + sign * step_pct * i / 100.0)
        levels.append(round_price(raw, tick))
    return levels


def calc_safety_qtys(base_qty, multiplier, count, qty_step):
    """Обсяги safety: base_qty * multiplier^i для i=1..count."""
    qtys = []
    for i in range(count):
        raw = base_qty * (multiplier ** (i + 1))
        qtys.append(round_down(raw, qty_step))
    return qtys


def calc_avg_price(p1, base_qty, safety_levels, safety_qtys, filled_indices):
    """
    Середня ціна позиції після заповнення частини safety.

    total_qty = base_qty + Σ safety_qtys[idx]
    total_value = p1*base_qty + Σ safety_levels[idx]*safety_qtys[idx]
    avg = total_value / total_qty
    """
    total_qty = base_qty
    total_value = p1 * base_qty
    for idx in filled_indices:
        q = safety_qtys[idx]
        total_qty += q
        total_value += safety_levels[idx] * q
    if total_qty <= 0:
        return 0.0
    return total_value / total_qty


def calc_tp(avg_price, tp_offset_pct, direction="SHORT"):
    """
    Ціна TP.

    SHORT: avg * (1 - tp_offset_pct/100) — нижче середньої.
    LONG:  avg * (1 + tp_offset_pct/100) — вище середньої.
    """
    d = _norm_dir(direction)
    if d == "SHORT":
        return avg_price * (1 - tp_offset_pct / 100.0)
    return avg_price * (1 + tp_offset_pct / 100.0)


def calc_sl(p1, sl_pct, direction="SHORT"):
    """
    Ціна SL.

    SHORT: p1 * (1 + sl_pct/100).
    LONG:  p1 * (1 - sl_pct/100).
    """
    d = _norm_dir(direction)
    if d == "SHORT":
        return p1 * (1 + sl_pct / 100.0)
    return p1 * (1 - sl_pct / 100.0)


def calc_base_qty(balance, risk_pct, p1, sl_pct, safety_levels,
                  multiplier, fee=0.00055, direction="SHORT"):
    """
    Розрахунок обсягу базового ордера під заданий ризик.

    Враховано напрямок:
    - LONG: збиток = (avg - sl) * qty
    - SHORT: збиток = (sl - avg) * qty

    Алгоритм:
    1. risk_usd = balance * risk_pct / 100
    2. Для кожного safety: m = multiplier^(i+1), mult_sum += m, weighted_sum += level*m
    3. total_qty_unit = 1 + mult_sum
    4. avg_price_unit = (p1 + weighted_sum) / total_qty_unit
    5. sl_price за напрямком
    6. loss_price_unit за напрямком
    7. fee_unit = (p1 + weighted_sum)*fee + total_qty_unit*sl_price*fee
    8. loss_per_unit = loss_price_unit + fee_unit
    9. return risk_usd / loss_per_unit
    """
    d = _norm_dir(direction)
    risk_usd = balance * risk_pct / 100.0
    if risk_usd <= 0:
        return 0.0

    count = len(safety_levels)
    mult_sum = 0.0
    weighted_sum = 0.0
    for i in range(count):
        m = multiplier ** (i + 1)
        mult_sum += m
        weighted_sum += safety_levels[i] * m

    total_qty_unit = 1.0 + mult_sum
    avg_price_unit = (p1 + weighted_sum) / total_qty_unit if total_qty_unit > 0 else p1

    if d == "SHORT":
        sl_price = p1 * (1 + sl_pct / 100.0)
        loss_price_unit = (sl_price - avg_price_unit) * total_qty_unit
    else:
        sl_price = p1 * (1 - sl_pct / 100.0)
        loss_price_unit = (avg_price_unit - sl_price) * total_qty_unit

    fee_unit = (p1 + weighted_sum) * fee + total_qty_unit * sl_price * fee

    loss_per_unit = loss_price_unit + fee_unit
    if loss_per_unit <= 0:
        return 0.0
    return risk_usd / loss_per_unit
