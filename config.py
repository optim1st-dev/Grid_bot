"""
config.py — Конфігурація Grid Bot Standalone (ТЗ v1.00).

Читає налаштування зі змінних середовища (Render → Environment).
"""

import os

# API-ключі Bybit
API_KEY = os.getenv("BYBIT_API_KEY", "").strip()
API_SECRET = os.getenv("BYBIT_API_SECRET", "").strip()

# Режим роботи: demo / testnet / live
ACCOUNT_MODE = os.getenv("BYBIT_MODE", "demo").lower()

# PIN-код (поки не використовується; зарезервовано під захист критичних дій)
WEB_PASSWORD = os.getenv("WEB_PASSWORD", "").strip()

# Порт (Render передає автоматично)
PORT = int(os.getenv("PORT", "10000"))
