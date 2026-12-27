"""
grid_bot/recovery.py — відновлення стану після рестарту Render або обриву зв'язку.

Містить:
- recover_all         — головна функція recovery (Case A/B/C/D/E)
- maybe_retry_recovery — повторні спроби, якщо Диск не відповів
"""

import time

from grid_bot.state import grid_state, add_grid_log
from grid_bot import cycle
from grid_bot import safety
from grid_bot import storage
from grid_bot import exchange

RECOVERY_RETRY_INTERVAL_SEC = 20
RECOVERY_MAX_RETRIES = 300


def recover_all():
    """
    Головна функція recovery.

    Алгоритм:
    1. Отримати список ключів з Диска (list_instance_keys).
    2. Завантажити кожен інстанс і цикл (ensure_instance_loaded).
    3. Визначити активні (з позицією, ордером або fill).
    4. Для кожного активного:
       - перевірити safety-напрямок;
       - отримати позицію з біржі;
       - Case A: позиція є → RUNNING, build_grid_after_base;
       - Case B: позиції немає, але був fill → on_cycle_closed;
       - Case C: базовий ліміт висить → WAITING_BASE_FILL;
       - Case D: базовий виконано → on_cycle_closed;
       - Case E: нічого немає → скинути цикл, IDLE.
    5. Встановити recovery_done = True.
    """
    from grid_bot import engine

    # Запобігаємо одночасному запуску recovery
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
                # Case A: позиція є — відновлюємо RUNNING
                size = float(pos.get("size", 0))
                avg = float(pos.get("avgPrice", 0))
                c["total_qty"] = size
                c["avg_price"] = avg
                c["base_filled"] = True
                inst["status"] = "RUNNING"
                add_grid_log(
                    f"[{k}] Відновлено активний цикл: size={size}, avg={avg}",
                    "recovery", k
                )
                cycle.build_grid_after_base(k, inst)
                engine.persist_cycle(k, inst)
                continue

            was_filled = bool(c.get("base_filled")) or float(c.get("total_qty", 0)) > 0
            if was_filled:
                # Case B: був fill, але позиції немає — закриваємо цикл
                by_sl = cycle.determine_close_reason(inst)
                add_grid_log(
                    f"[{k}] Позицію закрито, поки бот не працював "
                    f"({'SL' if by_sl else 'TP'}) — фіксуємо результат і скидаємо цикл",
                    "recovery", k
                )
                started_at = float(c.get("started_at") or 0)
                since_ts_ms = int(started_at * 1000) if started_at > 0 else None
                cycle.on_cycle_closed(k, inst, by_sl=by_sl, since_ts_ms=since_ts_ms)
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

            execs = exchange.get_executions(sym, limit=30, position_idx=pidx, key=k)
            base_exec = cycle._find_base_exec(execs, c, inst)
            if base_exec:
                # Case D: базовий виконано, позиції немає
                by_sl = cycle.determine_close_reason(inst)
                add_grid_log(
                    f"[{k}] Базовий ордер виконано, позиції немає — фіксуємо закриття циклу",
                    "recovery", k
                )
                started_at = float(c.get("started_at") or 0)
                since_ts_ms = int(started_at * 1000) if started_at > 0 else None
                cycle.on_cycle_closed(k, inst, by_sl=by_sl, since_ts_ms=since_ts_ms)
                continue

            # Case E: нічого немає — скидаємо цикл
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
    """
    Якщо інстансів у пам'яті 0 (Диск не відповів при старті) —
    кожні 20 с повторювати recover_all(). До 300 спроб.
    """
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
