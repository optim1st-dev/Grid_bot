"""
grid_bot/routes.py — HTTP API + рендер сторінки Grid Bot.

Містить:
- хуки before_request (_ensure_started) і after_request (no-cache headers)
- хелпери _get_pub, _fetch_klines, _fetch_klines_cached
- _auto_active_key, _ensure_compat_fields, _resolve_key, _bot_summary
- ендпоінти /, /api/ping, /api/logs, /api/state, /api/chart_data,
  /api/settings, /api/start, /api/pause, /api/stop, /api/close_reset,
  /api/bot/list, /api/bot/create, /api/bot/select, /api/bot/delete, /api/diag

v1.07:
- /api/state: cycle і _bot_summary віддають trade_id
- /api/chart_data: cycle віддає trade_id
- /api/diag: додано trade_id у instances
- markers_mod.get_markers_for_symbol для /api/chart_data (всі маркери символу з markers.json)
"""

import time
import threading
import traceback
from flask import Blueprint, request, jsonify, Response
from pybit.unified_trading import HTTP

from grid_bot.state import grid_state, add_grid_log, new_instance
from grid_bot.web import render_grid_bot_page
from grid_bot import engine
from grid_bot import cycle
from grid_bot import exchange
from grid_bot import storage
from grid_bot import markers as markers_mod
from core import account as core_account
from core import bybit_client as core_bybit

bp = Blueprint("grid_bot", __name__, url_prefix="/grid_bot")

_pub_client = None
_pub_lock = threading.Lock()
_KLINES_CACHE = {}
_KLINES_TTL = 10


@bp.after_request
def _add_no_cache_headers(resp):
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


@bp.before_request
def _on_before_request():
    _ensure_started()


def _get_pub():
    global _pub_client
    if _pub_client is None:
        _pub_client = HTTP(testnet=False)
    return _pub_client


def _fetch_klines(symbol, interval, limit=300):
    try:
        with _pub_lock:
            r = _get_pub().get_kline(
                category="linear", symbol=symbol, interval=interval, limit=limit
            )
        rows = r.get("result", {}).get("list", [])
        candles = []
        for row in reversed(rows):
            candles.append({
                "time": int(row[0]) // 1000,
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "volume": float(row[5]),
            })
        return candles
    except Exception:
        return []


def _fetch_klines_cached(symbol, interval, limit=300):
    key = (symbol, interval, limit)
    now = time.time()
    cached = _KLINES_CACHE.get(key)
    if cached and (now - cached["ts"] < _KLINES_TTL):
        return cached["data"]
    data = _fetch_klines(symbol, interval, limit)
    _KLINES_CACHE[key] = {"ts": now, "data": data}
    return data


def _ensure_started():
    try:
        engine.ensure_engine_started()
    except Exception as e:
        add_grid_log(f"_ensure_started engine error: {e}", "error")
    try:
        from app import ensure_loop_running
        ensure_loop_running()
    except Exception as e:
        add_grid_log(f"_ensure_started app loop error: {e}", "error")


def _auto_active_key():
    if not grid_state.get("active_key") and grid_state.get("instances"):
        first_key = next(iter(grid_state["instances"]))
        grid_state["active_key"] = first_key
        try:
            storage.set_active_bot(first_key)
        except Exception:
            pass


def _ensure_compat_fields():
    _auto_active_key()
    k = grid_state.get("active_key")
    if not k or k not in grid_state["instances"]:
        k = next(iter(grid_state["instances"]), None)

    if k:
        inst = grid_state["instances"][k]
        grid_state["symbol"] = inst["symbol"]
        grid_state["direction"] = inst["direction"]
        grid_state["settings"] = inst["settings"]
        grid_state["cycle"] = inst["cycle"]
        grid_state["status"] = inst["status"]
        grid_state["cycle_id"] = inst.get("cycle_id", 0)
        grid_state["trade_id"] = inst.get("trade_id")
    else:
        fallback = new_instance("BTCUSDT_SHORT")
        grid_state["symbol"] = ""
        grid_state["direction"] = "SHORT"
        grid_state["settings"] = fallback["settings"]
        grid_state["cycle"] = fallback["cycle"]
        grid_state["status"] = "IDLE"
        grid_state["cycle_id"] = 0
        grid_state["trade_id"] = None


