"""
grid_bot/storage.py — персистенс Grid Bot на Google Диску.

Містить:
- кеш у пам'яті (TTL 45 с) і tombstones (TTL 90 с)
- template налаштувань
- settings per instance
- cycles per instance
- stats, history, logs, ui_state
- list_instance_keys (збирає ключі з Диска)
"""

import logging
import time
import threading
from copy import deepcopy

from core.google_drive import (
    read_json,
    write_json,
    delete_file,
    list_folder,
)
from grid_bot.state import DEFAULT_SETTINGS, DEFAULT_STATS

CYCLES_DIR = "grid_bot/cycles"
SETTINGS_TEMPLATE = "grid_bot/settings.json"
SETTINGS_PREFIX = "grid_bot/settings_"
STATS_PATH = "grid_bot/stats.json"
HISTORY_PATH = "grid_bot/history.json"
LOGS_PATH = "grid_bot/logs.json"
UI_STATE_PATH = "grid_bot/ui_state.json"

HISTORY_LIMIT = 200
LOGS_LIMIT = 300
_CACHE_TTL = 45
_TOMBSTONE_TTL = 90

_cache = {}
_cache_lock = threading.Lock()
_tombstones = {}
_tombstone_lock = threading.Lock()


def _log(msg):
    """Внутрішній логер."""
    try:
        logging.warning(f"[grid_storage] {msg}")
    except Exception:
        pass


# ---------- Кеш ----------

def _cache_get(key, ttl=_CACHE_TTL):
    """Читає з кешу, якщо TTL не вичерпано."""
    with _cache_lock:
        item = _cache.get(key)
    if not item:
        return None
    ts, val = item
    if time.time() - ts > ttl:
        return None
    return deepcopy(val)


def _cache_set(key, val):
    """Пише в кеш з поточною міткою часу."""
    with _cache_lock:
        _cache[key] = (time.time(), deepcopy(val))


def _cache_del(key):
    """Видаляє ключ з кешу."""
    with _cache_lock:
        _cache.pop(key, None)


def clear_cache(prefix=None):
    """
    Очищає кеш.
    Якщо prefix=None — весь кеш.
    Інакше — ключі, що починаються з prefix (або tuple з першим елементом prefix).
    """
    with _cache_lock:
        if prefix is None:
            _cache.clear()
            return
        for k in list(_cache.keys()):
            if isinstance(k, tuple) and k and k[0] == prefix:
                _cache.pop(k, None)
            elif isinstance(k, str) and k.startswith(prefix):
                _cache.pop(k, None)


# ---------- Tombstones ----------

def _mark_deleted(k):
    """Позначає ключ як видалений на _TOMBSTONE_TTL секунд."""
    with _tombstone_lock:
        _tombstones[k] = time.time() + _TOMBSTONE_TTL


def _clear_deleted(k):
    """Знімає позначку видалення."""
    with _tombstone_lock:
        _tombstones.pop(k, None)


def _is_tombstoned(k):
    """True, якщо ключ ще у tombstones."""
    with _tombstone_lock:
        exp = _tombstones.get(k)
        if not exp:
            return False
        if time.time() > exp:
            _tombstones.pop(k, None)
            return False
        return True


def is_deleted(key: str) -> bool:
    """Публічна перевірка, чи ключ позначений як видалений."""
    return _is_tombstoned(_norm_key(key))


# ---------- Ключі та шляхи ----------

def _norm_key(key: str) -> str:
    """Нормалізує ключ: upper + strip."""
    return (key or "").strip().upper()


def _split_key(key: str):
    """Розбирає ключ на (symbol, direction)."""
    parts = _norm_key(key).split("_")
    if len(parts) >= 2 and parts[-1] in ("LONG", "SHORT"):
        return "_".join(parts[:-1]), parts[-1]
    return _norm_key(key), None


def _cycle_path(key: str) -> str:
    """Шлях до файлу циклу: grid_bot/cycles/{KEY}.json."""
    return f"{CYCLES_DIR}/{_norm_key(key)}.json"


def _settings_path(key: str) -> str:
    """Шлях до файлу налаштувань: grid_bot/settings_{KEY}.json."""
    return f"{SETTINGS_PREFIX}{_norm_key(key)}.json"


def _defaults() -> dict:
    """Повертає глибоку копію DEFAULT_SETTINGS."""
    return deepcopy(DEFAULT_SETTINGS)


# ---------- Цикли ----------

def save_cycle(key: str, cycle: dict) -> bool:
    """Зберігає цикл на Диск і в кеш."""
    k = _norm_key(key)
    if not k:
        return False
    _clear_deleted(k)
    try:
        write_json(_cycle_path(k), cycle or {})
        _cache_set(("cycle", k), cycle or {})
        return True
    except Exception as e:
        _log(f"save_cycle({k}): {e}")
        return False


