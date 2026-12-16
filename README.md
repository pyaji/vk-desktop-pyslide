# vk-desktop-qt

Порт [VK Desktop](https://github.com/VKCOM/vk-desktop) (Vue 3 + Electron) на **нативные Qt Widgets**
(PySide6, Python 3.12+). Это **не** обёртка над веб-версией: `QWebEngineView` нет и не будет.

Полный план, решения и вехи — в [PLAN.md](PLAN.md). Поведение и протокол VK берутся из исходника
`../vk-desktop`, он остаётся исполняемой спецификацией.

## Текущее состояние

Веха **M0** (скелет): приложение собирается, открывает окно с каркасом «вход ⇄ диалоги | переписка»,
применяет светлую/тёмную/системную палитру, запускается headless в CI. Функциональности ещё нет:
авторизация — M3, API и longpoll — M1/M5, списки — M6, переписка — M7/M8.

## Запуск

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m vk_desktop          # или: vk-desktop-qt
pytest -q                     # headless: QT_QPA_PLATFORM=offscreen подставляется в conftest
```

Переменные окружения (до появления настроек в M6):

| Переменная | Значения | Назначение |
|---|---|---|
| `VK_DESKTOP_SCHEME` | `system` (по умолч.) \| `light` \| `dark` | тема оформления |
| `VK_DESKTOP_SMOKE` | `1` | закрыть окно сразу после показа (используется CI) |
| `QT_QPA_PLATFORM` | `offscreen` | запуск без дисплея |

## Поддерживаемые системы

Windows 10+ x64 · macOS 12+ · Linux x86_64/arm64 (Qt 6.7+).

Осознанные отличия от Electron-оригинала (см. PLAN.md §3.11, §3.12):

- Windows 7 и 32-битные сборки не поддерживаются (Qt 6 их не поддерживает);
- проверка орфографии, которую давал Chromium, в MVP отсутствует;
- кастомный титлбар и перенос CSS/иконинок `vkui` не делаются — вид задаёт `Fusion` + `QPalette`.

## Структура и границы слоёв

`src/vk_desktop/`: `domain`/`dto`/`converters` (без Qt) → `core` (сеть, longpoll, хранение) →
`state` (единственный стор + сигналы) → `actions` (единственный мутатор стора) → `ui` (виджеты).
Границы сторожит [`tests/test_architecture.py`](tests/test_architecture.py), правила — PLAN.md §5.

## Лицензия

Apache-2.0 (как у оригинала).
