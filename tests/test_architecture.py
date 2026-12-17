"""Импорт-границы слоёв (PLAN.md §5, §10.6) — порт ESLint-правил `import-x/no-restricted-paths`.

Проверяются правила над всеми модулями `src/vk_desktop`:

1. `domain`, `dto`, `converters` — без Qt вообще (переносимое ядро тестируется без GUI).
2. `domain`, `dto`, `converters`, `core`, `resources` — без `ui`, `state`, `actions`.
3. `state` — без `ui` и `actions`.
4. `actions` — без `ui`.
5. `ui` — без сетевых модулей ядра; сеть только через `actions/`, исключение (явная лицензия) —
   `core.image_cache`, плюс `core.i18n`/`core.utils`/`core.constants` как чистые утилиты.
6. Ничто в пакете — без `tools/`: скрипты разработки (съёмка фикстур, генераторы) живут вне
   приложения и не должны становиться его зависимостью.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "vk_desktop"
ROOT = "vk_desktop"

QT_ROOTS = {"PySide6", "PyQt6", "PySide2", "PyQt5"}
NO_QT_LAYERS = {"domain", "dto", "converters"}
NO_UPPER_LAYERS = {"domain", "dto", "converters", "core", "resources"}
FORBIDDEN_FOR = {
    "state": {"ui", "actions"},
    "actions": {"ui"},
}
# Модули ядра, которые UI обязан вызывать через actions/ (PLAN.md §3.4, §10.3).
UI_FORBIDDEN_CORE = {
    f"{ROOT}.core.api",
    f"{ROOT}.core.auth",
    f"{ROOT}.core.qr_auth",
    f"{ROOT}.core.engine",
    f"{ROOT}.core.uploader",
    f"{ROOT}.core.storage",
    f"{ROOT}.core.secrets",
    f"{ROOT}.core.ratelimit",
}

LAYER_NAMES = {"ui", "state", "actions", "core", "domain", "dto", "converters", "resources"}


def _module_parts(path: Path) -> tuple[list[str], bool]:
    """Дополненный путь модуля и флаг «это пакет» (`__init__.py`) — нужно для level-импортов."""
    rel = path.relative_to(SRC.parent)
    parts = list(rel.with_suffix("").parts)
    is_package = parts[-1] == "__init__"
    if is_package:
        parts.pop()
    return parts, is_package


def _absolute_target(file_parts: list[str], is_package: bool, node: ast.ImportFrom) -> list[str]:
    """Разрешает относительный импорт в абсолютное имя модуля."""
    package = list(file_parts) if is_package else file_parts[:-1]
    up = node.level - 1
    if up:
        package = package[: len(package) - up]
    return [*package, *(node.module.split(".") if node.module else [])]


def _imports_of(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    parts, is_package = _module_parts(path)
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = ".".join(_absolute_target(parts, is_package, node))
                names.append(base)
                if not node.module:  # `from . import x` — x может быть подмодулем
                    names.extend(f"{base}.{alias.name}" for alias in node.names)
            else:
                assert node.module is not None
                names.append(node.module)
                names.extend(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _layer_of(parts: list[str]) -> str | None:
    if len(parts) >= 2 and parts[0] == ROOT and parts[1] in LAYER_NAMES:
        return parts[1]
    return None


@pytest.mark.parametrize("path", sorted(SRC.rglob("*.py")), ids=lambda p: str(p.relative_to(SRC)))
def test_import_boundaries(path: Path) -> None:
    parts, _is_package = _module_parts(path)
    layer = _layer_of(parts)
    imports = _imports_of(path)

    for name in imports:
        assert not name.startswith("tools."), (
            f"приложение не должно импортировать tools/: {path.name} → {name}"
        )

    if layer is None:  # vk_desktop/__init__.py, main.py, __main__.py — координация, правила нет
        return

    for name in imports:
        root = name.split(".", 1)[0]
        imported_layer = _layer_of(name.split("."))

        if layer in NO_QT_LAYERS:
            assert root not in QT_ROOTS, f"{layer} не должен импортировать Qt: {path.name} → {name}"

        if layer in NO_UPPER_LAYERS and imported_layer in {"ui", "state", "actions"}:
            pytest.fail(f"{layer} не должен импортировать {imported_layer}: {path.name} → {name}")

        forbidden = FORBIDDEN_FOR.get(layer, set())
        if imported_layer in forbidden:
            pytest.fail(f"{layer} не должен импортировать {imported_layer}: {path.name} → {name}")

        if layer == "ui" and name in UI_FORBIDDEN_CORE:
            pytest.fail(
                f"ui не должен импортировать {name} напрямую — только через actions/: {path.name}"
            )
