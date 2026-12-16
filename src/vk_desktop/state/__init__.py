"""Состояние приложения: один `AppState` + гранулярные сигналы (PLAN.md §3.3).

Мутации — только из `actions/`. Импорт `ui` и `actions` запрещён (`tests/test_architecture.py`).
"""

from vk_desktop.state.app_state import AppState

__all__ = ["AppState"]