def load_cycle(key: str, force: bool = False):
    """Читає цикл: спочатку з кешу, потім з Диска."""
    k = _norm_key(key)
    if not k or _is_tombstoned(k):
        return None
    if not force:
        cached = _cache_get(("cycle", k))
        if cached is not None:
            return cached
    try:
        data = read_json(_cycle_path(k), default=None)
        if isinstance(data, dict):
            _cache_set(("cycle", k), data)
            return deepcopy(data)
    except Exception as e:
        _log(f"load_cycle({k}): {e}")
    return None


def delete_cycle(key: str) -> bool:
    """Видаляє файл циклу з Диска і з кешу."""
    k = _norm_key(key)
    if not k:
        return False
    _cache_del(("cycle", k))
    try:
        return delete_file(_cycle_path(k))
    except Exception as e:
        _log(f"delete_cycle({k}): {e}")
        return False


def load_all_cycles(force: bool = False) -> dict:
    """Читає всі цикли (для recovery). Повертає {key: cycle}."""
    result = {}
    for k in list_instance_keys(force=force):
        c = load_cycle(k, force=force)
        if c:
            result[k] = c
    return result


# ---------- Template ----------

def load_template(force: bool = False) -> dict:
    """Читає шаблон налаштувань settings.json. Якщо немає — DEFAULT_SETTINGS."""
    if not force:
        cached = _cache_get("template")
        if cached is not None:
            return cached
    data = None
    try:
        t = read_json(SETTINGS_TEMPLATE, default=None)
        if isinstance(t, dict) and t:
            data = t
    except Exception as e:
        _log(f"load_template: {e}")
    if not data:
        data = _defaults()
    _cache_set("template", data)
    return deepcopy(data)


def save_template(template: dict) -> bool:
    """Зберігає шаблон налаштувань."""
    try:
        write_json(SETTINGS_TEMPLATE, template or {})
        _cache_set("template", template or {})
        return True
    except Exception as e:
        _log(f"save_template: {e}")
        return False


# ---------- Settings ----------

def load_settings(key: str, force: bool = False) -> dict:
    """
    Читає налаштування інстансу.
    Зливає з DEFAULT_SETTINGS, застосовує direction з ключа.
    """
    k = _norm_key(key)
    if not force:
        cached = _cache_get(("settings", k))
        if cached is not None:
            return cached

    data = None
    if k and not _is_tombstoned(k):
        try:
            data = read_json(_settings_path(k), default=None)
        except Exception as e:
            _log(f"load_settings({k}): {e}")
            data = None

    merged = _defaults()
    if isinstance(data, dict) and data:
        merged.update(data)
    else:
        template = load_template(force=force)
        if template:
            merged.update(template)

    _sym, direction = _split_key(k)
    if direction:
        merged["direction"] = direction

    if k:
        _cache_set(("settings", k), merged)
    return deepcopy(merged)


def save_settings(key: str, settings: dict) -> bool:
    """Зберігає налаштування інстансу, інвалідує кеш instance_keys."""
    k = _norm_key(key)
    if not k:
        return False
    _clear_deleted(k)
    try:
        write_json(_settings_path(k), settings or {})
        _cache_set(("settings", k), settings or {})
        _cache_del("instance_keys")
        return True
    except Exception as e:
        _log(f"save_settings({k}): {e}")
        return False


def create_instance(key: str) -> bool:
    """
    Створює файл налаштувань для нового інстансу.
    Якщо вже існує — повертає True без перезапису.
    """
    k = _norm_key(key)
    if not k:
        return False
    _clear_deleted(k)

    if _cache_get(("settings", k)) is not None:
        return True
    try:
        existing = read_json(_settings_path(k), default=None)
        if isinstance(existing, dict) and existing:
            _cache_set(("settings", k), existing)
            _cache_del("instance_keys")
            return True
    except Exception:
        pass

    data = _defaults()
    template = load_template(force=True)
    if isinstance(template, dict) and template:
        data.update(template)

    _sym, direction = _split_key(k)
    if direction:
        data["direction"] = direction

    ok = save_settings(k, data)
    _cache_del("instance_keys")
    return ok


def delete_instance(key: str) -> bool:
    """
    Видаляє інстанс: ставить tombstone, чистить кеш,
    видаляє файли settings і cycle.
    """
    k = _norm_key(key)
    if not k:
        return False

    _mark_deleted(k)
    _cache_del(("settings", k))
    _cache_del(("cycle", k))
    _cache_del("instance_keys")

    try:
        delete_file(_settings_path(k))
    except Exception as e:
        _log(f"delete_instance settings({k}): {e}")

    try:
        delete_cycle(k)
    except Exception as e:
        _log(f"delete_instance cycle({k}): {e}")

    return True