def _resolve_key(req):
    k = req.args.get("key") or ""
    k = k.strip().upper()
    if k and k in grid_state["instances"]:
        return k
    ak = grid_state.get("active_key")
    if ak and ak in grid_state["instances"]:
        return ak
    if grid_state["instances"]:
        return next(iter(grid_state["instances"]))
    return None


def _resolve_key_payload(payload):
    k = (payload.get("key") or "").strip().upper()
    if k and k in grid_state["instances"]:
        return k
    ak = grid_state.get("active_key")
    if ak and ak in grid_state["instances"]:
        return ak
    if grid_state["instances"]:
        return next(iter(grid_state["instances"]))
    return None


def _bot_summary(key, inst):
    pos_cache = inst.get("position_cache")
    if pos_cache is None:
        pos_cache = (grid_state.get("positions_cache") or {}).get(key)
    s = inst.get("settings") or {}
    return {
        "key": key,
        "symbol": inst["symbol"],
        "direction": inst["direction"],
        "status": inst["status"],
        "paused": inst["paused"],
        "cycle_id": inst.get("cycle_id", 0),
        "trade_id": inst.get("trade_id"),
        "position": pos_cache if pos_cache else None,
        "active": grid_state.get("active_key") == key,
        "settings": dict(s),
    }


@bp.route("/")
def index():
    _ensure_compat_fields()
    return render_grid_bot_page(grid_state)


@bp.route("/api/ping")
def api_ping():
    return jsonify({"ok": True, "ts": int(time.time())})


@bp.route("/api/logs")
def api_logs():
    try:
        limit = int(request.args.get("limit", "300"))
    except Exception:
        limit = 300
    logs = grid_state.get("logs") or []
    if limit > 0:
        logs = logs[:limit]

    fmt = (request.args.get("format") or "").lower()
    if fmt == "text":
        lines = []
        for l in reversed(logs):
            lines.append(
                f"[{l.get('time', '')}] [{l.get('category', '')}] "
                f"[{l.get('key', '')}] {l.get('text', '')}"
            )
        return Response("\n".join(lines), mimetype="text/plain; charset=utf-8")

    return jsonify({"count": len(logs), "logs": logs})


@bp.route("/api/state")
def api_state():
    try:
        _auto_active_key()
        force_reload = (request.args.get("force") or "") not in ("", "0", "false", "no")
        if force_reload:
            try:
                storage.clear_cache()
            except Exception:
                pass
            grid_state["recovery_retries"] = 0
            grid_state["last_recovery_retry"] = 0
            from grid_bot import recovery as recovery_mod
            threading.Thread(target=recovery_mod.recover_all, daemon=True).start()

        k = _resolve_key(request)
        inst = grid_state["instances"].get(k) if k else None
        c = inst["cycle"] if inst else {}
        pos_data = inst.get("position_cache") if inst else None

        loading = (not grid_state["instances"]) and (not grid_state.get("recovery_done", False))

        history = grid_state.get("history")
        if not isinstance(history, list):
            history = []
        stats = grid_state.get("stats")
        if not isinstance(stats, dict) or not stats:
            stats = {
                "total_cycles": 0,
                "closed_cycles": 0,
                "wins": 0,
                "losses": 0,
                "total_pnl": 0.0,
                "per_symbol": {},
            }

        return jsonify({
            "key": k,
            "loading": loading,
            "running": grid_state["running"],
            "paused": inst.get("paused", False) if inst else False,
            "status": inst["status"] if inst else "IDLE",
            "symbol": inst["symbol"] if inst else "",
            "direction": inst["direction"] if inst else "",
            "cycle_id": inst.get("cycle_id", 0) if inst else 0,
            "trade_id": inst.get("trade_id") if inst else None,
            "settings": dict(inst["settings"]) if inst else {},
            "balance": engine.get_balance(),
            "position": pos_data,
            "cycle": {
                "trade_id": c.get("trade_id"),
                "p1": c.get("p1", 0),
                "base_qty": c.get("base_qty", 0),
                "safety_levels": c.get("safety_levels", []),
                "filled_safety": c.get("filled_safety", []),
                "active_safety_indices": c.get("active_safety_indices", []),
                "avg_price": c.get("avg_price", 0),
                "tp": c.get("tp", 0),
                "sl": c.get("sl", 0),
                "entry_ts": c.get("entry_ts", 0),
                "entry_price": c.get("entry_price", 0),
            } if inst else {},
            "history": history[-50:],
            "stats": stats,
            "logs": grid_state["logs"],
            "bots": [_bot_summary(kk, ii) for kk, ii in list(grid_state["instances"].items())],
            "active_key": grid_state.get("active_key"),
        })
    except Exception as e:
        tb = traceback.format_exc()
        add_grid_log(f"api_state error: {e}", "error")
        return jsonify({"error": str(e), "traceback": tb}), 500


