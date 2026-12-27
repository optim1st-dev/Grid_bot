"""
grid_bot/engine.py — оркестрація Grid Bot.

Містить:
- константи MAX_ACTIVE_BOTS, INACTIVE_STATUSES, BASE_FILL_TIMEOUT_SEC,
  RECOVERY_RETRY_INTERVAL_SEC, RECOVERY_MAX_RETRIES
- хелпери get_balance, get_price, pidx, base_side, close_side, count_active
- cache_position, persist_cycle, load_cycle_into_instance
- ensure_instance_loaded
- create_instance, delete_instance, set_active
- start_instance, pause_instance, stop_instance
- tick_all
- flush_logs
- engine_loop
- ensure_engine_started
"""

import time
import threading

from grid_bot.state import (
    grid_state, new_instance, split_key, add_grid_log,
    LOGS_FLUSH_SEC, LOGS_LIMIT,
)
from grid_bot import cycle
from grid_bot import safety
from grid_bot import recovery
from grid_bot import storage
from grid_bot import exchange
from core import account as core_account

MAX_ACTIVE_BOTS = 10
INACTIVE_STATUSES = ("IDLE",)
BASE_FILL_TIMEOUT_SEC = 60
RECOVERY_RETRY_INTERVAL_SEC = 20
RECOVERY_MAX_RETRIES = 300

_engine_lock = threading.RLock()


def get_balance():
    """Обгортка над core.account.get_balance()."""
    return core_account.get_balance()


def get_price(symbol):
    """Обгортка над exchange.get_ticker_price(symbol)."""
    price = exchange.get_ticker_price(symbol)
    if price > 0:
        return price
    return 0.0


def pidx(inst):
    """Повертає positionIdx: actual_pidx з біржі або 2 (SHORT) / 1 (LONG)."""
    actual = inst.get("actual_pidx")
    if actual is not None:
        try:
            return int(actual)
        except Exception:
            pass
    return 2 if inst["direction"] == "SHORT" else 1


def base_side(inst):
    """SHORT → 'Sell', LONG → 'Buy'."""
    return "Sell" if inst["direction"] == "SHORT" else "Buy"


def close_side(inst):
    """SHORT → 'Buy', LONG → 'Sell'."""
    return "Buy" if inst["direction"] == "SHORT" else "Sell"


def count_active():
    """Кількість активних ботів (не IDLE)."""
    return sum(
        1 for inst in list(grid_state["instances"].values())
        if inst["status"] not in INACTIVE_STATUSES
    )


def cache_position(inst, key, pos):
    """
    Кешує позицію для UI (size, avg, pnl).
    Оновлює inst["last_price"] і grid_state["last_prices"].
    """
    if pos and float(pos.get("size", 0)) > 0:
        data = {
            "size": float(pos.get("size", 0)),
            "avg": float(pos.get("avgPrice", 0)),
            "pnl": round(float(pos.get("unrealisedPnl", 0)), 2),
        }
        mark = float(pos.get("markPrice", 0) or 0)
        if mark > 0:
            inst["last_price"] = mark
            grid_state.setdefault("last_prices", {})[inst["symbol"]] = mark
    else:
        data = None
    inst["position_cache"] = data
    inst["position_cache_ts"] = time.time()
    grid_state.setdefault("positions_cache", {})[key] = data


def persist_cycle(key, inst):
    """Зберігає поточний цикл на Диск."""
    c = dict(inst["cycle"])
    c["paused"] = bool(inst.get("paused"))
    c["cycle_id"] = inst.get("cycle_id", 0)
    storage.save_cycle(key, c)


def load_cycle_into_instance(key, inst, cycle_dict):
    """Відновлює поля циклу з Диска в inst["cycle"]."""
    if not isinstance(cycle_dict, dict):
        return
    c = inst["cycle"]
    for k in c.keys():
        if k in cycle_dict:
            c[k] = cycle_dict[k]
    if "paused" in cycle_dict:
        inst["paused"] = bool(cycle_dict["paused"])
    cid = cycle_dict.get("cycle_id")
    if cid:
        inst["cycle_id"] = int(cid)
    else:
        inst["cycle_id"] = inst.get("cycle_id") or 0


