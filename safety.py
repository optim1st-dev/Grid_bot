"""
grid_bot/safety.py — логіка safety-ліміток Grid Bot.

Містить:
- valid_safety_direction  — перевірка напрямку safety-рівнів
- recalc_safety_levels    — перерахунок safety-рівнів і qtys
- place_pending_safeties  — виставлення safety-лімітів на біржу
"""

from grid_bot.state import add_grid_log
from grid_bot import calc
from grid_bot import exchange


def _pidx(inst):
    """Локальна копія engine.pidx (уникнення циклічного імпорту)."""
    actual = inst.get("actual_pidx")
    if actual is not None:
        try:
            return int(actual)
        except Exception:
            pass
    return 2 if inst["direction"] == "SHORT" else 1


def _base_side(inst):
    """Локальна копія engine.base_side."""
    return "Sell" if inst["direction"] == "SHORT" else "Buy"


def valid_safety_direction(direction, p1, levels):
    """
    Перевіряє, чи safety-рівні в правильному напрямку від P1.

    SHORT: усі рівні > P1 (доливаємо на відкаті вгору).
    LONG:  усі рівні < P1 (доливаємо на просадці вниз).
    Якщо p1 <= 0 або levels порожнє → False.
    """
    if not levels or p1 <= 0:
        return False
    if direction == "LONG":
        return all(float(lv) < float(p1) for lv in levels)
    return all(float(lv) > float(p1) for lv in levels)


def recalc_safety_levels(inst, key=""):
    """
    Перераховує safety_levels і safety_qtys у inst["cycle"].

    Обнуляє safety_order_ids і active_safety_indices. Пише в лог.
    """
    s = inst["settings"]
    c = inst["cycle"]
    d = inst["direction"]
    p1 = float(c.get("p1") or 0)
    if p1 <= 0:
        return
    levels = calc.calc_safety_levels(p1, s["step_pct"], s["safety_count"], inst["tick_size"], d)
    c["safety_levels"] = levels
    c["safety_qtys"] = calc.calc_safety_qtys(
        c.get("base_qty", 0), s["multiplier"], s["safety_count"], inst["qty_step"]
    )
    c["safety_order_ids"] = [None] * len(levels)
    c["active_safety_indices"] = []
    add_grid_log(f"[{key}] Перераховано safety ({d}) від P1={p1}: {levels}", "cycle", key)


def place_pending_safeties(key, inst):
    """
    Виставляє safety-ліміти на біржу.

    Алгоритм:
    1. Якщо base_filled == False → вихід.
    2. max_active = settings.max_active_limits (мін. 1).
    3. active = [i for i in active_safety_indices if not filled and order_id].
    4. Для i=0..n-1:
       - якщо len(active) >= max_active → break
       - якщо i in filled або i in active → continue
       - place_limit_order(sym, base_side, safety_qtys[i], safety_levels[i])
       - якщо oid → записати, active.append(i), лог
       - інакше → лог про помилку
    5. active.sort(); active_safety_indices = active.
    """
    s = inst["settings"]
    c = inst["cycle"]
    sym = inst["symbol"]

    if not c.get("base_filled"):
        return

    max_active = int(s.get("max_active_limits", 3) or 3)
    if max_active < 1:
        max_active = 1

    n = len(c.get("safety_levels") or [])
    filled = set(c.get("filled_safety") or [])
    active = [i for i in (c.get("active_safety_indices") or [])
              if i not in filled and c["safety_order_ids"][i]]

    side = _base_side(inst)
    pidx = _pidx(inst)

    for i in range(n):
        if len(active) >= max_active:
            break
        if i in filled or i in active:
            continue
        qty = c["safety_qtys"][i]
        price = c["safety_levels"][i]
        if qty <= 0:
            continue
        oid = exchange.place_limit_order(sym, side, qty, price, position_idx=pidx, key=key)
        if oid:
            c["safety_order_ids"][i] = oid
            active.append(i)
            add_grid_log(
                f"[{key}] Виставлено safety S{i + 1} {side} {qty} @ {price} "
                f"→ orderId={oid[:8]}...",
                "cycle", key
            )
        else:
            add_grid_log(
                f"[{key}] Не вдалося виставити safety {i + 1} {sym}",
                "cycle", key
            )

    active.sort()
    c["active_safety_indices"] = active
