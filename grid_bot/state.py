"""
grid_bot/state.py — глобальний стан Grid Bot, дефолти, логування.

Містить:
- grid_state              — глобальний словник стану
- DEFAULT_SETTINGS        — дефолти налаштувань (без oco_off)
- DEFAULT_STATS           — дефолти агрегату статистики
- DEFAULT_CYCLE           — дефолти циклу
- LOGS_FLUSH_SEC          — інтервал збереження логів (15 с)
- LOGS_LIMIT              — максимум записів у буфері (300)
- split_key(key)          — "SOLUSDT_SHORT" → ("SOLUSDT", "SHORT")
- new_instance(key, settings) — конструктор інстансу
- get_instance(key)       — отримати інстанс за ключем
- add_grid_log(msg, category, key) — додати запис у журнал
"""

import time
from copy import deepcopy

# Глобальний стан Grid Bot
grid_state = {
    "running": False,
    "paused": False,
    "loop_started": False,
    "poll_interval": 2,

    "instances": {},           # key → inst
    "active_key": None,

    "logs": [],
    "logs_dirty": False,
    "last_logs_flush": 0,
    "last_update": "",

    "recovery_done": False,
    "recovery_retries": 0,
    "last_recovery_retry": 0,

    "positions_cache": {},     # key → {size, avg, pnl} | None
    "last_prices": {},         # symbol → price

    "stats": {},
    "history": [],
}

# Дефолти налаштувань (без oco_off — OCO прибрано в v1.00)
DEFAULT_SETTINGS = {
    "direction": "SHORT",
    "leverage": 10,
    "margin_mode": "CROSS",
    "risk_pct": 2.0,
    "step_pct": 1.5,
    "multiplier": 1.5,
    "safety_count": 5,
    "tp_offset_pct": 1.1,
    "sl_pct": 9.8,
    "no_sl": False,
    "pause_sec": 5,
    "base_order_type": "Market",
    "base_limit_price": 0.0,
    "base_limit_max_drift_pct": 0.2,
    "max_active_limits": 3,
    "poll_interval": 2,
}

# Дефолти агрегату статистики
DEFAULT_STATS = {
    "total_cycles": 0,
    "closed_cycles": 0,
    "wins": 0,
    "losses": 0,
    "total_pnl": 0.0,
    "best_cycle": None,
    "worst_cycle": None,
    "per_symbol": {},
}

# Дефолти циклу
DEFAULT_CYCLE = {
    "cycle_id": 0,
    "direction": "SHORT",
    "p1": 0.0,
    "base_qty": 0.0,
    "safety_levels": [],
    "safety_qtys": [],
    "safety_order_ids": [],
    "active_safety_indices": [],
    "filled_safety": [],
    "avg_price": 0.0,
    "tp": 0.0,
    "sl": 0.0,
    "base_order_id": None,
    "base_filled": False,
    "total_qty": 0.0,
    "balance_start": 0.0,
    "paused": True,
    "wait_started": 0,
    "started_at": 0,
}

LOGS_FLUSH_SEC = 15
LOGS_LIMIT = 300


def split_key(key: str):
    """
    Розбирає ключ інстансу.

    "SOLUSDT_SHORT" → ("SOLUSDT", "SHORT")
    "BTCUSDT_LONG"  → ("BTCUSDT", "LONG")
    Якщо суфікс не LONG/SHORT → (key, None).
    """
    k = (key or "").strip().upper()
    parts = k.split("_")
    if len(parts) >= 2 and parts[-1] in ("LONG", "SHORT"):
        return "_".join(parts[:-1]), parts[-1]
    return k, None


def new_instance(key: str, settings: dict = None) -> dict:
    """
    Створює новий інстанс бота.

    Структура:
    - key, symbol, direction
    - settings (злиті з DEFAULT_SETTINGS)
    - cycle (копія DEFAULT_CYCLE)
    - cycle_id, status, paused
    - tick_size, qty_step (дефолти, оновляться з інструментів)
    - actual_pidx, last_price, position_cache, position_cache_ts
    """
    sym, direction = split_key(key)
    direction = direction or "SHORT"

    inst = {
        "key": (key or "").strip().upper(),
        "symbol": sym,
        "direction": direction,
        "settings": deepcopy(DEFAULT_SETTINGS),
        "cycle": deepcopy(DEFAULT_CYCLE),
        "cycle_id": 0,
        "status": "IDLE",
        "paused": True,
        "trailing_until": 0,
        "tick_size": 0.0001,
        "qty_step": 0.001,
        "actual_pidx": None,
        "last_price": 0.0,
        "position_cache": None,
        "position_cache_ts": 0,
        "last_update": "",
    }
    inst["settings"]["direction"] = direction
    inst["cycle"]["direction"] = direction

    if settings:
        inst["settings"].update(settings)
        if settings.get("direction") in ("LONG", "SHORT"):
            inst["direction"] = settings["direction"]

    return inst


def get_instance(key: str):
    """Повертає інстанс за ключем або None."""
    k = (key or "").strip().upper()
    return grid_state["instances"].get(k) if k else None


def add_grid_log(msg: str, category: str = "system", key: str = ""):
    """
    Додає запис у журнал подій Grid Bot.

    Пише на початок grid_state["logs"]:
        {time, category, key, text}
    Обрізає буфер до LOGS_LIMIT.
    Ставить logs_dirty=True (щоб flush_logs зберіг на Диск).
    """
    grid_state["logs"].insert(0, {
        "time": time.strftime("%H:%M:%S"),
        "category": category,
        "key": (key or "").strip().upper(),
        "text": msg,
    })
    if len(grid_state["logs"]) > LOGS_LIMIT:
        grid_state["logs"] = grid_state["logs"][:LOGS_LIMIT]
    grid_state["logs_dirty"] = True
