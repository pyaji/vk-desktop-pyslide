# -*- mode: python ; coding: utf-8 -*-
"""Спецификация PyInstaller (PLAN.md §11, веха M12).

Сборка из корня репозитория:

    pyinstaller packaging/vk.spec

onedir, не onefile: у onefile холодный старт ~2 с на антивирусах и ложные срабатывания.
Установщик (NSIS/dmg/AppImage) добавляется в M12 поверх этой сборки.
"""

import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = collect_data_files("vk_desktop")  # qss/, иконки, i18n
hiddenimports = collect_submodules("vk_desktop")

a = Analysis(
    [os.path.join(ROOT, "src", "vk_desktop", "__main__.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="vk-desktop-qt",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # GUI-приложение: консольного окна нет, логи — в файл каталога данных (M12).
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="vk-desktop-qt",
)
