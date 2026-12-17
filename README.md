# vk-desktop-qt

Клиент «ВКонтакте» для рабочего стола на **нативных Qt Widgets** (PySide6, Python 3.12+) — порт
[vk-desktop](https://github.com/danyadev/vk-desktop) (Vue 3 + Electron).

**Это не обёртка над веб-версией.** `QWebEngineView` в проекте нет и не будет: интерфейс строят
`QAbstractItemModel` + `QStyledItemDelegate`, сеть — `QNetworkAccessManager`, оформление — `Fusion`
палитра плюс один небольшой QSS. Цель — нативное поведение и память ~100 МБ вместо Chromium-процессов.

> **Проект в разработке.** Готово ядро сетевого протокола (веха M1), пользовательского интерфейса
> пока нет: приложение открывается пустым каркасом. Дорожная карта и состояние — в
> [PLAN.md §9](PLAN.md), текущие шаги — в [PLAN.md §15](PLAN.md).

Не является продуктом VK и не аффилирован с ООО «ВКонтакте»; использует открытый протокол VK API.
Ответственность за соответствие [условиям использования VK](https://vk.com/terms) лежит на
пользователе; снапшоттер и клиент намеренно ограничены читающими запросами, а запросы упираются в лимитер 3/с как в оригинале.

## Происхождение кода

Это **AI-driven порт**. Код написан агентом: связка **DeepSeek Harness** + модель
**qwen3.8-flash-next**, развёрнутая в **strata**. Человек формулирует задачи, принимает
архитектурные решения и выбирает варианты (PySide6 вместо PyQt6, отказ от любой веб-обёртки и от
CSS-паритета, схема хранения секретов, источник тестовых фикстур, лицензия), проверяет результат и
отвечает за публикацию; агент читает оригинал, пишет код и тесты, гоняет проверки.

Мы не приписываем себе эту работу: каждый коммит помечен трейлером
`Generated-by: DeepSeek Harness + qwen3.8-flash-next (strata)`, подробности — в
[NOTICE](NOTICE). Логика и протокол вторичны по отношению к
[vk-desktop](https://github.com/danyadev/vk-desktop): при расхождении прав не мы, а оригинал —
расхождения сознательные обязаны быть перечислены в докстрингах и в PLAN.md.

## Что уже работает

Ядро протокола под `mypy --strict`, 132 теста, CI на трёх ОС:

| Модуль | Назначение |
|---|---|
| `core/constants.py` | версии, таймауты, backoff, `app_id`/`secret`/`scope`, списки методов, коды ошибок, флаги longpoll |
| `core/errors.py` | `ApiError` / `FetchError` / `AbortError` / `MethodError` / `ExecuteError` |
| `core/utils.py` | `scalar_to_str`, `to_url_params`, `random_int`, `is_non_empty`, `backoff_delay_ms` (equal jitter, целые сдвиги) |
| `core/ratelimit.py` | `Semaphore(3, 1000 мс)` + протокол `Scheduler` (`TimerScheduler` / `SleepScheduler` / `FakeScheduler`) |
| `core/transport.py` | `Transport`-протокол: `QNAMTransport` для GUI, `UrllibTransport` для CLI |
| `core/api.py` | порт `Api.ts`: ретраи с jitter, обработчики `error 5`/`6`/`14`, общий gate refresh-токена, `fetch_many`/`fetch_parallel`, батчинг через `execute` |
| `core/json_serializer.py` | порт `misc/jsonSerializer.ts` (`Map`/`Set`/`undefined` в JSON) |
| `core/storage.py` | `JsonStorage`: атомарная запись (`os.replace`) + `fsync`, `0600` для приватных файлов, файловый и in-memory бэкенды |
| `tools/redact.py` | детерминированное обезличивание ответов VK перед коммитом фикстур |
| `tools/snap_fixtures.py` | разовый снимок ответов API (токен — в один запуск) |

Дальше по плану: DTO и конвертеры (M2), авторизация (M3), longpoll (M5), список диалогов (M6),
переписка (M7–M8), загрузки (M9), модалки (M10), поиск (M11), установщики (M12).

## Запуск

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m vk_desktop          # или: vk-desktop-qt
pytest -q                     # headless: QT_QPA_PLATFORM=offscreen подставляется в conftest
```

Проверки стиля и типов: `ruff format . && ruff check . && mypy`.

Переменные окружения (до появления настроек в M6):

| Переменная | Значения | Назначение |
|---|---|---|
| `VK_DESKTOP_SCHEME` | `system` (по умолч.) \| `light` \| `dark` | тема оформления |
| `VK_DESKTOP_SMOKE` | `1` | закрыть окно сразу после показа (используется CI) |
| `QT_QPA_PLATFORM` | `offscreen` | запуск без дисплея |

## Съёмка фикстур

Тесты протокола работают на ответах **реального** аккаунта, поэтому в репозиторий они попадают
только обезличенными (PLAN.md §15.2). Токен берётся из `--token` или `VK_FIXTURES_TOKEN`, на диск не
пишется и проверяется на утечку перед записью каждого файла.

```bash
python -m tools.snap_fixtures --dry-run --peer 123456 --query "привет" --longpoll-wait 10 --error-samples
VK_FIXTURES_TOKEN=… python -m tools.snap_fixtures --peer-limit 3 --error-samples
git diff -- tests/fixtures/vk        # обязательный ручной просмотр
```

Гарантии инструментов:

* только читающие методы — приложение не отправит сообщения и не изменит настройки;
* один `Redactor` на запуск: id отображаются детерминированно и **согласованно между файлами**
  (беседа ↔ сообщение ↔ автор), повторный снимок даёт побайтово те же файлы;
* сохраняются структура, порядок ключей, длины текстов и вид идентификаторов — фикстуры пригодны для
  тестов вёрстки и пагинации; секреты и персональные данные (`access_token`, `key`, `hash`, телефоны,
  почты) вырезаются, ссылки на вложения и `upload_url` → `https://stub.invalid/…`;
* сводка подмен и незнакомые ключи пишутся в `manifest.json`.

## Архитектура

`src/vk_desktop/`: `domain`/`dto`/`converters` (без Qt) → `core` (сеть, longpoll, хранение) →
`state` (единственный стор + сигналы) → `actions` (единственный мутатор стора) → `ui` (виджеты).

Границы сторожит [`tests/test_architecture.py`](tests/test_architecture.py): домен и DTO нельзя
зависеть от Qt, `ui` нельзя обращаться к сети напрямую (только через `actions/`), приложению нельзя
импортировать `tools/`. Полный свод правил — PLAN.md §5 и §10; там же причины каждого запрета.

## Поддерживаемые системы

Windows 10+ x64 · macOS 12+ · Linux x86_64/arm64 (Qt 6.7+).

Осознанные отличия от Electron-оригинала (PLAN.md §3.11, §3.12):

- Windows 7 и 32-битные сборки не поддерживаются — Qt 6 их не поддерживает;
- проверка орфографии, которую давал Chromium, в MVP отсутствует;
- кастомный титлбар и перенос CSS/иконинок `vkui` не делаются: вид задаёт `Fusion` + `QPalette`,
  визуальное сходство с оригиналом не является целью.

## Участие

1. Ветку от `master`, перед коммитом — `ruff format . && ruff check . && mypy && pytest -q`.
2. Любое изменение поведения протокола — со ссылкой на файл и строку оригинала в сообщении коммита
   (`Api.ts:212` и т. п.): порт обязан совпадать с vk-desktop, расхождения фиксируются в докстрингах.
3. Любая задержка (`sleep`, `QTimer`) — только через `Scheduler` из `core/ratelimit.py`, иначе ядро
   нельзя протестировать без событийного цикла (PLAN.md §10.15).
4. Новая веха обязана оставить приложение запускаемым; UI-код сопровождается тестом с
   `QT_QPA_PLATFORM=offscreen`.
5. Каждый коммит содержит трейлер `Generated-by: DeepSeek Harness + qwen3.8-flash-next (strata)` —
   происхождение кода не скрывается (правило PLAN.md §10.16).

## Лицензия

**MIT** (см. [LICENSE](LICENSE)) — см. также [NOTICE](NOTICE): часть логики переведена с
TypeScript-кода [vk-desktop](https://github.com/danyadev/vk-desktop) (Copyright © danyadev,
Apache-2.0, текст — [LICENSE.upstream](LICENSE.upstream)), поэтому при распространении сохраняйте
`LICENSE`, `LICENSE.upstream` и `NOTICE`.

VK, «ВКонтакте» и связанные обозначения — торговые марки ООО «ВКонтакте».