def list_instance_keys(force: bool = False) -> list:
    """
    Збирає ключі інстансів:
    - з grid_bot/cycles/*.json (без розширення)
    - з grid_bot/settings_*.json (між префіксом і .json)
    Фільтрує tombstones, сортує.
    """
    if not force:
        cached = _cache_get("instance_keys")
        if cached is not None:
            return cached

    keys = set()

    try:
        for it in list_folder(CYCLES_DIR):
            name = it.get("name") or ""
            if not name.endswith(".json"):
                continue
            if it.get("mimeType") == "application/vnd.google-apps.folder":
                continue
            keys.add(name[:-5].upper())
    except Exception as e:
        _log(f"list_instance_keys (cycles): {e}")

    try:
        for it in list_folder("grid_bot"):
            name = it.get("name") or ""
            if not (name.startswith("settings_") and name.endswith(".json")):
                continue
            key = name[len("settings_"):-len(".json")].upper()
            if key:
                keys.add(key)
    except Exception as e:
        _log(f"list_instance_keys (settings): {e}")

    res = sorted(k for k in keys if not _is_tombstoned(k))
    _cache_set("instance_keys", res)
    return res


# ---------- Stats ----------

def load_stats(force: bool = False) -> dict:
    """Читає агрегат статистики. Зливає з DEFAULT_STATS."""
    if not force:
        cached = _cache_get("stats")
        if cached is not None:
            return cached
    try:
        data = read_json(STATS_PATH, default=None)
        if isinstance(data, dict):
            merged = deepcopy(DEFAULT_STATS)
            merged.update(data)
            _cache_set("stats", merged)
            return deepcopy(merged)
    except Exception as e:
        _log(f"load_stats: {e}")
    default = deepcopy(DEFAULT_STATS)
    _cache_set("stats", default)
    return default


def save_stats(stats: dict) -> bool:
    """Зберігає агрегат статистики."""
    try:
        write_json(STATS_PATH, stats or {})
        _cache_set("stats", stats or {})
        return True
    except Exception as e:
        _log(f"save_stats: {e}")
        return False


# ---------- History ----------

def load_history(force: bool = False) -> list:
    """Читає історію угод."""
    if not force:
        cached = _cache_get("history")
        if cached is not None:
            return cached
    try:
        data = read_json(HISTORY_PATH, default=None)
        if isinstance(data, list):
            _cache_set("history", data)
            return deepcopy(data)
    except Exception as e:
        _log(f"load_history: {e}")
    _cache_set("history", [])
    return []


def save_history(history: list, limit: int = HISTORY_LIMIT) -> bool:
    """Зберігає історію (з обрізанням до limit)."""
    try:
        if len(history) > limit:
            history = history[-limit:]
        write_json(HISTORY_PATH, history or [])
        _cache_set("history", history or [])
        return True
    except Exception as e:
        _log(f"save_history: {e}")
        return False


def append_history(record: dict, limit: int = HISTORY_LIMIT) -> bool:
    """Додає запис в історію (читає з Диска, додає, обрізає, пише)."""
    try:
        hist = load_history(force=True)
        hist.append(record)
        if len(hist) > limit:
            hist = hist[-limit:]
        return save_history(hist, limit=limit)
    except Exception as e:
        _log(f"append_history: {e}")
        return False


# ---------- Logs ----------

def load_logs(force: bool = False) -> list:
    """Читає журнал з Диска."""
    if not force:
        cached = _cache_get("logs")
        if cached is not None:
            return cached
    try:
        data = read_json(LOGS_PATH, default=None)
        if isinstance(data, list):
            _cache_set("logs", data)
            return deepcopy(data)
    except Exception as e:
        _log(f"load_logs: {e}")
    _cache_set("logs", [])
    return []


def save_logs(logs: list, limit: int = LOGS_LIMIT) -> bool:
    """Зберігає журнал (з обрізанням до limit)."""
    try:
        if len(logs) > limit:
            logs = logs[:limit]
        write_json(LOGS_PATH, logs)
        _cache_set("logs", logs)
        return True
    except Exception as e:
        _log(f"save_logs: {e}")
        return False


def append_log(text: str, category: str = "system",
               key: str = "", limit: int = LOGS_LIMIT) -> bool:
    """Додає один запис у журнал (для зовнішніх викликів)."""
    try:
        logs = load_logs(force=True)
        logs.insert(0, {
            "time": time.strftime("%H:%M:%S"),
            "category": category,
            "key": _norm_key(key),
            "text": text,
        })
        if len(logs) > limit:
            logs = logs[:limit]
        return save_logs(logs, limit=limit)
    except Exception as e:
        _log(f"append_log: {e}")
        return False


# ---------- UI state ----------

def get_active_bot(force: bool = False):
    """Читає активний ключ з ui_state.json."""
    if not force:
        cached = _cache_get("active_bot")
        if cached is not None:
            k = cached.upper()
            return None if _is_tombstoned(k) else (k or None)
    try:
        data = read_json(UI_STATE_PATH, default=None)
        if isinstance(data, dict):
            key = (data.get("active_bot") or "").strip().upper()
            _cache_set("active_bot", key)
            return None if _is_tombstoned(key) else (key or None)
    except Exception as e:
        _log(f"get_active_bot: {e}")
    _cache_set("active_bot", "")
    return None


def set_active_bot(key: str) -> bool:
    """Записує активний ключ в ui_state.json."""
    k = _norm_key(key)
    try:
        write_json(UI_STATE_PATH, {"active_bot": k})
        _cache_set("active_bot", k)
        return True
    except Exception as e:
        _log(f"set_active_bot: {e}")
        return False
