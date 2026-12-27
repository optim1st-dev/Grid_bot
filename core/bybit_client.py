"""
core/bybit_client.py — інфраструктура Bybit API для Grid Bot.

Містить:
- connection_state  — стан зв'язку
- connection_logs   — буфер повідомлень про зв'язок
- create_session    — створення pybit-клієнта
- get_session       — singleton з RLock
- execute_with_retry — виклик API з retry та backoff
- get_connection_state / get_connection_logs — для API/UI
"""

import time
import threading
from pybit.unified_trading import HTTP

from config import API_KEY, API_SECRET, ACCOUNT_MODE

# Стан зв'язку з Bybit (публічний)
connection_state = {
    "status": "connecting",       # online / reconnecting / offline
    "label": "Підключення...",
    "ping_ms": 0,
    "last_ok": "-",
    "retries": 0,
    "last_error": "",
}

# Буфер повідомлень про зв'язок (до 30 записів)
connection_logs = []
CONNECTION_LOGS_LIMIT = 30

_session = None
_api_lock = threading.RLock()


def _add_connection_log(text: str):
    """Додає повідомлення у буфер connection_logs (до 30 записів)."""
    connection_logs.insert(0, {
        "time": time.strftime("%H:%M:%S"),
        "text": text,
    })
    if len(connection_logs) > CONNECTION_LOGS_LIMIT:
        connection_logs.pop()


def create_session() -> HTTP:
    """
    Створює новий pybit-клієнт залежно від ACCOUNT_MODE.
    demo    → HTTP(demo=True)
    testnet → HTTP(testnet=True)
    live    → HTTP(testnet=False)
    """
    if ACCOUNT_MODE == "demo":
        return HTTP(demo=True, api_key=API_KEY, api_secret=API_SECRET)
    if ACCOUNT_MODE == "testnet":
        return HTTP(testnet=True, api_key=API_KEY, api_secret=API_SECRET)
    return HTTP(testnet=False, api_key=API_KEY, api_secret=API_SECRET)


def get_session(force_new: bool = False) -> HTTP:
    """
    Повертає єдиний екземпляр сесії pybit.
    Якщо force_new=True — перестворює сесію.
    Захищено RLock.
    """
    global _session
    with _api_lock:
        if _session is None or force_new:
            _session = create_session()
        return _session


def execute_with_retry(func_name: str, call_fn, max_retries: int = 3):
    """
    Виконує виклик Bybit API з автоматичним повторенням при помилках.

    Алгоритм:
    1. Цикл attempt = 1..max_retries.
    2. Під RLock викликає call_fn(get_session()).
    3. При успіху — оновлює connection_state (online, ping, час) і повертає результат.
    4. При помилці — reconnecting, лог, перестворення сесії,
       пауза з backoff (1с → 2с → 4с).
    5. Після всіх спроб — offline і raise.
    """
    delay = 1.0
    last_exc = None
    for attempt in range(1, max_retries + 1):
        try:
            t0 = time.time()
            with _api_lock:
                res = call_fn(get_session())
            ping = int((time.time() - t0) * 1000)

            prev_status = connection_state["status"]
            connection_state["status"] = "online"
            connection_state["label"] = "Онлайн"
            connection_state["ping_ms"] = ping
            connection_state["last_ok"] = time.strftime("%H:%M:%S")
            connection_state["retries"] = 0
            connection_state["last_error"] = ""

            if prev_status in ("reconnecting", "offline"):
                _add_connection_log(
                    f"Зв'язок з Bybit відновлено (Ping: {ping} ms)."
                )
            return res
        except Exception as e:
            last_exc = e
            connection_state["status"] = "reconnecting"
            connection_state["label"] = f"Перепідключення ({attempt}/{max_retries})..."
            connection_state["retries"] = attempt
            connection_state["last_error"] = str(e)
            _add_connection_log(
                f"Збій зв'язку ({func_name}), спроба {attempt}/{max_retries}: {e}"
            )
            get_session(force_new=True)
            if attempt < max_retries:
                time.sleep(delay)
                delay *= 2

    connection_state["status"] = "offline"
    connection_state["label"] = "Обрив зв'язку"
    raise last_exc


def get_connection_state() -> dict:
    """Повертає копію connection_state для API/UI."""
    return dict(connection_state)


def get_connection_logs() -> list:
    """Повертає копію буфера connection_logs."""
    return list(connection_logs)