@bp.route("/api/chart_data")
def api_chart_data():
    """
    GET /api/chart_data — kline + рівні циклу + ВСІ маркери для символу.
    Маркери — з markers.json (всі trade_id для цього символу).
    """
    try:
        _auto_active_key()
        k = _resolve_key(request)
        inst = grid_state["instances"].get(k) if k else None
        sym = inst["symbol"] if inst else ""
        tf = request.args.get("tf", "15")
        if tf not in ("1", "5", "15", "60", "240"):
            tf = "15"
        try:
            limit = int(request.args.get("limit", "300"))
        except Exception:
            limit = 300

        candles = _fetch_klines_cached(sym, tf, limit) if sym else []

        live = 0
        if inst:
            live = inst.get("last_price") or 0
        if not live:
            live = (grid_state.get("last_prices") or {}).get(sym, 0)
        if not live and candles:
            live = candles[-1]["close"]

        c = inst["cycle"] if inst else {}

        all_markers = markers_mod.get_markers_for_symbol(sym) if sym else []

        return jsonify({
            "key": k,
            "symbol": sym,
            "direction": inst["direction"] if inst else "",
            "tf": tf,
            "candles": candles,
            "current_price": live,
            "cycle": {
                "trade_id": c.get("trade_id"),
                "p1": c.get("p1", 0),
                "base_qty": c.get("base_qty", 0),
                "safety_levels": c.get("safety_levels") or [],
                "safety_qtys": c.get("safety_qtys") or [],
                "active_safety_indices": c.get("active_safety_indices") or [],
                "filled_safety": c.get("filled_safety") or [],
                "avg_price": c.get("avg_price", 0),
                "tp": c.get("tp", 0),
                "sl": c.get("sl", 0),
                "entry_ts": c.get("entry_ts", 0),
                "entry_price": c.get("entry_price", 0),
                "safety_fills": c.get("safety_fills") or [],
            },
            "markers": all_markers,
        })
    except Exception as e:
        tb = traceback.format_exc()
        add_grid_log(f"api_chart_data error: {e}", "error")
        return jsonify({"error": str(e), "traceback": tb}), 500


@bp.route("/api/settings", methods=["POST"])
def api_settings():
    data = request.get_json(silent=True) or {}
    k = _resolve_key_payload(data)
    if not k:
        return jsonify({"ok": False, "error": "немає активного інстансу"}), 400

    inst = grid_state["instances"].get(k)
    if not inst:
        return jsonify({"ok": False, "error": "інстанс не знайдено"}), 404

    s = inst["settings"]
    for field in ("leverage", "risk_pct", "step_pct", "multiplier",
                  "tp_offset_pct", "sl_pct", "pause_sec", "base_limit_price",
                  "base_limit_max_drift_pct"):
        if field in data:
            try:
                s[field] = float(data[field])
            except Exception:
                pass
    for field in ("safety_count", "max_active_limits"):
        if field in data:
            try:
                s[field] = int(float(data[field]))
            except Exception:
                pass
    if "margin_mode" in data:
        s["margin_mode"] = data["margin_mode"]
    if "base_order_type" in data:
        s["base_order_type"] = data["base_order_type"]
    if "no_sl" in data:
        s["no_sl"] = bool(data["no_sl"])

    storage.save_settings(k, s)
    add_grid_log(f"[{k}] Налаштування збережено", "settings", k)
    return jsonify({"ok": True, "key": k})


