"""
grid_bot/exchange.py — усі виклики Bybit API для Grid Bot.

Обгортки над core.bybit_client.execute_with_retry:
- форматування qty/price через calc.format_step
- «тихе» ігнорування відомих кодів помилок (110043, 10016, 34040)
- логування помилок у grid_state["logs"] через add_grid_log

Виправлено: get_executions більше не відкидає виконання, у яких
Bybit не повернув positionIdx (або повернув 0). Це критично для sync
entry_ts і визначення причини закриття (TP/SL).
"""

from core.bybit_client import execute_with_retry
from grid_bot.state import grid_state, add_grid_log
from grid_bot.calc import format_step


def _fmt_qty(qty, key=""):
    inst = grid_state["instances"].get((key or "").strip().upper())
    step = inst["qty_step"] if inst else 0.001
    return format_step(qty, step)


def _fmt_price(price, key=""):
    inst = grid_state["instances"].get((key or "").strip().upper())
    tick = inst["tick_size"] if inst else 0.0001
    return format_step(price, tick)


def _is_known_ok(err_msg, codes):
    m = (err_msg or "").lower()
    for c in codes:
        if str(c) in m:
            return True
    if "not modified" in m:
        return True
    return False


def set_leverage(symbol, leverage, key=""):
    try:
        execute_with_retry(
            f"grid_set_leverage_{symbol}",
            lambda s: s.set_leverage(
                category="linear",
                symbol=symbol,
                buyLeverage=str(leverage),
                sellLeverage=str(leverage),
            ),
            max_retries=1,
        )
        return True
    except Exception as e:
        if _is_known_ok(str(e), (110043,)):
            return True
        add_grid_log(f"Помилка встановлення плеча {symbol}: {e}", "api", key)
        return False


def set_margin_mode(symbol, mode="CROSS", key=""):
    try:
        execute_with_retry(
            f"grid_set_margin_{symbol}",
            lambda s: s.set_margin_mode(
                category="linear",
                symbol=symbol,
                marginMode=mode,
            ),
            max_retries=1,
        )
        return True
    except Exception as e:
        if _is_known_ok(str(e), (10016,)):
            add_grid_log(
                f"Попередження: режим маржі {symbol} не змінено ({e}); продовжуємо",
                "api", key
            )
            return True
        add_grid_log(f"Помилка встановлення маржі {symbol}: {e}", "api", key)
        return False


def get_instruments_info(symbol, key=""):
    try:
        resp = execute_with_retry(
            f"grid_instruments_{symbol}",
            lambda s: s.get_instruments_info(category="linear", symbol=symbol)
        )
        items = resp.get("result", {}).get("list", [])
        if not items:
            return None
        it = items[0]
        price_filter = it.get("priceFilter", {})
        lot_filter = it.get("lotSizeFilter", {})
        return {
            "tick_size": float(price_filter.get("tickSize", 0.0001)),
            "qty_step": float(lot_filter.get("qtyStep", 0.001)),
            "min_qty": float(lot_filter.get("minOrderQty", 0.001)),
        }
    except Exception as e:
        add_grid_log(f"Помилка instruments_info {symbol}: {e}", "api", key)
        return None


def get_ticker_price(symbol, key=""):
    try:
        resp = execute_with_retry(
            f"grid_ticker_{symbol}",
            lambda s: s.get_tickers(category="linear", symbol=symbol)
        )
        items = resp.get("result", {}).get("list", [])
        if items:
            return float(items[0].get("lastPrice", 0))
    except Exception as e:
        add_grid_log(f"Помилка get_ticker_price {symbol}: {e}", "api", key)
    return 0.0


def get_position(symbol, position_idx=None, key=""):
    try:
        resp = execute_with_retry(
            f"grid_position_{symbol}",
            lambda s: s.get_positions(category="linear", symbol=symbol)
        )
        items = resp.get("result", {}).get("list", [])
        nonzero = [it for it in items if float(it.get("size", 0)) > 0]
        if not nonzero:
            return None

        if position_idx is not None:
            for it in nonzero:
                try:
                    if int(it.get("positionIdx") or 0) == int(position_idx):
                        return it
                except Exception:
                    pass
            if len(nonzero) == 1:
                return nonzero[0]
            return None

        return nonzero[0]
    except Exception as e:
        add_grid_log(f"Помилка get_position {symbol} (idx={position_idx}): {e}", "api", key)
        return None


def get_positions_all(key=""):
    try:
        resp = execute_with_retry(
            "grid_positions_all",
            lambda s: s.get_positions(category="linear", settleCoin="USDT")
        )
        return resp.get("result", {}).get("list", [])
    except Exception as e:
        add_grid_log(f"Помилка get_positions_all: {e}", "api", key)
        return []


