"""
grid_bot/cycle.py — життєвий цикл одного інстансу Grid Bot.

Містить:
- start_new_cycle_for           — старт нового циклу (генерує trade_id)
- build_grid_after_base         — після виконання базового ордера (OPEN маркер)
- check_position                — моніторинг активної позиції (SAFETY маркери)
- check_base_fill               — моніторинг очікування базового ліміту
- determine_close_reason_typed  — TP / SL / UNKNOWN
- on_cycle_closed               — закриття (CLOSE маркер + history з trade_id)
- check_trailing, reposition_base_limit, close_first

v1.07:
- trade_id замість cycle_id для маркерів і history (унікальний {KEY}_NNNNNN)
- entry_ts для OPEN = execTime базового виконання в межах циклу
  (fallback: started_at), entry_price = avgPrice позиції
- усі читання executions фільтруються по started_at (min_ts_ms)
- safety_fills — тільки виконання в межах циклу
- determine_close_reason_typed: UNKNOWN → не ставимо PAUSED
"""

import time

from grid_bot.state import grid_state, new_instance, add_grid_log
from grid_bot import calc
from grid_bot import exchange
from grid_bot import safety
from grid_bot import storage
from grid_bot import markers as markers_mod

BASE_FILL_TIMEOUT_SEC = 60


def _pidx(inst):
    actual = inst.get("actual_pidx")
    if actual is not None:
        try:
            return int(actual)
        except Exception:
            pass
    return 2 if inst["direction"] == "SHORT" else 1


def _base_side(inst):
    return "Sell" if inst["direction"] == "SHORT" else "Buy"


def _close_side(inst):
    return "Buy" if inst["direction"] == "SHORT" else "Sell"


def _cycle_started_ms(inst):
    c = inst.get("cycle") or {}
    sa = float(c.get("started_at") or 0)
    return int(sa * 1000) if sa > 0 else 0


def _cycle_started_sec(inst):
    c = inst.get("cycle") or {}
    sa = float(c.get("started_at") or 0)
    return int(sa) if sa > 0 else int(time.time())


def _ensure_trade_id(key, inst):
    """
    Гарантує, що в cycle.trade_id є унікальний id.
    Якщо порожній — генерує через markers.get_next_trade_id.
    Повертає trade_id.
    """
    c = inst["cycle"]
    tid = c.get("trade_id")
    if tid:
        inst["trade_id"] = tid
        return tid
    tid = markers_mod.get_next_trade_id(key)
    if tid:
        c["trade_id"] = tid
        inst["trade_id"] = tid
    return tid


# ================== МАРКЕРИ ==================

