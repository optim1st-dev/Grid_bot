"""
grid_bot/__init__.py — пакет бізнес-логіки Grid Bot.

Містить:
- state      — глобальний стан, дефолти, логування
- calc       — чиста математика (safety/TP/SL/avg/qty)
- storage    — персистенс на Google Диск
- exchange   — обгортки Bybit API
- safety     — логіка safety-ліміток
- cycle      — життєвий цикл інстансу
- recovery   — відновлення після рестарту
- engine     — оркестрація
- routes     — HTTP API
- web/*      — інтерфейс
"""
