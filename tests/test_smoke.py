"""Смоук M0: приложение собирается, окно открывается, тема применяется, бинарь стартует.

Запуск: `pytest -q` (см. `tests/conftest.py` — offscreen).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QSplitter, QStackedWidget

from vk_desktop import resources
from vk_desktop.main import build_app
from vk_desktop.ui import theme

SRC_ROOT = Path(__file__).resolve().parents[1]


def test_application_window_opens(qtbot) -> None:
    app, _state, window = build_app([sys.argv[0]])
    qtbot.addWidget(window)

    # После setStyleSheet Qt оборачивает базовый стиль в QStyleSheetStyle — значит QSS применён.
    assert app.style().inherits("QStyleSheetStyle")
    assert isinstance(window.centralWidget(), QStackedWidget)
    assert window.windowTitle() == "VK"

    window.show()
    assert window.isVisible()
    assert not window.isMaximized()


def test_base_style_is_fusion(qtbot) -> None:
    """Базовый стиль — Fusion (§3.6): нативный `windowsvista` ломает тёмную палитру.

    Проверка через снятие QSS: `QStyleSheetStyle` — обёртка над базовым стилем, публичного
    `baseStyle()` у неё нет.
    """
    app, _state, _window = build_app([sys.argv[0]])
    style_sheet = app.styleSheet()
    app.setStyleSheet("")
    try:
        style = app.style()
        assert style.metaObject().className() == "QFusionStyle"
        assert style.objectName() == "fusion"
    finally:
        app.setStyleSheet(style_sheet)


def test_messenger_pane_is_splitter(qtbot) -> None:
    _app, _state, window = build_app([sys.argv[0]])
    qtbot.addWidget(window)
    window.show_messenger()

    stack = window.centralWidget()
    assert isinstance(stack, QStackedWidget)
    assert stack.currentIndex() == 1
    assert isinstance(stack.currentWidget(), QSplitter)


def test_connection_status_goes_to_statusbar(qtbot) -> None:
    _app, state, window = build_app([sys.argv[0]])
    qtbot.addWidget(window)

    state.connection_changed.emit("connected")
    assert window.statusBar().currentMessage() == "connected"


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_palette_roles_are_painted(qtbot, scheme: str) -> None:
    """Все роли из PLAN.md §3.6 заданы — иначе Fusion в тёмной теме даст чёрный на чёрном."""
    app, _state, _window = build_app([sys.argv[0]])
    applied = theme.apply_theme(app, scheme)  # type: ignore[arg-type]
    assert applied == scheme

    palette = app.palette()
    role = QPalette.ColorRole
    window_lightness = palette.color(role.Window).lightness()
    assert window_lightness < 128 if scheme == "dark" else window_lightness > 128
    for checked in (role.WindowText, role.Text, role.Base, role.Button, role.ButtonText):
        assert palette.color(checked).isValid()
    # Контраст текста к фону: грубая, но реальная проверка читаемости.
    background = palette.color(role.Window).lightness()
    foreground = palette.color(role.WindowText).lightness()
    assert abs(background - foreground) > 100


def test_dark_and_light_palettes_differ(qtbot) -> None:
    app, _state, _window = build_app([sys.argv[0]])

    theme.apply_theme(app, "light")
    light = app.palette().color(QPalette.ColorRole.Window).name()
    theme.apply_theme(app, "dark")
    dark = app.palette().color(QPalette.ColorRole.Window).name()
    assert light != dark


def test_qss_budget_and_no_hardcoded_colors() -> None:
    """§3.6: один QSS ≤ 120 строк; §10.9: цвета — из QPalette, в QSS только palette(...)."""
    qss = resources.qss_text()
    assert len(qss.splitlines()) <= 120
    # Селектор по objectName (`QPlainTextEdit#composer`) — не цвет, комментарии вырезаем.
    body = re.sub(r"/\*.*?\*/", "", qss, flags=re.DOTALL)
    offenders = re.findall(r"#[0-9a-fA-F]{3,8}\b|\argb\(", body)
    assert not offenders, f"цвета в QSS: {offenders}"


def test_entrypoint_starts_headless() -> None:
    """Прямо DoD M0: `python -m vk_desktop` открывает окно (offscreen) и корректно выходит."""
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "VK_DESKTOP_SMOKE": "1"}
    result = subprocess.run(
        [sys.executable, "-m", "vk_desktop"],
        cwd=SRC_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