def _record_open_marker(key, inst, pos, exec_obj=None):
    """
    Записує OPEN маркер.
    entry_ts:
    - з exec_obj.execTime (якщо є і в межах циклу)
    - інакше — started_at (час, коли бот почав цикл)
    entry_price = avgPrice позиції.
    """
    if not pos:
        return
    trade_id = _ensure_trade_id(key, inst)
    if not trade_id:
        return
    c = inst["cycle"]
    direction = inst.get("direction") or "SHORT"
    price = float(pos.get("avgPrice", 0) or 0)
    if price <= 0:
        return
    size = float(pos.get("size", 0) or 0)

    min_ts_ms = _cycle_started_ms(inst)
    ts = 0
    if exec_obj:
        try:
            et_ms = int(exec_obj.get("execTime", 0))
            if et_ms > 0 and (not min_ts_ms or et_ms >= min_ts_ms):
                ts = et_ms // 1000
        except Exception:
            pass
    if ts <= 0:
        ts = _cycle_started_sec(inst)

    markers_mod.append_marker({
        "id": f"{trade_id}|OPEN",
        "key": key,
        "symbol": inst["symbol"],
        "type": "OPEN",
        "ts": ts,
        "price": price,
        "qty": size,
        "direction": direction,
        "trade_id": trade_id,
        "cycle_id": inst.get("cycle_id", 0),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    c["entry_ts"] = ts
    c["entry_price"] = price


def _record_safety_marker(key, inst, sf_idx, exec_obj=None):
    """
    Записує SAFETY маркер.
    Час — exec_obj.execTime (тільки в межах циклу), інакше — не записуємо.
    Ціна — execPrice, qty — execQty (або з safety_levels/qtys).
    """
    trade_id = _ensure_trade_id(key, inst)
    if not trade_id:
        return
    c = inst["cycle"]
    direction = inst.get("direction") or "SHORT"
    slv = c.get("safety_levels") or []
    sq = c.get("safety_qtys") or []
    if sf_idx >= len(slv):
        return
    price = float(slv[sf_idx])
    qty = float(sq[sf_idx]) if sf_idx < len(sq) else 0

    ts = 0
    if exec_obj:
        try:
            et_ms = int(exec_obj.get("execTime", 0))
            min_ts_ms = _cycle_started_ms(inst)
            if et_ms > 0 and (not min_ts_ms or et_ms >= min_ts_ms):
                ts = et_ms // 1000
                price = float(exec_obj.get("execPrice", price) or price)
                qty = float(exec_obj.get("execQty", qty) or qty)
        except Exception:
            pass
    if ts <= 0:
        return

    markers_mod.append_marker({
        "id": f"{trade_id}|SAFETY|{sf_idx}",
        "key": key,
        "symbol": inst["symbol"],
        "type": "SAFETY",
        "ts": ts,
        "price": price,
        "qty": qty,
        "direction": direction,
        "safety_idx": sf_idx,
        "trade_id": trade_id,
        "cycle_id": inst.get("cycle_id", 0),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
    })


def _record_close_marker(key, inst, ts, price, reason, pnl=None):
    """Записує CLOSE маркер."""
    trade_id = _ensure_trade_id(key, inst)
    if not trade_id:
        return
    if ts <= 0 or price <= 0:
        return
    markers_mod.append_marker({
        "id": f"{trade_id}|CLOSE",
        "key": key,
        "symbol": inst["symbol"],
        "type": "CLOSE",
        "ts": int(ts),
        "price": float(price),
        "reason": reason,
        "pnl": pnl,
        "trade_id": trade_id,
        "cycle_id": inst.get("cycle_id", 0),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
    })


# ================== ПОШУК ПОЗИЦІЇ / ОРДЕРІВ ==================

def _find_position_with_fallback(sym, pidx, key=""):
    pos = exchange.get_position(sym, position_idx=pidx, key=key)
    if pos and float(pos.get("size", 0)) > 0:
        return pos, None

    pos_any = exchange.get_position(sym, position_idx=None, key=key)
    if pos_any and float(pos_any.get("size", 0)) > 0:
        actual_raw = pos_any.get("positionIdx")
        try:
            actual_int = int(actual_raw or 0)
        except Exception:
            actual_int = None
        add_grid_log(
            f"[{key}] Позиція {sym} знайдена з positionIdx={actual_raw} "
            f"(очікували {pidx}); використовуємо фактичну",
            "recovery", key
        )
        return pos_any, actual_int

    return None, None


def _find_base_open(orders, c, inst):
    base_oid = c.get("base_order_id")
    if base_oid:
        for o in orders:
            if o.get("orderId") == base_oid:
                return True

    safety_ids = set(x for x in (c.get("safety_order_ids") or []) if x)
    base_side = _base_side(inst)
    bq = float(c.get("base_qty", 0))
    for o in orders:
        if o.get("orderId") in safety_ids:
            continue
        if o.get("orderType") != "Limit" or o.get("reduceOnly"):
            continue
        if o.get("side") != base_side:
            continue
        try:
            oq = float(o.get("qty", 0))
            if bq > 0 and abs(oq - bq) <= max(1e-6, bq * 0.05):
                return True
        except Exception:
            pass
    return False


def _find_base_exec(execs, c, inst, min_ts_ms=0):
    """
    Шукає виконання базового ордера.
    Спочатку точно по orderId (з фільтром часу).
    Інакше — по side + qty (з фільтром часу).
    """
    base_side = _base_side(inst)
    bq = float(c.get("base_qty", 0))
    base_oid = c.get("base_order_id")

    def _in_range(ex):
        try:
            et = int(ex.get("execTime", 0))
        except Exception:
            et = 0
        if min_ts_ms and et < min_ts_ms:
            return False
        return True

    if base_oid:
        for ex in execs:
            if not _in_range(ex):
                continue
            if ex.get("orderId") == base_oid:
                return ex
    if bq <= 0:
        return None
    for ex in execs:
        if not _in_range(ex):
            continue
        if ex.get("side") != base_side:
            continue
        try:
            eq = float(ex.get("execQty", 0))
            if abs(eq - bq) <= max(1e-6, bq * 0.15):
                return ex
        except Exception:
            pass
    return None


# ================== START NEW CYCLE ==================

def start_new_cycle_for(key, inst):
    from grid_bot import engine

    s = inst["settings"]
    sym = inst["symbol"]
    d = (inst.get("direction") or "SHORT").upper()
    if d not in ("LONG", "SHORT"):
        d = "SHORT"
    inst["direction"] = d
    s["direction"] = d

    balance = engine.get_balance()
    if balance <= 0:
        add_grid_log(f"[{key}] Баланс ще не завантажено — старт скасовано", "cycle", key)
        return False

    price = engine.get_price(sym)
    if price <= 0:
        add_grid_log(f"[{key}] Не вдалося отримати ціну {sym}", "cycle", key)
        return False

    info = exchange.get_instruments_info(sym, key=key)
    if info:
        inst["tick_size"] = info["tick_size"]
        inst["qty_step"] = info["qty_step"]
        min_qty = info["min_qty"]
    else:
        min_qty = 0.001

    pidx = _pidx(inst)
    pos = exchange.get_position(sym, position_idx=pidx, key=key)
    if pos and float(pos.get("size", 0)) > 0:
        add_grid_log(f"[{key}] Вже є відкрита позиція — новий цикл не стартуємо", "cycle", key)
        return False

    exchange.set_leverage(sym, s["leverage"], key=key)

    p1 = calc.round_price(price, inst["tick_size"])
    safety_levels = calc.calc_safety_levels(p1, s["step_pct"], s["safety_count"], inst["tick_size"], d)
    base_qty_raw = calc.calc_base_qty(
        balance, s["risk_pct"], p1, s["sl_pct"], safety_levels, s["multiplier"], direction=d
    )
    base_qty = calc.round_down(base_qty_raw, inst["qty_step"])
    if base_qty < min_qty:
        add_grid_log(f"[{key}] Base_Qty {base_qty} < min {min_qty}", "cycle", key)
        return False

    safety_qtys = calc.calc_safety_qtys(base_qty, s["multiplier"], s["safety_count"], inst["qty_step"])
    sl_price = None if s["no_sl"] else calc.calc_sl(p1, s["sl_pct"], d)

    base_side = _base_side(inst)
    add_grid_log(
        f"[{key}] Старт циклу: напрямок {d}, P1={p1}, safety={safety_levels}",
        "cycle", key
    )

    # Генеруємо унікальний trade_id (лічильник не скидається після рестарту)
    trade_id = markers_mod.get_next_trade_id(key)
    if not trade_id:
        add_grid_log(f"[{key}] Не вдалося згенерувати trade_id — старт скасовано", "cycle", key)
        return False

    if s["base_order_type"] == "Market":
        order_id = exchange.place_market_order(sym, base_side, base_qty, position_idx=pidx, key=key)
        if not order_id:
            return False
        add_grid_log(
            f"[{key}] Market {base_side} {base_qty} → orderId={order_id[:8]}... (trade_id={trade_id})",
            "cycle", key
        )
        time.sleep(1)
        pos = exchange.get_position(sym, position_idx=pidx, key=key)
        if not pos:
            add_grid_log(f"[{key}] Market ордер не виконався", "cycle", key)
            return False
        p1 = float(pos.get("avgPrice", p1))
        base_filled = True
        engine.cache_position(inst, key, pos)
    else:
        limit_price = s["base_limit_price"] if s["base_limit_price"] > 0 else p1
        limit_price = calc.round_price(limit_price, inst["tick_size"])
        order_id = exchange.place_limit_order(sym, base_side, base_qty, limit_price, position_idx=pidx, key=key)
        if not order_id:
            return False
        p1 = limit_price
        base_filled = False
        engine.cache_position(inst, key, None)
        add_grid_log(
            f"[{key}] Limit {base_side} {base_qty} @ {limit_price} → orderId={order_id[:8]}... (trade_id={trade_id})",
            "cycle", key
        )

    inst["last_price"] = p1
    grid_state.setdefault("last_prices", {})[sym] = p1

    inst["cycle_id"] = int(inst.get("cycle_id") or 0) + 1
    inst["trade_id"] = trade_id
    inst["cycle"] = {
        "cycle_id": inst["cycle_id"],
        "trade_id": trade_id,
        "direction": d,
        "p1": p1,
        "base_qty": base_qty,
        "safety_levels": safety_levels,
        "safety_qtys": safety_qtys,
        "safety_order_ids": [None] * len(safety_levels),
        "active_safety_indices": [],
        "filled_safety": [],
        "avg_price": p1 if base_filled else 0.0,
        "tp": 0.0,
        "sl": sl_price or 0.0,
        "base_order_id": order_id,
        "base_filled": base_filled,
        "total_qty": base_qty if base_filled else 0.0,
        "balance_start": balance,
        "paused": False,
        "wait_started": 0 if base_filled else time.time(),
        "started_at": time.time(),
        "entry_ts": 0,
        "entry_price": 0.0,
        "safety_fills": [],
    }

    if not base_filled:
        inst["status"] = "WAITING_BASE_FILL"
        add_grid_log(
            f"[{key}] Цикл #{inst['cycle_id']} (trade_id={trade_id}) очікує базовий ліміт {limit_price}",
            "cycle", key
        )
        return True

    build_grid_after_base(key, inst)
    return True


# ================== BUILD GRID ==================

def build_grid_after_base(key, inst):
    """
    Виконується після заповнення базового ордера (Market одразу / Limit при виконанні).
    Тут: TP, safety, OPEN маркер (з часом базового виконання), план в лог.
    """
    s = inst["settings"]
    c = inst["cycle"]
    sym = inst["symbol"]
    d = inst["direction"]
    pidx = _pidx(inst)

    # Гарантуємо trade_id (для старих циклів з Диска, відновлених recovery)
    _ensure_trade_id(key, inst)

    avg = c["avg_price"]
    tp = calc.calc_tp(avg, s["tp_offset_pct"], d)
    c["tp"] = calc.round_price(tp, inst["tick_size"])

    p1 = float(c.get("p1") or avg)
    levels = c.get("safety_levels") or []
    if not safety.valid_safety_direction(d, p1, levels):
        safety.recalc_safety_levels(inst, key)

    safety.place_pending_safeties(key, inst)
    exchange.set_trading_stop(
        sym, sl=c["sl"] if c["sl"] else None, tp=c["tp"], position_idx=pidx, key=key
    )

    # OPEN маркер: entry_ts з execTime базового ордера (в межах циклу), entry_price = avgPrice
    try:
        pos_now = exchange.get_position(sym, position_idx=pidx, key=key)
    except Exception:
        pos_now = None
    if pos_now:
        base_exec_obj = None
        try:
            execs_bf = exchange.get_executions(sym, limit=50, position_idx=None, key=key)
            min_ts_ms = _cycle_started_ms(inst)
            base_exec_obj = _find_base_exec(execs_bf, c, inst, min_ts_ms=min_ts_ms)
        except Exception:
            pass
        _record_open_marker(key, inst, pos_now, base_exec_obj)

    plan_lines = [f"ПЛАН ЦИКЛУ #{inst['cycle_id']} ({d} {sym}, trade_id={c.get('trade_id')}):"]
    plan_lines.append(f"  Base: {c.get('base_qty', 0)} @ {float(c.get('p1', 0)):.4f}")
    _sl_plan = c.get("safety_levels") or []
    _sq_plan = c.get("safety_qtys") or []
    for _i, _lvl in enumerate(_sl_plan):
        _q = _sq_plan[_i] if _i < len(_sq_plan) else 0
        plan_lines.append(f"  S{_i + 1}: {_q} @ {float(_lvl):.4f}")
    plan_lines.append(f"  TP: {float(c.get('tp', 0) or 0):.4f}, SL: {float(c.get('sl', 0) or 0):.4f}")
    add_grid_log("\n".join(plan_lines), "cycle", key)

    inst["status"] = "RUNNING"
    add_grid_log(
        f"[{key}] Цикл #{inst['cycle_id']} (trade_id={c.get('trade_id')}) запущено ({d}): "
        f"P1={c['p1']}, Base={c['base_qty']}, TP={c['tp']}, SL={c['sl']}",
        "cycle", key
    )


# ================== CHECK POSITION ==================

def check_position(key, inst):
    """
    Моніторинг активної позиції.
    - Якщо позиції немає → determine_close_reason_typed → on_cycle_closed.
    - Якщо розмір зріс (safety заповнено) → перерахунок avg/tp, SAFETY-маркери (тільки в межах циклу).
    """
    from grid_bot import engine

    s = inst["settings"]
    c = inst["cycle"]
    sym = inst["symbol"]
    d = inst["direction"]
    pidx = _pidx(inst)

    pos = exchange.get_position(sym, position_idx=pidx, key=key)
    engine.cache_position(inst, key, pos)
    if pos is None:
        reason = determine_close_reason_typed(inst)
        on_cycle_closed(key, inst, close_reason=reason)
        return

    size = float(pos.get("size", 0))
    avg = float(pos.get("avgPrice", 0))

    if size > c["total_qty"] + 1e-9:
        cum = c["base_qty"]
        filled = []
        for i in range(len(c["safety_qtys"])):
            cum += c["safety_qtys"][i]
            if size >= cum - 1e-9:
                filled.append(i)
            else:
                break
        if len(filled) > len(c["filled_safety"]):
            prev_filled = set(c.get("filled_safety") or [])
            new_indices = [i for i in filled if i not in prev_filled]

            if new_indices:
                try:
                    execs_sf = exchange.get_executions(sym, limit=100, position_idx=None, key=key)
                except Exception:
                    execs_sf = []
                ids_sf = c.get("safety_order_ids") or []
                min_ts_ms = _cycle_started_ms(inst)

                for ni in new_indices:
                    oid = ids_sf[ni] if ni < len(ids_sf) else None
                    match = None
                    if oid:
                        for ex in execs_sf:
                            try:
                                et = int(ex.get("execTime", 0))
                            except Exception:
                                et = 0
                            if min_ts_ms and et < min_ts_ms:
                                continue
                            if ex.get("orderId") == oid:
                                match = ex
                                break
                    if match:
                        _record_safety_marker(key, inst, ni, match)

                    # Запис safety_fills (для history / діагностики)
                    sf_list = list(c.get("safety_fills") or [])
                    sf_ts = 0
                    sf_price = float(c["safety_levels"][ni]) if ni < len(c["safety_levels"]) else 0
                    sf_qty = float(c["safety_qtys"][ni]) if ni < len(c["safety_qtys"]) else 0
                    if match:
                        try:
                            sf_ts = int(match.get("execTime", 0)) // 1000
                            sf_price = float(match.get("execPrice", sf_price) or sf_price)
                            sf_qty = float(match.get("execQty", sf_qty) or sf_qty)
                        except Exception:
                            pass
                    sf_list.append({
                        "i": ni, "ts": sf_ts,
                        "price": sf_price, "qty": sf_qty,
                    })
                    c["safety_fills"] = sf_list

            c["filled_safety"] = filled
            c["total_qty"] = size
            c["avg_price"] = avg
            new_tp = calc.round_price(calc.calc_tp(avg, s["tp_offset_pct"], d), inst["tick_size"])
            c["tp"] = new_tp
            exchange.set_trading_stop(
                sym, sl=c["sl"] if c["sl"] else None, tp=new_tp, position_idx=pidx, key=key
            )
            add_grid_log(
                f"[{key}] Safety заповнено ({len(filled)}/{s['safety_count']}), "
                f"новий avg={avg:.4f}, TP={new_tp:.4f}",
                "cycle", key
            )
            safety.place_pending_safeties(key, inst)
            engine.persist_cycle(key, inst)


# ================== CHECK BASE FILL ==================

def check_base_fill(key, inst):
    """Моніторинг очікування базового ліміту."""
    from grid_bot import engine

    if inst["status"] != "WAITING_BASE_FILL":
        return

    sym = inst["symbol"]
    pidx = _pidx(inst)
    c = inst["cycle"]

    pos, actual_pidx = _find_position_with_fallback(sym, pidx, key=key)
    if actual_pidx is not None:
        inst["actual_pidx"] = actual_pidx
    engine.cache_position(inst, key, pos)

    if pos and float(pos.get("size", 0)) > 0:
        c["base_filled"] = True
        c["avg_price"] = float(pos.get("avgPrice", c.get("p1", 0)))
        c["total_qty"] = float(pos.get("size", c.get("base_qty", 0)))
        if not c.get("safety_levels"):
            safety.recalc_safety_levels(inst, key)
        add_grid_log(
            f"[{key}] Базовий ордер виконано: {c['total_qty']} @ {c['avg_price']}",
            "cycle", key
        )
        build_grid_after_base(key, inst)
        engine.persist_cycle(key, inst)
        return

    max_drift_pct = float(inst["settings"].get("base_limit_max_drift_pct", 0.2) or 0)
    base_limit_price = float(c.get("p1") or 0)
    if base_limit_price > 0 and max_drift_pct > 0:
        current_price = engine.get_price(sym)
        if current_price > 0:
            d = inst["direction"]
            if d == "SHORT":
                drift_pct = (base_limit_price - current_price) / base_limit_price * 100
            else:
                drift_pct = (current_price - base_limit_price) / base_limit_price * 100
            if drift_pct > max_drift_pct:
                add_grid_log(
                    f"[{key}] Ціна відійшла на {drift_pct:.2f}% від ліміту {base_limit_price} "
                    f"(порог {max_drift_pct}%) — переставляємо",
                    "cycle", key
                )
                reposition_base_limit(key, inst)
                return

    orders = exchange.get_open_orders(sym, position_idx=pidx, key=key)
    if _find_base_open(orders, c, inst):
        return

    execs = exchange.get_executions(sym, limit=50, position_idx=None, key=key)
    min_ts_ms = _cycle_started_ms(inst)
    base_exec = _find_base_exec(execs, c, inst, min_ts_ms=min_ts_ms)
    if base_exec:
        add_grid_log(
            f"[{key}] Базовий ліміт виконано, позиції вже немає — фіксуємо закриття циклу",
            "cycle", key
        )
        reason = determine_close_reason_typed(inst)
        on_cycle_closed(key, inst, close_reason=reason)
        return

    wait_started = float(c.get("wait_started") or 0)
    if wait_started > 0 and (time.time() - wait_started) > BASE_FILL_TIMEOUT_SEC:
        add_grid_log(
            f"[{key}] Базовий ліміт не знайдено ні в ордерах, ні у виконаннях за "
            f"{BASE_FILL_TIMEOUT_SEC}с — скидаємо цикл",
            "cycle", key
        )
        exchange.cancel_all_orders(sym, key=key)
        inst["status"] = "IDLE"
        inst["paused"] = True
        engine.cache_position(inst, key, None)
        storage.delete_cycle(key)


# ================== CLOSE REASON ==================

def determine_close_reason_typed(inst):
    """
    Визначає причину закриття позиції: "TP" | "SL" | "UNKNOWN".
    Фільтрує виконання по started_at (тільки поточний цикл).
    """
    sym = inst["symbol"]
    c = inst["cycle"]
    pidx = _pidx(inst)
    close_side = _close_side(inst)
    min_ts_ms = _cycle_started_ms(inst)

    try:
        execs = exchange.get_executions(sym, limit=30, position_idx=pidx)
        if not execs:
            return "UNKNOWN"
        for ex in reversed(execs):
            try:
                et = int(ex.get("execTime", 0))
            except Exception:
                et = 0
            if min_ts_ms and et < min_ts_ms:
                continue
            if ex.get("side") == close_side:
                price = float(ex.get("execPrice", 0))
                tp = float(c.get("tp") or 0)
                sl = float(c.get("sl") or 0)
                is_short = inst["direction"] == "SHORT"
                if tp > 0:
                    if is_short and price <= tp * 1.005:
                        return "TP"
                    if not is_short and price >= tp * 0.995:
                        return "TP"
                if sl > 0:
                    if is_short and price >= sl * 0.995:
                        return "SL"
                    if not is_short and price <= sl * 1.005:
                        return "SL"
                return "UNKNOWN"
    except Exception:
        pass
    return "UNKNOWN"


# ================== PNL ==================

def get_exchange_pnl(sym, direction, since_ts_ms=None, total_qty=None):
    try:
        records = exchange.get_closed_pnl(sym, limit=50)
        if not records:
            return None
        now_ms = int(time.time() * 1000)
        cutoff_ms = since_ts_ms if since_ts_ms else (now_ms - 3 * 60 * 1000)
        total_pnl = 0.0
        found = 0
        for rec in records:
            try:
                updated_ms = int(rec.get("updatedTime", 0))
                if updated_ms < cutoff_ms:
                    continue
                if total_qty and total_qty > 0:
                    rec_qty = float(rec.get("qty", 0) or rec.get("closedSize", 0))
                    if rec_qty > 0 and abs(rec_qty - total_qty) > total_qty * 0.15:
                        continue
                total_pnl += float(rec.get("closedPnl", 0))
                found += 1
            except Exception:
                continue
        if found > 0:
            return round(total_pnl, 2)
        return None
    except Exception as e:
        add_grid_log(f"Помилка get_exchange_pnl {sym}: {e}", "api")
        return None


# ================== CLOSE CYCLE ==================

def on_cycle_closed(key, inst, close_reason="TP", since_ts_ms=None):
    """
    Закриття циклу:
    - cancel_all_orders
    - PnL з біржі або з балансу
    - CLOSE маркер
    - history запис з trade_id
    - stats оновлення
    - статус: SL → PAUSED, TP/UNKNOWN → WAITING_TRAILING (продовжить через pause_sec)
    """
    from grid_bot import engine

    s = inst["settings"]
    c = inst["cycle"]
    sym = inst["symbol"]
    d = inst["direction"]
    pidx = _pidx(inst)

    exchange.cancel_all_orders(sym, key=key)

    balance_start = float(c.get("balance_start") or 0)
    balance_end = engine.get_balance()
    total_qty = float(c.get("total_qty") or 0)

    exchange_pnl = get_exchange_pnl(sym, d, since_ts_ms, total_qty)
    if exchange_pnl is not None:
        pnl = exchange_pnl
        pnl_source = "exchange"
    else:
        pnl = balance_end - balance_start
        pnl_source = "calc"
        add_grid_log(
            f"[{key}] PnL з біржі не знайдено (get_closed_pnl), використовуємо розрахунок: ${pnl:+.2f}",
            "cycle", key
        )

    pnl_pct = (pnl / balance_start * 100) if balance_start > 0 else 0
    reason = close_reason if close_reason in ("TP", "SL") else "UNKNOWN"

    add_grid_log(
        f"[{key}] Цикл #{inst.get('cycle_id', 0)} (trade_id={c.get('trade_id')}) "
        f"закрито ({reason}) — PnL=${pnl:+.2f} ({pnl_source}), "
        f"баланс ${balance_start:.2f} → ${balance_end:.2f}",
        "cycle", key
    )

    # exit_ts / exit_price з виконання закриття (в межах циклу)
    exit_ts = int(time.time())
    exit_price = float((c.get("tp") if reason == "TP" else c.get("sl")) or 0)
    try:
        execs_c = exchange.get_executions(sym, limit=30, position_idx=pidx)
        close_side_c = _close_side(inst)
        min_ts_ms = _cycle_started_ms(inst)
        close_execs = []
        for ex in execs_c:
            try:
                et = int(ex.get("execTime", 0))
            except Exception:
                et = 0
            if min_ts_ms and et < min_ts_ms:
                continue
            if ex.get("side") == close_side_c:
                close_execs.append(ex)
        if close_execs:
            close_execs.sort(key=lambda ex: int(ex.get("execTime", 0)), reverse=True)
            ce = close_execs[0]
            et = int(ce.get("execTime", 0)) // 1000
            ep = float(ce.get("execPrice", 0) or 0)
            if et > 0:
                exit_ts = et
            if ep > 0:
                exit_price = ep
    except Exception:
        pass

    _record_close_marker(key, inst, exit_ts, exit_price, reason, pnl=round(pnl, 2))

    record = {
        "key": key,
        "cycle_id": inst.get("cycle_id", 0),
        "trade_id": c.get("trade_id") or inst.get("trade_id"),
        "symbol": sym,
        "direction": d,
        "p1": c.get("p1", 0),
        "avg_price": c.get("avg_price", 0),
        "tp": c.get("tp", 0),
        "sl": c.get("sl", 0),
        "filled_safety": len(c.get("filled_safety") or []),
        "base_qty": c.get("base_qty", 0),
        "total_qty": total_qty,
        "pnl": round(pnl, 2),
        "pnl_pct": round(pnl_pct, 2),
        "pnl_source": pnl_source,
        "balance_before": round(balance_start, 2),
        "balance_after": round(balance_end, 2),
        "reason": reason,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "entry_ts": c.get("entry_ts", 0),
        "entry_price": c.get("entry_price", 0),
        "safety_fills": list(c.get("safety_fills") or []),
        "exit_ts": exit_ts,
        "exit_price": exit_price,
        "exit_reason": reason,
    }
    storage.append_history(record)

    stats = storage.load_stats(force=True)
    stats["total_cycles"] = int(stats.get("total_cycles", 0)) + 1
    stats["closed_cycles"] = int(stats.get("closed_cycles", 0)) + 1
    if pnl >= 0:
        stats["wins"] = int(stats.get("wins", 0)) + 1
    else:
        stats["losses"] = int(stats.get("losses", 0)) + 1
    stats["total_pnl"] = round(float(stats.get("total_pnl", 0)) + pnl, 2)

    bc = stats.get("best_cycle")
    if not bc or pnl > bc.get("pnl", 0):
        stats["best_cycle"] = {"key": key, "pnl": round(pnl, 2), "time": record["time"]}
    wc = stats.get("worst_cycle")
    if not wc or pnl < wc.get("pnl", 0):
        stats["worst_cycle"] = {"key": key, "pnl": round(pnl, 2), "time": record["time"]}

    per = stats.setdefault("per_symbol", {})
    ps = per.setdefault(key, {"cycles": 0, "wins": 0, "pnl": 0.0})
    ps["cycles"] = int(ps.get("cycles", 0)) + 1
    if pnl >= 0:
        ps["wins"] = int(ps.get("wins", 0)) + 1
    ps["pnl"] = round(float(ps.get("pnl", 0)) + pnl, 2)

    storage.save_stats(stats)

    grid_state["stats"] = stats
    hist = grid_state.get("history")
    if not isinstance(hist, list):
        hist = []
    hist.append(record)
    if len(hist) > 200:
        hist = hist[-200:]
    grid_state["history"] = hist
    engine.cache_position(inst, key, None)

    storage.delete_cycle(key)

    if reason == "SL":
        inst["status"] = "PAUSED"
        inst["paused"] = True
    else:
        inst["status"] = "WAITING_TRAILING"
        inst["trailing_until"] = time.time() + s["pause_sec"]


def check_trailing(key, inst):
    from grid_bot import engine

    if inst["status"] != "WAITING_TRAILING":
        return
    if time.time() >= inst.get("trailing_until", 0):
        inst["status"] = "IDLE"
        start_new_cycle_for(key, inst)
        engine.persist_cycle(key, inst)


# ================== REPOSITION ==================

def reposition_base_limit(key, inst):
    from grid_bot import engine

    s = inst["settings"]
    sym = inst["symbol"]
    pidx = _pidx(inst)
    c = inst["cycle"]
    d = inst["direction"]
    old_p1 = float(c.get("p1") or 0)

    exchange.cancel_all_orders(sym, key=key)
    c["safety_order_ids"] = [None] * len(c.get("safety_levels") or [])
    c["active_safety_indices"] = []

    pos = exchange.get_position(sym, position_idx=pidx, key=key)
    if pos and float(pos.get("size", 0)) > 0:
        c["base_filled"] = True
        c["avg_price"] = float(pos.get("avgPrice", c.get("p1", 0)))
        c["total_qty"] = float(pos.get("size", c.get("base_qty", 0)))
        if not c.get("safety_levels"):
            safety.recalc_safety_levels(inst, key)
        add_grid_log(
            f"[{key}] Позиція з'явилась під час перестановки ліміту — обробляємо як звичайне виконання",
            "cycle", key
        )
        build_grid_after_base(key, inst)
        engine.persist_cycle(key, inst)
        return False

    new_price = engine.get_price(sym)
    if new_price <= 0:
        add_grid_log(f"[{key}] Не вдалося отримати ціну для перестановки ліміту", "cycle", key)
        return False

    p1 = calc.round_price(new_price, inst["tick_size"])
    safety_levels = calc.calc_safety_levels(p1, s["step_pct"], s["safety_count"], inst["tick_size"], d)
    base_qty_raw = calc.calc_base_qty(
        engine.get_balance(), s["risk_pct"], p1, s["sl_pct"], safety_levels, s["multiplier"], direction=d
    )
    base_qty = calc.round_down(base_qty_raw, inst["qty_step"])
    safety_qtys = calc.calc_safety_qtys(base_qty, s["multiplier"], s["safety_count"], inst["qty_step"])
    sl_price = None if s["no_sl"] else calc.calc_sl(p1, s["sl_pct"], d)

    base_side = _base_side(inst)
    order_id = exchange.place_limit_order(sym, base_side, base_qty, p1, position_idx=pidx, key=key)
    if not order_id:
        add_grid_log(f"[{key}] Не вдалося виставити новий базовий ліміт @ {p1}", "cycle", key)
        return False

    c["p1"] = p1
    c["base_qty"] = base_qty
    c["safety_levels"] = safety_levels
    c["safety_qtys"] = safety_qtys
    c["safety_order_ids"] = [None] * len(safety_levels)
    c["active_safety_indices"] = []
    c["filled_safety"] = []
    c["avg_price"] = 0.0
    c["tp"] = 0.0
    c["sl"] = sl_price or 0.0
    c["base_order_id"] = order_id
    c["base_filled"] = False
    c["total_qty"] = 0.0
    c["wait_started"] = time.time()
    c["entry_ts"] = 0
    c["entry_price"] = 0.0
    c["safety_fills"] = []

    inst["last_price"] = p1
    grid_state.setdefault("last_prices", {})[sym] = p1

    add_grid_log(
        f"[{key}] Переставлено базовий ліміт: P1 {old_p1} → {p1}, "
        f"base={base_qty}, safety={safety_levels}, SL={sl_price}, orderId={order_id[:8]}...",
        "cycle", key
    )

    engine.persist_cycle(key, inst)
    return True


# ================== CLOSE FIRST (примусово) ==================

def close_first(key):
    from grid_bot import engine

    inst = grid_state["instances"].get(key)
    if not inst:
        return
    sym = inst["symbol"]
    pidx = _pidx(inst)
    exchange.cancel_all_orders(sym, key=key)
    pos = exchange.get_position(sym, position_idx=pidx, key=key)
    if pos and float(pos.get("size", 0)) > 0:
        exchange.place_market_order(
            sym, _close_side(inst), float(pos.get("size", 0)),
            reduce_only=True, position_idx=pidx, key=key
        )
    inst["cycle"] = new_instance(key, inst["settings"])["cycle"]
    inst["status"] = "IDLE"
    inst["paused"] = True
    engine.cache_position(inst, key, None)
    storage.delete_cycle(key)
    add_grid_log(f"[{key}] Позицію закрито, цикл скинуто", "system", key)