def ensure_instance_loaded(key):
    """
    Якщо інстансу немає в пам'яті — завантажує з Диска.
    Визначає статус (RUNNING / WAITING_BASE_FILL / IDLE).
    """
    k = (key or "").strip().upper()
    if not k:
        return None
    if storage.is_deleted(k):
        return None
    if k in grid_state["instances"]:
        return grid_state["instances"][k]

    settings = storage.load_settings(k)
    sym, direction = split_key(k)
    if direction in ("LONG", "SHORT"):
        settings["direction"] = direction

    inst = new_instance(k, settings)
    if direction in ("LONG", "SHORT"):
        inst["direction"] = direction
        inst["settings"]["direction"] = direction

    cyc = storage.load_cycle(k)
    if cyc:
        load_cycle_into_instance(k, inst, cyc)
        p1 = float(inst["cycle"].get("p1") or 0)
        levels = inst["cycle"].get("safety_levels") or []
        if p1 > 0 and not safety.valid_safety_direction(inst["direction"], p1, levels):
            safety.recalc_safety_levels(inst, k)

        if inst["cycle"].get("total_qty", 0) > 0:
            inst["status"] = "RUNNING"
        elif inst["cycle"].get("base_order_id") or inst["cycle"].get("base_filled"):
            inst["status"] = "WAITING_BASE_FILL"
        else:
            inst["status"] = "IDLE"
    else:
        inst["status"] = "IDLE"

    grid_state["instances"][k] = inst
    return inst


def create_instance(key):
    """
    Створює новий інстанс. Валідує ключ.
    Повертає (ok, msg).
    """
    with _engine_lock:
        k = (key or "").strip().upper()
        sym, direction = split_key(k)
        if not sym or direction not in ("LONG", "SHORT"):
            return False, "Ключ має бути у форматі SYMBOL_LONG або SYMBOL_SHORT"
        if k in grid_state["instances"]:
            return False, "Інстанс уже існує"

        ok = storage.create_instance(k)
        if not ok:
            return False, "Не вдалося створити файл налаштувань"

        settings = storage.load_settings(k)
        settings["direction"] = direction
        inst = new_instance(k, settings)
        inst["direction"] = direction
        grid_state["instances"][k] = inst
        grid_state["recovery_retries"] = 0
        add_grid_log(f"Створено інстанс {k}", "system", k)
        return True, k


def delete_instance(key):
    """Видаляє інстанс (тільки якщо IDLE)."""
    with _engine_lock:
        k = (key or "").strip().upper()
        if not k:
            return False

        inst = grid_state["instances"].get(k)
        if inst and inst["status"] not in INACTIVE_STATUSES:
            return False

        storage.delete_instance(k)
        grid_state["instances"].pop(k, None)
        grid_state.setdefault("positions_cache", {}).pop(k, None)
        grid_state["recovery_retries"] = 0

        if grid_state.get("active_key") == k:
            remaining = list(grid_state["instances"].keys())
            new_active = remaining[0] if remaining else None
            grid_state["active_key"] = new_active
            storage.set_active_bot(new_active or "")

        add_grid_log(f"Видалено інстанс {k}", "system", k)
        return True


def set_active(key):
    """Зробити інстанс активним."""
    with _engine_lock:
        k = (key or "").strip().upper()
        if k and (k not in grid_state["instances"] or storage.is_deleted(k)):
            return False
        grid_state["active_key"] = k or None
        storage.set_active_bot(k)
        return True


def start_instance(key):
    """
    Старт/зняти паузу.
    Якщо статус не IDLE — просто знімає паузу.
    Якщо IDLE — перевіряє ліміт MAX_ACTIVE_BOTS і стартує новий цикл.
    """
    with _engine_lock:
        k = (key or "").strip().upper()
        inst = ensure_instance_loaded(k)
        if not inst:
            return False

        if inst["status"] not in INACTIVE_STATUSES:
            inst["paused"] = False
            inst["cycle"]["paused"] = False
            persist_cycle(k, inst)
            add_grid_log(f"[{k}] Знято паузу", "system", k)
            return True

        if count_active() >= MAX_ACTIVE_BOTS:
            add_grid_log(f"[{k}] Ліміт активних ботів ({MAX_ACTIVE_BOTS})", "system", k)
            return False

        ok = cycle.start_new_cycle_for(k, inst)
        if ok:
            inst["paused"] = False
            inst["cycle"]["paused"] = False
            persist_cycle(k, inst)
        return ok


def pause_instance(key):
    """Пауза (цикл продовжує існувати, але не тікає)."""
    with _engine_lock:
        k = (key or "").strip().upper()
        inst = grid_state["instances"].get(k)
        if not inst:
            return
        inst["paused"] = True
        inst["cycle"]["paused"] = True
        persist_cycle(k, inst)
        add_grid_log(f"[{k}] Пауза", "system", k)


