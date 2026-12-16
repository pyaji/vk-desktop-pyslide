"""Точка входа: приложение, тема, состояние, окно (PLAN.md §15.1, §3.6).

Тема выбирается переменной `VK_DESKTOP_SCHEME` (`system`|`light`|`dark`, по умолчанию `system`)
до появления настроек в M6. `VK_DESKTOP_SMOKE=1` закрывает окно сразу после показа — этим CI
проверяет, что собранный бинарь реально стартует (в offscreen-режиме).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from typing import cast

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from vk_desktop import __version__
from vk_desktop.state.app_state import AppState
from vk_desktop.ui import theme
from vk_desktop.ui.main_window import MainWindow

_ORG_NAME = "vk-desktop"
_APP_NAME = "vk-desktop-qt"


def _application(argv: Sequence[str] | None) -> QApplication:
    """Существующее приложение переиспользуется — иначе pytest-qt создаст второе."""
    existing = QApplication.instance()
    if isinstance(existing, QApplication):
        return existing
    return QApplication(list(argv) if argv is not None else sys.argv)


def build_app(argv: Sequence[str] | None = None) -> tuple[QApplication, AppState, MainWindow]:
    app = _application(argv)
    app.setOrganizationName(_ORG_NAME)
    app.setApplicationName(_APP_NAME)
    app.setApplicationDisplayName("VK")
    app.setApplicationVersion(__version__)
    # Linux: WM_CLASS и поиск .desktop-файла; на Win/mac безвредно.
    app.setDesktopFileName(_APP_NAME)

    scheme = os.environ.get("VK_DESKTOP_SCHEME", "system")
    if scheme not in ("system", "light", "dark"):
        scheme = "system"
    theme.apply_theme(app, cast("theme.Scheme", scheme))

    state = AppState()
    window = MainWindow(state)
    return app, state, window


def main(argv: Sequence[str] | None = None) -> int:
    app, _state, window = build_app(argv)
    window.show()
    if os.environ.get("VK_DESKTOP_SMOKE") == "1":
        QTimer.singleShot(0, app.quit)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
