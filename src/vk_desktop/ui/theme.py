"""Палитра и стиль (PLAN.md §3.6).

Никакого переноса CSS из оригинала: `Fusion` + `QPalette` + один короткий QSS на форм-фактор.
Визуальное сходство пиксель-в-пиксель — не цель порта.
"""

from __future__ import annotations

from typing import Final, Literal

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from vk_desktop import resources
from vk_desktop.ui import metrics

Scheme = Literal["system", "light", "dark"]
Resolved = Literal["light", "dark"]

_R = QPalette.ColorRole
_G = QPalette.ColorGroup

# 13 ролей на палитру — ровно те, что перечислены в §3.6, плюс Link/BrightText для ссылок и ошибок.
_LIGHT: Final[dict[_R, str]] = {
    _R.Window: "#edeef0",
    _R.Base: "#ffffff",
    _R.Text: "#19191a",
    _R.WindowText: "#19191a",
    _R.Highlight: "#4a76a8",
    _R.HighlightedText: "#ffffff",
    _R.ToolTipBase: "#ffffff",
    _R.ToolTipText: "#19191a",
    _R.Button: "#e1e3e6",
    _R.ButtonText: "#19191a",
    _R.PlaceholderText: "#818c99",
    _R.Link: "#4a76a8",
    _R.BrightText: "#d10000",
}

_DARK: Final[dict[_R, str]] = {
    _R.Window: "#19191a",
    _R.Base: "#232324",
    _R.Text: "#e1e3e6",
    _R.WindowText: "#e1e3e6",
    _R.Highlight: "#4a76a8",
    _R.HighlightedText: "#ffffff",
    _R.ToolTipBase: "#2c2c2e",
    _R.ToolTipText: "#e1e3e6",
    _R.Button: "#2c2c2e",
    _R.ButtonText: "#e1e3e6",
    _R.PlaceholderText: "#8f9194",
    _R.Link: "#71aaeb",
    _R.BrightText: "#ff6b6b",
}

# В тёмной теме Fusion-ный «disabled» почти нечитаем — задаём явно.
_DISABLED: Final[dict[_R, str]] = {
    _R.WindowText: "#8f9194",
    _R.Text: "#8f9194",
    _R.ButtonText: "#8f9194",
}


def resolve_scheme(app: QApplication, scheme: Scheme = "system") -> Resolved:
    """`system` → системная тема через `QStyleHints.colorScheme()` (Qt 6.5+)."""
    if scheme != "system":
        return scheme
    hints = app.styleHints()
    getter = getattr(hints, "colorScheme", None)
    if getter is None:  # Qt < 6.5
        return "light"
    return "dark" if getter() == Qt.ColorScheme.Dark else "light"


def build_palette(resolved: Resolved) -> QPalette:
    palette = QPalette()
    source = _DARK if resolved == "dark" else _LIGHT
    for role, hex_value in source.items():
        palette.setColor(role, QColor(hex_value))
    for role, hex_value in _DISABLED.items():
        palette.setColor(_G.Disabled, role, QColor(hex_value))
    return palette


def apply_theme(app: QApplication, scheme: Scheme = "system") -> Resolved:
    """Ставит стиль, палитру, QSS и кегль. Возвращает применённую тему (для лога и тестов)."""
    app.setStyle("Fusion")
    resolved = resolve_scheme(app, scheme)
    app.setPalette(build_palette(resolved))
    app.setStyleSheet(resources.qss_text())
    font = QFont()
    font.setPointSize(metrics.FONT_TEXT)
    app.setFont(font)
    return resolved