def get_open_orders(symbol, position_idx=None, key=""):
    try:
        resp = execute_with_retry(
            f"grid_orders_{symbol}",
            lambda s: s.get_open_orders(category="linear", symbol=symbol, openOnly=0)
        )
        items = resp.get("result", {}).get("list", [])
        if position_idx is not None:
            pid = int(position_idx)
            filtered = []
            for it in items:
                raw = it.get("positionIdx")
                try:
                    pval = int(raw) if raw not in (None, "") else 0
                except Exception:
                    pval = 0
                if pval == 0 or pval == pid:
                    filtered.append(it)
            items = filtered
        return items
    except Exception as e:
        add_grid_log(f"Помилка get_open_orders {symbol}: {e}", "api", key)
        return []


def get_executions(symbol, limit=100, position_idx=None, key=""):
    """
    Повертає історію виконань.
    Фільтр по positionIdx — «м'який»: виконання з positionIdx 0/порожнім
    не відкидаються (Bybit demo часто не повертає positionIdx у executions).
    """
    try:
        resp = execute_with_retry(
            f"grid_exec_{symbol}",
            lambda s: s.get_executions(category="linear", symbol=symbol, limit=limit)
        )
        items = resp.get("result", {}).get("list", [])
        if position_idx is not None:
            pid = int(position_idx)
            filtered = []
            for it in items:
                raw = it.get("positionIdx")
                try:
                    pval = int(raw) if raw not in (None, "") else 0
                except Exception:
                    pval = 0
                if pval == 0 or pval == pid:
                    filtered.append(it)
            items = filtered
        return items
    except Exception as e:
        add_grid_log(f"Помилка get_executions {symbol}: {e}", "api", key)
        return []


def get_closed_pnl(symbol, limit=50, key=""):
    try:
        resp = execute_with_retry(
            f"grid_closed_pnl_{symbol}",
            lambda s: s.get_closed_pnl(category="linear", symbol=symbol, limit=limit)
        )
        return resp.get("result", {}).get("list", [])
    except Exception as e:
        add_grid_log(f"Помилка get_closed_pnl {symbol}: {e}", "api", key)
        return []


def place_market_order(symbol, side, qty, reduce_only=False, position_idx=2, key=""):
    try:
        res = execute_with_retry(
            f"grid_market_{symbol}",
            lambda s: s.place_order(
                category="linear",
                symbol=symbol,
                side=side,
                orderType="Market",
                qty=_fmt_qty(qty, key),
                positionIdx=position_idx,
                reduceOnly=reduce_only,
            )
        )
        if res.get("retCode") == 0:
            return res.get("result", {}).get("orderId")
        add_grid_log(f"Помилка market {symbol}: {res.get('retMsg')}", "api", key)
    except Exception as e:
        add_grid_log(f"Помилка market {symbol}: {e}", "api", key)
    return None


def place_limit_order(symbol, side, qty, price, position_idx=2, key=""):
    try:
        res = execute_with_retry(
            f"grid_limit_{symbol}",
            lambda s: s.place_order(
                category="linear",
                symbol=symbol,
                side=side,
                orderType="Limit",
                qty=_fmt_qty(qty, key),
                price=_fmt_price(price, key),
                timeInForce="GTC",
                positionIdx=position_idx,
            )
        )
        if res.get("retCode") == 0:
            return res.get("result", {}).get("orderId")
        add_grid_log(f"Помилка limit {symbol}: {res.get('retMsg')}", "api", key)
    except Exception as e:
        add_grid_log(f"Помилка limit {symbol}: {e}", "api", key)
    return None


def cancel_all_orders(symbol, key=""):
    try:
        execute_with_retry(
            f"grid_cancel_all_{symbol}",
            lambda s: s.cancel_all_orders(category="linear", symbol=symbol)
        )
        return True
    except Exception as e:
        add_grid_log(f"Помилка cancel_all_orders {symbol}: {e}", "api", key)
        return False


def set_trading_stop(symbol, sl=None, tp=None, position_idx=2, key=""):
    kwargs = {
        "category": "linear",
        "symbol": symbol,
        "positionIdx": position_idx,
    }
    if sl is not None:
        kwargs["stopLoss"] = _fmt_price(sl, key)
        kwargs["slTriggerBy"] = "LastPrice"
    if tp is not None:
        kwargs["takeProfit"] = _fmt_price(tp, key)
        kwargs["tpTriggerBy"] = "LastPrice"
    try:
        execute_with_retry(
            f"grid_trading_stop_{symbol}",
            lambda s: s.set_trading_stop(**kwargs),
            max_retries=1,
        )
        return True
    except Exception as e:
        if _is_known_ok(str(e), (34040,)):
            return True
        add_grid_log(f"Помилка set_trading_stop {symbol}: {e}", "api", key)
        return False
