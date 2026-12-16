"""Ресурсы пакета: QSS, иконки, i18n (PLAN.md §5).

Доступ — только через `importlib.resources`, чтобы работало и из `pip install -e .`, и из
PyInstaller-сборки (M12).
"""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files
from importlib.resources.abc import Traversable

_PACKAGE = "vk_desktop.resources"


@lru_cache(maxsize=8)
def _traversable(relative: str) -> Traversable:
    path = files(_PACKAGE)
    for part in relative.split("/"):
        path = path.joinpath(part)
    return path


@lru_cache(maxsize=8)
def read_text(relative: str) -> str:
    """Текст ресурса по пути внутри пакета, например `qss/base.qss`."""
    return _traversable(relative).read_text(encoding="utf-8")


def qss_text() -> str:
    return read_text("qss/base.qss")
