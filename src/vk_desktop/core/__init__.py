"""Ядро приложения: сеть, longpoll, хранение, секреты, утилиты (PLAN.md §3.2, §8).

Qt здесь разрешён (QNAM/QTimer/QThread — асинхронный I/O в GUI-потоке), но импорт
`ui`, `state`, `actions`, `converters` запрещён (`tests/test_architecture.py`).
Константы протокола — только в `core/constants.py` (PLAN.md §10.8).
"""
