"""
grid_bot/markers.py — журнал маркерів для графіка.

Зберігає всі дії бота з позиціями (OPEN, SAFETY, CLOSE) у grid_bot/markers.json.
Дані беруться з біржі: createdTime позиції, execTime виконання.

Формат запису:
{
  "id": "{key}|OPEN|{cycle_id}",
  "key": "SOLUSDT_SHORT",
  "symbol": "SOLUSDT",
  "type": "OPEN" | "SAFETY" | "CLOSE",
  "ts": 1735399000,
  "price": 59.1,
  "qty": 0.1,
  "direction": "SHORT",
  "safety_idx": 0,
  "reason": "TP" | "SL" | "UNKNOWN",
  "pnl": 0.06,
  "cycle_id": 4,
  "time": "2026-12-28 08:24:00"
}
"""

import time
from core.google_drive import read_json, write_json

MARKERS_PATH = "grid_bot/markers.json"

_markers_cache = None
_markers_cache_ts = 0
_CACHE_TTL = 5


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
    """Додає маркер, якщо такого id ще немає."""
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


def migrate_from_history():
    """
    Одноразова міграція з history.json у markers.json
    (якщо markers.json порожній).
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
        direction = rec.get("direction", "")
        entry_ts = int(rec.get("entry_ts") or 0)
        entry_price = float(rec.get("entry_price") or 0)
        if entry_ts > 0 and entry_price > 0:
            migrated.append({
                "id": f"{key}|OPEN|{cyc_id}",
                "key": key,
                "symbol": sym,
                "type": "OPEN",
                "ts": entry_ts,
                "price": entry_price,
                "qty": float(rec.get("base_qty") or 0),
                "direction": direction,
                "cycle_id": cyc_id,
                "time": rec.get("time", ""),
            })
        for sf in (rec.get("safety_fills") or []):
            sf_ts = int(sf.get("ts") or 0)
            sf_price = float(sf.get("price") or 0)
            sf_qty = float(sf.get("qty") or 0)
            if sf_ts > 0 and sf_price > 0:
                migrated.append({
                    "id": f"{key}|SAFETY|{cyc_id}|{sf.get('i', 0)}",
                    "key": key,
                    "symbol": sym,
                    "type": "SAFETY",
                    "ts": sf_ts,
                    "price": sf_price,
                    "qty": sf_qty,
                    "direction": direction,
                    "safety_idx": int(sf.get("i", 0)),
                    "cycle_id": cyc_id,
                    "time": rec.get("time", ""),
                })
        exit_ts = int(rec.get("exit_ts") or 0)
        exit_price = float(rec.get("exit_price") or 0)
        if exit_ts > 0 and exit_price > 0:
            migrated.append({
                "id": f"{key}|CLOSE|{cyc_id}",
                "key": key,
                "symbol": sym,
                "type": "CLOSE",
                "ts": exit_ts,
                "price": exit_price,
                "reason": rec.get("exit_reason") or rec.get("reason") or "UNKNOWN",
                "pnl": rec.get("pnl"),
                "cycle_id": cyc_id,
                "time": rec.get("time", ""),
            })
    if migrated:
        save_markers(migrated)
