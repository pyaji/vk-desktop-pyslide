"""Главное окно: каркас из PLAN.md §3.5 (QStackedWidget Auth⇄Messenger + QSplitter).

В M0 здесь только каркас и заглушки панелей: конкретные виджеты появляются в M6 (список диалогов)
и M7 (переписка). Никаких данных и сети — только структура и объектные имена под QSS/тесты.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QMainWindow,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from vk_desktop.state.app_state import AppState
from vk_desktop.ui import metrics

_INDEX_AUTH = 0
_INDEX_MESSENGER = 1


def _placeholder(object_name: str, text: str) -> QWidget:
    """Временная панель до своей вехи; имя объекта фиксируем — по нему пишутся QSS и тесты."""
    panel = QWidget()
    panel.setObjectName(object_name)
    layout = QVBoxLayout(panel)
    label = QLabel(text)
    label.setObjectName(f"{object_name}Placeholder")
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(label)
    return panel


class MainWindow(QMainWindow):
    def __init__(self, state: AppState) -> None:
        super().__init__()
        self._state = state
        self.setObjectName("MainWindow")
        self.setWindowTitle("VK")
        self.setMinimumSize(metrics.MIN_WINDOW_WIDTH, metrics.MIN_WINDOW_HEIGHT)

        self._stack = QStackedWidget()
        self._stack.setObjectName("RootStack")
        self._stack.addWidget(_placeholder("AuthView", "Вход — появится в M3"))
        self._stack.addWidget(self._messenger_pane())
        self._stack.setCurrentIndex(_INDEX_AUTH)
        self.setCentralWidget(self._stack)

        self.statusBar().showMessage("Не авторизован")
        self._state.connection_changed.connect(self._on_connection_changed)

    def _messenger_pane(self) -> QWidget:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("MessengerSplit")
        splitter.addWidget(_placeholder("ConvoListPane", "Список диалогов — M6"))
        splitter.addWidget(_placeholder("ConvoViewPane", "Переписка — M7"))
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([metrics.CONVO_LIST_WIDTH, 0])
        splitter.setChildrenCollapsible(False)
        return splitter

    def show_messenger(self) -> None:
        """Переключение Auth ⇄ Messenger (порт `watch(viewer.id)` из `App.vue`)."""
        self._stack.setCurrentIndex(_INDEX_MESSENGER)

    def _on_connection_changed(self, status: str) -> None:
        self.statusBar().showMessage(status)