@bp.route("/api/start", methods=["POST"])
def api_start():
    k = _resolve_key(request)
    if not k:
        return jsonify({"ok": False, "error": "немає активного інстансу"}), 400
    ok = engine.start_instance(k)
    return jsonify({"ok": ok, "key": k})


@bp.route("/api/pause", methods=["POST"])
def api_pause():
    k = _resolve_key(request)
    if k:
        engine.pause_instance(k)
    return jsonify({"ok": True})


@bp.route("/api/stop", methods=["POST"])
def api_stop():
    k = _resolve_key(request)
    if k:
        engine.stop_instance(k)
    return jsonify({"ok": True})


@bp.route("/api/close_reset", methods=["POST"])
def api_close_reset():
    k = _resolve_key(request)
    if k:
        cycle.close_first(k)
    return jsonify({"ok": True})


@bp.route("/api/bot/list")
def api_bot_list():
    _auto_active_key()
    return jsonify({
        "bots": [_bot_summary(k, i) for k, i in list(grid_state["instances"].items())],
        "active_key": grid_state.get("active_key"),
        "loading": (not grid_state["instances"]) and (not grid_state.get("recovery_done", False)),
        "max_active": engine.MAX_ACTIVE_BOTS,
    })


@bp.route("/api/bot/create", methods=["POST"])
def api_bot_create():
    data = request.get_json(silent=True) or {}
    symbol = (data.get("symbol") or "").strip().upper()
    direction = (data.get("direction") or "").strip().upper()
    if not symbol or direction not in ("LONG", "SHORT"):
        return jsonify({"ok": False, "error": "symbol/direction обов'язкові"}), 400
    key = f"{symbol}_{direction}"
    ok, msg = engine.create_instance(key)
    return jsonify({"ok": ok, "key": msg if ok else None, "error": None if ok else msg})


@bp.route("/api/bot/select", methods=["POST"])
def api_bot_select():
    data = request.get_json(silent=True) or {}
    k = (data.get("key") or "").strip().upper()
    ok = engine.set_active(k)
    return jsonify({"ok": ok, "active_key": grid_state.get("active_key")})


@bp.route("/api/bot/delete", methods=["POST"])
def api_bot_delete():
    data = request.get_json(silent=True) or {}
    k = (data.get("key") or "").strip().upper()
    ok = engine.delete_instance(k)
    return jsonify({"ok": ok, "key": k, "active_key": grid_state.get("active_key")})


@bp.route("/api/diag")
def api_diag():
    google_err = None
    try:
        from core.google_drive import get_last_error
        google_err = get_last_error()
    except Exception as e:
        google_err = f"google_drive import error: {e}"

    instances = []
    for k, inst in list(grid_state["instances"].items()):
        instances.append({
            "key": k,
            "status": inst.get("status"),
            "paused": inst.get("paused"),
            "cycle_id": inst.get("cycle_id"),
            "trade_id": inst.get("trade_id"),
            "has_p1": bool((inst.get("cycle") or {}).get("p1")),
            "expected_pidx": 2 if inst["direction"] == "SHORT" else 1,
            "actual_pidx": inst.get("actual_pidx"),
        })

    exchange_positions = []
    try:
        for p in exchange.get_positions_all():
            sz = float(p.get("size", 0) or 0)
            if sz > 0:
                exchange_positions.append({
                    "symbol": p.get("symbol"),
                    "side": p.get("side"),
                    "size": sz,
                    "avgPrice": float(p.get("avgPrice", 0) or 0),
                    "positionIdx": p.get("positionIdx"),
                })
    except Exception as e:
        exchange_positions = [{"error": str(e)}]

    return jsonify({
        "ok": True,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "grid_running": grid_state.get("running"),
        "grid_loop_started": grid_state.get("loop_started"),
        "grid_paused": grid_state.get("paused"),
        "recovery_done": grid_state.get("recovery_done"),
        "recovery_retries": grid_state.get("recovery_retries"),
        "instances_count": len(grid_state["instances"]),
        "instances": instances,
        "active_key": grid_state.get("active_key"),
        "logs_count": len(grid_state.get("logs") or []),
        "history_count": len(grid_state.get("history") or []),
        "google_last_error": google_err,
        "account": core_account.get_account_state(),
        "connection": core_bybit.get_connection_state(),
        "exchange_positions": exchange_positions,
    })
