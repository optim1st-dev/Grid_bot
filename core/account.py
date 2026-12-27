"""
core/account.py — відстеження UID та балансу акаунта Bybit.

Містить:
- account_state       — {uid, balance}
- update_account_info — запит UID і балансу
- get_balance         — float поточного балансу
- get_account_state   — копія стану для API/UI
"""

from config import API_KEY, API_SECRET
from core.bybit_client import execute_with_retry, connection_state

# Публічний стан акаунта
account_state = {
    "uid": "Завантаження...",
    "balance": "0.00",
}


def update_account_info():
    """
    Оновлює account_state (UID і баланс USDT).

    Алгоритм:
    1. Якщо API-ключі порожні — connection_state → offline, вихід.
    2. Якщо uid ще "Завантаження..." — get_api_key_information → userID.
    3. Для accountType в ("UNIFIED", "CONTRACT") — get_wallet_balance(coin="USDT"):
       знайти запис coin==USDT, взяти walletBalance або equity, записати balance.
    4. При помилці uid = "Недоступно".
    """
    if not API_KEY or not API_SECRET:
        connection_state["status"] = "offline"
        connection_state["label"] = "Немає API-ключів"
        return

    if account_state["uid"] in ("Завантаження...", "Недоступно"):
        try:
            info = execute_with_retry(
                "get_api_key_information",
                lambda s: s.get_api_key_information()
            )
            uid = info.get("result", {}).get("userID")
            if uid:
                account_state["uid"] = str(uid)
        except Exception:
            account_state["uid"] = "Недоступно"

    for acc_type in ("UNIFIED", "CONTRACT"):
        try:
            bal_resp = execute_with_retry(
                f"get_wallet_balance_{acc_type}",
                lambda s: s.get_wallet_balance(accountType=acc_type, coin="USDT")
            )
            acc_list = bal_resp.get("result", {}).get("list", [])
            if acc_list:
                for c in acc_list[0].get("coin", []):
                    if c.get("coin") == "USDT":
                        val = c.get("walletBalance") or c.get("equity") or "0"
                        account_state["balance"] = f"{float(val):.2f}"
                        return
        except Exception:
            continue


def get_balance() -> float:
    """Повертає float поточного балансу USDT (0.0 якщо невідомо)."""
    try:
        return float(account_state.get("balance", 0))
    except Exception:
        return 0.0


def get_account_state() -> dict:
    """Повертає копію account_state для API/UI."""
    return dict(account_state)
