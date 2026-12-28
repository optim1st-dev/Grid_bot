"""
grid_bot/markers.py — журнал маркерів для графіка + генератор унікальних trade_id.

Зберігає:
- grid_bot/markers.json       — усі маркери (OPEN, SAFETY, CLOSE) для графіка
- grid_bot/trade_counter.json — лічильник торгів per-key (не скидається після рестарту)

Формат trade_id: {KEY}_NNNNNN, наприклад SOLUSDT_SHORT_000001.
Використовується як унікальний ідентифікатор торгівлі замість cycle_id
(cycle_id — локальний лічильник, обнуляється після рестарту і може давати дублі).

Формат запису marker:
{
  "id": "SOLUSDT_SHORT_000001|OPEN",   # trade_id|TYPE[|safety_idx]
  "key": "SOLUSDT_SHORT",
  "symbol": "SOLUSDT",
  "type": "OPEN" | "SAFETY" | "CLOSE",
  "ts": 1735399000,
  "price": 59.1,
  "qty": 0.1,
  "direction": "SHORT",
  "safety_idx": 0,                       # тільки для SAFETY
  "reason": "TP" | "SL" | "UNKNOWN",     # тільки для CLOSE
  "pnl": 0.06,                           # тільки для CLOSE
  "trade_id": "SOLUSDT_SHORT_000001",
  "cycle_id": 4,                         # для сумісності з старими записами
  "time": "2026-12-28 08:24:00"
}
"""

import time
import threading
from core.google_drive import read_json, write_json

MARKERS_PATH = "grid_bot/markers.json"
COUNTER_PATH = "grid_bot/trade_counter.json"

_markers_cache = None
_markers_cache_ts = 0
_CACHE_TTL = 5

_counter_lock = threading.RLock()


def _cache_get():
    global _markers_cache, _markers_cache_ts
    if _markers_cache is None:
        return None
    if time.time() - _markers_cache_ts > _CACHE_TTL:
        return None
    return _markers_cache


def _cache_set(data):
    global _markers_cache, _markers_cache_ts
    _markers_cache = data
    _markers_cache_ts = time.time()


def _cache_clear():
    global _markers_cache, _markers_cache_ts
    _markers_cache = None
    _markers_cache_ts = 0


# ---------- Лічильник trade_id ----------

def _counter_load():
    data = read_json(COUNTER_PATH, default=None)
    if isinstance(data, dict):
        return dict(data)
    return {}


def _counter_save(counter):
    try:
        write_json(COUNTER_PATH, counter or {})
        return True
    except Exception:
        return False


def get_next_trade_id(key):
    """
    Повертає наступний унікальний trade_id формату {KEY}_NNNNNN.

    Лічильник зберігається в trade_counter.json і не скидається після рестарту.
    При першому зверненні для ключа — ініціалізується з максимального cycle_id
    у history.json (щоб не збігтись із уже наявними старими записами).

    Повертає None якщо key порожній.
    """
    k = (key or "").strip().upper()
    if not k:
        return None
    with _counter_lock:
        counter = _counter_load()
        if k not in counter:
            cnt = 0
            try:
                from grid_bot import storage
                hist = storage.load_history(force=False)
                for rec in hist:
                    if (rec.get("key") or "").upper() == k:
                        # якщо в записі вже є trade_id — витягти номер з нього
                        tid = rec.get("trade_id") or ""
                        if tid:
                            try:
                                num_part = tid.rsplit("_", 1)[-1]
                                n = int(num_part)
                                if n > cnt:
                                    cnt = n
                                continue
                            except Exception:
                                pass
                        cid = rec.get("cycle_id") or 0
                        if isinstance(cid, int) and cid > cnt:
                            cnt = cid
            except Exception:
                pass
            counter[k] = cnt
        nxt = int(counter.get(k, 0)) + 1
        counter[k] = nxt
        _counter_save(counter)
        return f"{k}_{nxt:06d}"


def get_trade_counter(key):
    """Повертає поточний лічильник для ключа (без інкременту). Для діагностики."""
    k = (key or "").strip().upper()
    if not k:
        return 0
    with _counter_lock:
        counter = _counter_load()
        return int(counter.get(k, 0))


# ---------- Маркери ----------

def load_markers(force=False):
    """Читає всі маркери з Диска."""
    if not force:
        cached = _cache_get()
        if cached is not None:
            return list(cached)
    try:
        data = read_json(MARKERS_PATH, default=None)
        if isinstance(data, list):
            _cache_set(data)
            return list(data)
    except Exception:
        pass
    _cache_set([])
    return []


