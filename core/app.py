"""
app.py — точка входу Flask-додатка Grid Bot Standalone (ТЗ v1.00).

Містить:
- app                  — Flask-додаток з blueprint /grid_bot
- ensure_structure_once — одноразова ініціалізація Диска
- _startup_thread      — старт engine + account refresh
- account_refresh_loop — фоновий цикл оновлення балансу
- ensure_loop_running  — ідемпотентний запуск фону
- index                — GET / (головна сторінка Grid Bot)
"""

import time
import threading
from flask import Flask, jsonify

from config import PORT
from core import account as core_account
from grid_bot.routes import bp as grid_bot_bp
from grid_bot.state import grid_state, add_grid_log
from grid_bot.web import render_grid_bot_page
from grid_bot import engine as grid_engine

app = Flask(__name__)
app.register_blueprint(grid_bot_bp)

_structure_inited = False
_structure_lock = threading.Lock()

_account_loop_started = False
_loop_started = False
_loop_lock = threading.Lock()


def ensure_structure_once():
    """
    Одноразова ініціалізація структури Google Диска.
    Ідемпотентна (флаг + lock).
    """
    global _structure_inited
    if _structure_inited:
        return
    with _structure_lock:
        if _structure_inited:
            return
        try:
            from core.google_drive import init_grid_structure
            res = init_grid_structure()
            if res.get("created_folders") or res.get("created_files") or res.get("deleted_files"):
                add_grid_log(
                    f"Google Диск: структуру ініціалізовано {res}",
                    "settings"
                )
            if res.get("errors"):
                add_grid_log(
                    f"Google Диск: помилки ініціалізації структури: {res['errors']}",
                    "settings"
                )
        except Exception as e:
            add_grid_log(
                f"Google Диск: не вдалося ініціалізувати структуру: {e}",
                "settings"
            )
        finally:
            _structure_inited = True


def account_refresh_loop():
    """
    Нескінченний цикл оновлення балансу акаунта (кожні 10 с).
    """
    while True:
        try:
            core_account.update_account_info()
        except Exception as e:
            add_grid_log(f"Помилка оновлення акаунта: {e}", "connection")
        time.sleep(10)


def _startup_thread():
    """
    Виконується один раз при старті:
    1. Ініціалізація Диска.
    2. Запуск engine.
    3. Запуск account_refresh_loop.
    """
    ensure_structure_once()
    grid_engine.ensure_engine_started()

    global _account_loop_started
    if not _account_loop_started:
        _account_loop_started = True
        t = threading.Thread(target=account_refresh_loop, daemon=True)
        t.start()


def ensure_loop_running():
    """
    Ідемпотентний запуск фону (engine + account_refresh_loop).
    Викликається при першому запиті до будь-якого маршруту.
    """
    global _loop_started
    if not _loop_started:
        with _loop_lock:
            if not _loop_started:
                _loop_started = True
                _startup_thread()


@app.route("/")
def index():
    """GET / — головна сторінка Grid Bot."""
    ensure_loop_running()
    return render_grid_bot_page(grid_state)


@app.route("/health")
def health():
    """GET /health — простий health-check для Render/cron-job.org."""
    return jsonify({"ok": True, "ts": int(time.time())})


if __name__ == "__main__":
    ensure_loop_running()
    app.run(host="0.0.0.0", port=PORT)