def stop_instance(key):
    """Повний стоп: закрити позицію, скасувати ордери, IDLE."""
    with _engine_lock:
        k = (key or "").strip().upper()
        inst = grid_state["instances"].get(k)
        if not inst:
            return
        sym = inst["symbol"]
        pidx_val = pidx(inst)
        exchange.cancel_all_orders(sym, key=k)
        pos = exchange.get_position(sym, position_idx=pidx_val, key=k)
        if pos and float(pos.get("size", 0)) > 0:
            exchange.place_market_order(
                sym, close_side(inst), float(pos.get("size", 0)),
                reduce_only=True, position_idx=pidx_val, key=k
            )
        inst["status"] = "IDLE"
        inst["paused"] = True
        cache_position(inst, k, None)
        storage.delete_cycle(k)
        add_grid_log(f"[{k}] Стоп", "system", k)


def tick_all():
    """
    Один тік для всіх інстансів.

    Алгоритм:
    1. maybe_retry_recovery().
    2. Для кожного (key, inst):
       - якщо paused або status in (IDLE, PAUSED):
         - якщо position_cache_ts > 30 с — оновити кеш позиції
         - continue
       - за статусом: check_position / check_trailing / check_base_fill
       - оновити inst["last_update"]
    """
    with _engine_lock:
        recovery.maybe_retry_recovery()
        now = time.time()
        for key, inst in list(grid_state["instances"].items()):
            status = inst.get("status")
            paused = inst.get("paused")
            try:
                if paused or status in ("IDLE", "PAUSED"):
                    if now - inst.get("position_cache_ts", 0) > 30:
                        pos = exchange.get_position(
                            inst["symbol"], position_idx=pidx(inst), key=key
                        )
                        cache_position(inst, key, pos)
                    continue

                if status == "RUNNING":
                    cycle.check_position(key, inst)
                elif status == "WAITING_TRAILING":
                    cycle.check_trailing(key, inst)
                elif status == "WAITING_BASE_FILL":
                    cycle.check_base_fill(key, inst)

                inst["last_update"] = time.strftime("%H:%M:%S")
            except Exception as e:
                add_grid_log(f"[{key}] Помилка циклу: {e}", "error", key)


def flush_logs(force=False):
    """Зберігає логи на Диск, якщо logs_dirty і минуло LOGS_FLUSH_SEC."""
    now = time.time()
    if not force and (now - grid_state.get("last_logs_flush", 0) < LOGS_FLUSH_SEC):
        return
    if not grid_state.get("logs_dirty"):
        return
    try:
        storage.save_logs(grid_state["logs"])
        grid_state["logs_dirty"] = False
        grid_state["last_logs_flush"] = now
    except Exception:
        pass


def engine_loop():
    """
    Нескінченний цикл двигуна.

    Алгоритм:
    1. Ініціалізація полів grid_state.
    2. Завантаження logs/stats/history з Диска (якщо порожні).
    3. Лог «Grid Bot engine запущено».
    4. recovery.recover_all().
    5. Цикл while grid_state["running"]:
       - tick_all()
       - кожні 45 с — освіжити stats/history
       - flush_logs()
       - оновити last_update
       - sleep(poll_interval)
    """
    grid_state.setdefault("stats", {})
    grid_state.setdefault("history", [])
    grid_state.setdefault("positions_cache", {})
    grid_state.setdefault("last_prices", {})
    grid_state["recovery_done"] = False
    grid_state["recovery_retries"] = 0

    try:
        if not grid_state["logs"]:
            logs = storage.load_logs(force=True)
            if logs:
                grid_state["logs"] = logs[:LOGS_LIMIT]
    except Exception:
        pass
    try:
        grid_state["stats"] = storage.load_stats(force=True)
        grid_state["history"] = storage.load_history(force=True)
    except Exception:
        pass

    add_grid_log("Grid Bot engine запущено", "system")
    try:
        recovery.recover_all()
    except Exception as e:
        add_grid_log(f"Помилка початкового recovery: {e}", "recovery")

    last_refresh = time.time()
    while grid_state["running"]:
        try:
            tick_all()
            now = time.time()
            if now - last_refresh > 45:
                try:
                    grid_state["stats"] = storage.load_stats()
                    grid_state["history"] = storage.load_history()
                except Exception:
                    pass
                last_refresh = now
            flush_logs()
            grid_state["last_update"] = time.strftime("%H:%M:%S")
        except Exception as e:
            add_grid_log(f"Помилка двигуна: {e}", "error")
        time.sleep(grid_state.get("poll_interval", 2))


def ensure_engine_started():
    """Ідемпотентний запуск engine_loop."""
    grid_state.setdefault("stats", {})
    grid_state.setdefault("history", [])
    grid_state.setdefault("positions_cache", {})
    grid_state.setdefault("last_prices", {})
    if not grid_state["loop_started"]:
        grid_state["loop_started"] = True
        grid_state["running"] = True
        t = threading.Thread(target=engine_loop, daemon=True)
        t.start()
