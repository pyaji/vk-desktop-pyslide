"""Отступы и размеры — единственные константы вида (PLAN.md §3.6).

Никаких «токенов темы»: цвета живут в `theme.py` (QPalette), здесь — только пиксели и кегли.
"""

from __future__ import annotations

# Отступы панелей и элементов
PAD_H = 8
PAD_V = 6
PAD_LIST_ITEM = 8

# Скругления (применяются через QSS по objectName/property)
RADIUS = 12
RADIUS_BUBBLE = 16

# Кегли (порт размерной шкалы оригинала, но без переноса CSS)
FONT_TEXT = 13
FONT_SUBTITLE = 12
FONT_META = 11

# Каркас окна
CONVO_LIST_WIDTH = 300
MIN_WINDOW_WIDTH = 760
MIN_WINDOW_HEIGHT = 520

# Аватары и иконки
AVATAR_SIZE = 50
AVATAR_SIZE_SMALL = 28
ICON_SIZE = 24
