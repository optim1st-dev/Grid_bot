"""
grid_bot/recovery.py — відновлення стану після рестарту Render / обриву зв'язку.

Case A (позиція є):
- синхронізує trade_id (якщо порожній — генерує)
- записує OPEN маркер (час базового виконання в межах циклу, ціна = avgPrice)
- записує SAFETY маркери для вже заповнених safety (тільки в межах циклу)
- зіставляє відкриті лімітні ордери зі збереженими safety_order_ids
- виставляє решту safety

Case B/D (позиції немає, але був fill):
- determine_close_reason_typed → on_cycle_closed(close_reason=reason)

v1.07:
- використовує trade_id для маркерів
- усі читання executions з фільтром по started_at
- UNKNOWN close_reason → WAITING_TRAILING (не PAUSED)
"""

import time

from grid_bot.state import grid_state, add_grid_log
from grid_bot import cycle
from grid_bot import safety
from grid_bot import storage
from grid_bot import exchange
from grid_bot import markers as markers_mod

RECOVERY_RETRY_INTERVAL_SEC = 20
RECOVERY_MAX_RETRIES = 300


def recover_all():
    from grid_bot import engine

    if grid_state.get("_recovery_in_progress"):
        return
    grid_state["_recovery_in_progress"] = True

    try:
        grid_state["recovery_retries"] = grid_state.get("recovery_retries", 0) + 1

        keys = storage.list_instance_keys()
        if not keys:
            try:
                from core.google_drive import get_last_error
                err = get_last_error()
                if err:
                    add_grid_log(f"Drive error: {err}", "recovery")
            except Exception:
                pass

        active_keys_with_cycle = []
        loaded = 0

        for k in keys:
            inst = engine.ensure_instance_loaded(k)
            if not inst:
                continue
            loaded += 1
            c = inst["cycle"]
            has_state = (
                c.get("total_qty", 0) > 0
                or c.get("base_order_id")
                or c.get("base_filled")
            )
            if has_state:
                active_keys_with_cycle.append(k)

        for k in active_keys_with_cycle:
            inst = grid_state["instances"][k]
            sym = inst["symbol"]
            pidx = engine.pidx(inst)
            c = inst["cycle"]

            # гарантуємо trade_id (для старих циклів — генеруємо)
            cycle._ensure_trade_id(k, inst)

            p1 = float(c.get("p1") or 0)
            if p1 > 0 and not safety.valid_safety_direction(
                inst["direction"], p1, c.get("safety_levels") or []
            ):
                safety.recalc_safety_levels(inst, k)

            pos, actual_pidx = cycle._find_position_with_fallback(sym, pidx, key=k)
            if actual_pidx is not None:
                inst["actual_pidx"] = actual_pidx
            engine.cache_position(inst, k, pos)

            if pos and float(pos.get("size", 0)) > 0:
                # ==================================================
                # Case A: позиція є — відновлюємо RUNNING
                # ==================================================
                size = float(pos.get("size", 0))
                avg = float(pos.get("avgPrice", 0))
                c["total_qty"] = size
                c["avg_price"] = avg
                c["base_filled"] = True

                # 1) filled_safety по розміру позиції
                filled = []
                base_qty_c = float(c.get("base_qty") or 0)
                safety_qtys_c = c.get("safety_qtys") or []
                if base_qty_c > 0 and size > base_qty_c + 1e-9:
                    cum = base_qty_c
                    for i in range(len(safety_qtys_c)):
                        cum += safety_qtys_c[i]
                        if size >= cum - 1e-9:
                            filled.append(i)
                        else:
                            break
                c["filled_safety"] = filled

                # 2) Зіставити з відкритими лімітними ордерами
                orders = exchange.get_open_orders(sym, position_idx=pidx, key=k)
                safety_levels_c = c.get("safety_levels") or []
                safety_ids_saved = c.get("safety_order_ids") or []
                base_side_local = "Sell" if inst["direction"] == "SHORT" else "Buy"

                orders_by_id = {}
                for o in orders:
                    oid = o.get("orderId")
                    if oid:
                        orders_by_id[oid] = o

                new_safety_ids = [None] * len(safety_levels_c)
                active = []

                # 2a) по збережених id
                for i in range(min(len(safety_levels_c), len(safety_ids_saved))):
                    if i in filled:
                        continue
                    oid = safety_ids_saved[i]
                    if oid and oid in orders_by_id:
                        new_safety_ids[i] = oid
                        active.append(i)

                # 2b) по ціні+qty
                used_order_ids = set(x for x in new_safety_ids if x)
                for i in range(len(safety_levels_c)):
                    if i in filled or i in active:
                        continue
                    if i >= len(safety_qtys_c):
                        continue
                    qty_i = safety_qtys_c[i]
                    lvl_i = float(safety_levels_c[i])
                    if qty_i <= 0:
                        continue
                    for o in orders:
                        oid = o.get("orderId")
                        if not oid or oid in used_order_ids:
                            continue
                        if o.get("orderType") != "Limit" or o.get("reduceOnly"):
                            continue
                        if o.get("side") != base_side_local:
                            continue
                        try:
                            oq = float(o.get("qty", 0))
                            op = float(o.get("price", 0))
                            if abs(oq - qty_i) > max(1e-6, qty_i * 0.05):
                                continue
                            if abs(op - lvl_i) / max(lvl_i, 1e-9) > 0.001:
                                continue
                            new_safety_ids[i] = oid
                            used_order_ids.add(oid)
                            active.append(i)
                            break
                        except Exception:
                            pass

                active.sort()
                c["safety_order_ids"] = new_safety_ids
                c["active_safety_indices"] = active

                # 3) Виконання (executions) для OPEN і SAFETY маркерів
                try:
                    execs_all = exchange.get_executions(sym, limit=100, position_idx=None, key=k)
                except Exception:
                    execs_all = []
                min_ts_ms = cycle._cycle_started_ms(inst)

                # 3a) OPEN маркер — з часом базового виконання
                base_exec_obj = None
                try:
                    base_exec_obj = cycle._find_base_exec(execs_all, c, inst, min_ts_ms=min_ts_ms)
                except Exception:
                    base_exec_obj = None
                cycle._record_open_marker(k, inst, pos, base_exec_obj)

                # 3b) SAFETY маркери для filled
                if filled:
                    ids_sf = c.get("safety_order_ids") or []
                    for i in filled:
                        oid = ids_sf[i] if i < len(ids_sf) else None
                        if not oid:
                            continue
                        for ex in execs_all:
                            try:
                                et = int(ex.get("execTime", 0))
                            except Exception:
                                et = 0
                            if min_ts_ms and et < min_ts_ms:
                                continue
                            if ex.get("orderId") == oid:
                                cycle._record_safety_marker(k, inst, i, ex)
                                break

                    # Оновити safety_fills для history (якщо пусто)
                    if not c.get("safety_fills"):
                        sf_list = []
                        ids_sf2 = c.get("safety_order_ids") or []
                        slv2 = c.get("safety_levels") or []
                        sq2 = c.get("safety_qtys") or []
                        for i in filled:
                            oid = ids_sf2[i] if i < len(ids_sf2) else None
                            sf_ts = 0
                            sf_price = float(slv2[i]) if i < len(slv2) else 0
                            sf_qty = float(sq2[i]) if i < len(sq2) else 0
                            if oid:
                                for ex in execs_all:
                                    try:
                                        et = int(ex.get("execTime", 0))
                                    except Exception:
                                        et = 0
                                    if min_ts_ms and et < min_ts_ms:
                                        continue
                                    if ex.get("orderId") == oid:
                                        sf_ts = et // 1000
                                        sf_price = float(ex.get("execPrice", sf_price) or sf_price)
                                        sf_qty = float(ex.get("execQty", sf_qty) or sf_qty)
                                        break
                            sf_list.append({
                                "i": i, "ts": sf_ts,
                                "price": sf_price, "qty": sf_qty,
                            })
                        c["safety_fills"] = sf_list

                inst["status"] = "RUNNING"
                add_grid_log(
                    f"[{k}] Відновлено активний цикл (trade_id={c.get('trade_id')}): "
                    f"size={size}, avg={avg}, filled_safety={filled}, active_safety={active}",
                    "recovery", k
                )
                cycle.build_grid_after_base(k, inst)
                engine.persist_cycle(k, inst)
                continue

            # ==================================================
            # Позиції немає
            # ==================================================
            was_filled = bool(c.get("base_filled")) or float(c.get("total_qty", 0)) > 0
            if was_filled:
                # Case B: був fill, позиції немає — закрито поки бот спав
                reason = cycle.determine_close_reason_typed(inst)
                add_grid_log(
                    f"[{k}] Позицію закрито, поки бот не працював ({reason}) — "
                    f"фіксуємо результат",
                    "recovery", k
                )
                started_at = float(c.get("started_at") or 0)
                since_ts_ms = int(started_at * 1000) if started_at > 0 else None
                cycle.on_cycle_closed(k, inst, close_reason=reason, since_ts_ms=since_ts_ms)
                continue

            orders = exchange.get_open_orders(sym, position_idx=pidx, key=k)
            if cycle._find_base_open(orders, c, inst):
                # Case C: базовий ліміт висить
                inst["status"] = "WAITING_BASE_FILL"
                add_grid_log(
                    f"[{k}] Відновлено очікування базового ліміту",
                    "recovery", k
                )
                continue

            execs = exchange.get_executions(sym, limit=50, position_idx=pidx, key=k)
            min_ts_ms = cycle._cycle_started_ms(inst)
            base_exec = cycle._find_base_exec(execs, c, inst, min_ts_ms=min_ts_ms)
            if base_exec:
                # Case D: базовий виконано, позиції немає
                reason = cycle.determine_close_reason_typed(inst)
                add_grid_log(
                    f"[{k}] Базовий ордер виконано, позиції немає ({reason}) — фіксуємо закриття",
                    "recovery", k
                )
                started_at = float(c.get("started_at") or 0)
                since_ts_ms = int(started_at * 1000) if started_at > 0 else None
                cycle.on_cycle_closed(k, inst, close_reason=reason, since_ts_ms=since_ts_ms)
                continue

            # Case E: нічого немає
            add_grid_log(
                f"[{k}] Ні базового ордера, ні позиції, ні виконань — скидаємо цикл",
                "recovery", k
            )
            exchange.cancel_all_orders(sym, key=k)
            inst["status"] = "IDLE"
            inst["paused"] = True
            engine.cache_position(inst, k, None)
            storage.delete_cycle(k)

        add_grid_log(
            f"Recovery: інстансів {loaded}, активних {engine.count_active()} "
            f"(ключів на Диску: {len(keys)})",
            "recovery"
        )
        grid_state["recovery_done"] = True
    finally:
        grid_state["_recovery_in_progress"] = False


def maybe_retry_recovery():
    """Якщо інстансів у пам'яті 0 — повторювати recovery до 300 разів."""
    if grid_state["instances"]:
        return
    retries = grid_state.get("recovery_retries", 0)
    if retries >= RECOVERY_MAX_RETRIES:
        return
    now = time.time()
    last = grid_state.get("last_recovery_retry", 0)
    if now - last < RECOVERY_RETRY_INTERVAL_SEC:
        return
    grid_state["last_recovery_retry"] = now
    try:
        recover_all()
    except Exception as e:
        add_grid_log(f"Помилка повторного recovery: {e}", "recovery")