def save_markers(markers):
    """Зберігає маркери на Диск (обрізає до 2000)."""
    try:
        if len(markers) > 2000:
            markers = markers[-2000:]
        write_json(MARKERS_PATH, markers)
        _cache_set(markers)
        return True
    except Exception:
        return False


def append_marker(marker):
    """
    Додає маркер, якщо такого id ще немає.
    Повертає True якщо додано, False якщо дубль або помилка.
    """
    mid = marker.get("id")
    if not mid:
        return False
    try:
        markers = load_markers(force=True)
        for m in markers:
            if m.get("id") == mid:
                return False
        markers.append(marker)
        save_markers(markers)
        return True
    except Exception:
        return False


def get_markers_for_symbol(symbol):
    """Всі маркери для конкретного символу (для графіка)."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    markers = load_markers()
    return [m for m in markers if (m.get("symbol") or "").upper() == sym]


def clear_markers_for_key(key):
    """Видаляє всі маркери для конкретного ключа (для діагностики)."""
    k = (key or "").strip().upper()
    if not k:
        return False
    try:
        markers = load_markers(force=True)
        filtered = [m for m in markers if (m.get("key") or "").upper() != k]
        if len(filtered) == len(markers):
            return False
        save_markers(filtered)
        return True
    except Exception:
        return False


# ---------- Міграція з history ----------

def migrate_from_history():
    """
    Одноразова міграція з history.json у markers.json
    (якщо markers.json порожній).

    Старі записи (з cycle_id, без trade_id) отримують id старого формату
    {KEY}|TYPE|{cycle_id} — щоб не конфліктувати з новими записами,
    які використовують {trade_id}|TYPE.
    """
    existing = load_markers(force=True)
    if existing:
        return
    try:
        from grid_bot import storage
        hist = storage.load_history(force=True)
    except Exception:
        return
    if not hist:
        return

    migrated = []
    for rec in hist:
        key = rec.get("key", "")
        sym = rec.get("symbol", "")
        cyc_id = rec.get("cycle_id", 0)
        trade_id = rec.get("trade_id") or ""
        direction = rec.get("direction", "")

        # id_prefix: новий формат якщо є trade_id, інакше — старий
        if trade_id:
            id_open = f"{trade_id}|OPEN"
            id_safety_pfx = f"{trade_id}|SAFETY|"
            id_close = f"{trade_id}|CLOSE"
        else:
            id_open = f"{key}|OPEN|{cyc_id}"
            id_safety_pfx = f"{key}|SAFETY|{cyc_id}|"
            id_close = f"{key}|CLOSE|{cyc_id}"

        entry_ts = int(rec.get("entry_ts") or 0)
        entry_price = float(rec.get("entry_price") or 0)
        if entry_ts > 0 and entry_price > 0:
            migrated.append({
                "id": id_open,
                "key": key,
                "symbol": sym,
                "type": "OPEN",
                "ts": entry_ts,
                "price": entry_price,
                "qty": float(rec.get("base_qty") or 0),
                "direction": direction,
                "trade_id": trade_id or None,
                "cycle_id": cyc_id,
                "time": rec.get("time", ""),
            })
        for sf in (rec.get("safety_fills") or []):
            sf_ts = int(sf.get("ts") or 0)
            sf_price = float(sf.get("price") or 0)
            sf_qty = float(sf.get("qty") or 0)
            sf_idx = int(sf.get("i", 0))
            if sf_ts > 0 and sf_price > 0:
                migrated.append({
                    "id": f"{id_safety_pfx}{sf_idx}",
                    "key": key,
                    "symbol": sym,
                    "type": "SAFETY",
                    "ts": sf_ts,
                    "price": sf_price,
                    "qty": sf_qty,
                    "direction": direction,
                    "safety_idx": sf_idx,
                    "trade_id": trade_id or None,
                    "cycle_id": cyc_id,
                    "time": rec.get("time", ""),
                })
        exit_ts = int(rec.get("exit_ts") or 0)
        exit_price = float(rec.get("exit_price") or 0)
        if exit_ts > 0 and exit_price > 0:
            migrated.append({
                "id": id_close,
                "key": key,
                "symbol": sym,
                "type": "CLOSE",
                "ts": exit_ts,
                "price": exit_price,
                "reason": rec.get("exit_reason") or rec.get("reason") or "UNKNOWN",
                "pnl": rec.get("pnl"),
                "trade_id": trade_id or None,
                "cycle_id": cyc_id,
                "time": rec.get("time", ""),
            })
    if migrated:
        save_markers(migrated)
