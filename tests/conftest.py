"""pytest-окружение: headless Qt и переиспользование QApplication между тестами (PLAN.md §11).

`QT_QPA_PLATFORM=offscreen` ставится до импорта Qt — иначе импорт уже поднимет xcb-платформу.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("VK_DESKTOP_SCHEME", "light")
