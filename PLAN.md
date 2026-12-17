# PLAN.md — порт VK Desktop на Qt Widgets (PySide6)

Порт **не** обёртка и **не** перенос вёрстки: целевое приложение — нативное Qt Widgets,
без QWebEngineView, без CSS-совместимости, без попытки воспроизвести пиксель-в-пиксель оригинал
(см. §1.2 — это осознанное решение, а не упрощение).

Исходник-спецификация: `../vk-desktop` (Vue 3 + TSX + Electron 22, 21 710 строк TS/TSX + 6 382 строки CSS).
Он остаётся **исполняемой спецификацией протокола VK**: оттуда берутся константы longpoll, список
методов, форматы ответов, семантика `peer_id`/`cmid`. Порт не правится «по памяти» — при расхождении
поведения эталон = поведение собранного `vk-desktop`.

Ключевые решения (TL;DR):

| Вопрос | Решение | См. |
|---|---|---|
| Биндинги | ✅ **PySide6** (LGPL); PyQt6 (GPL/коммерция) не берём | §3.1 |
| UI-технология | Только QWidgets + QAbstractItemModel + QStyledItemDelegate. QML — нет | §3.4 |
| Внешний вид | QStyle `Fusion` + QPalette (light/dark/system) + один QSS ~80 строк | §3.6 |
| Сеть | `QNetworkAccessManager` в GUI-потоке (async), `QThreadPool` только для CPU-работ | §3.2 |
| Longpoll | Долгие запросы тем же QNAM + `QTimer`; **не** отдельный Python-поток | §3.2 |
| Состояние | Один `AppState(QObject)` со словарями + гранулярные `Signal`; никакой «реактивности» | §3.3 |
| Списки | Модель+делегат на 100% случаев (диалоги, история, поиск, вложения) | §3.4 |
| Роутер | `QStackedWidget` (Auth⇄Messenger) + `QSplitter`; роутера нет | §3.5 |
| Платформы | ✅ Win 10+ x64, macOS 12+, Linux x86_64/arm64. **Win7, ia32, macOS <12 — dropout** | §3.11 |
| Секреты (токены) | ✅ **Принято B**: мастер-ключ в OS-хранилище (DPAPI / Keychain / Secret Service) + AES-GCM для `accounts.json`, явный фолбэк plaintext+0600. M3 = 8–11 чд | §3.7.1, §14.1 |
| Орфография | В MVP **нет**. Цель на M8+ — подчёркивание по hunspell-словарям (`pyenchant`), решения по деньгам нет | §3.12 |
| Оценка | MVP (M0–M8: вход, диалоги, история, текст) ≈ 62–83 чд; полный паритет (M0–M12) ≈ 84–115 чд (с учётом принятых секретов B, §14.1) | §9 |
| Статус | **M1 закрыта** (кроме съёмки фикстур: снапшоттер готов, запуск разовый — за человеком): ядро сети `core/api.py` + `ratelimit`/`transport`/`utils`/`storage`/`json_serializer` под `mypy --strict`, 132 теста, снапшоттер `tools/snap_fixtures.py` + `tools/redact.py`. Дальше — M2 (`tools/gen_dto.py`) | §9, §15 |

---

## 1. Рамки

### 1.1 Цели

1. Полноценный десктопный мессенджер VK на Qt Widgets: авторизация (пароль+2FA, QR), список диалогов,
   история с ленивой подгрузкой и навигацией к сообщению, отправка/редактирование/удаление/пересылка,
   вложения (фото, файлы, голосовые + воспроизведение, стикеры, ссылки, репосты), поиск по диалогам и
   сообщениям, закреплённые сообщения, статусы прочтения, typing, капча, настройки, мультиаккаунт.
2. Протокольный слой — портированный, а не переизобретённый: ретраи, backoff+jitter, rate limit,
   `execute`-батчи, обработка кодов 5/6/14, longpoll `failed:1|2|4`, resync через `getDiff`+
   `getDiffContent`.
3. Релизные артефакты: `.exe` (Inno), `.dmg`, AppImage/tar.gz; CI с оффскрин-тестами.

### 1.2 Не-цели (что сознательно выбрасывается)

| Не делаем | Почему это вредно в Qt |
|---|---|
| Точное визуальное сходство, цвета/отступы/скругления vkui-tokens | QSS не имеет каскада и специфичности CSS; 1:1 = тысячи правил, вечная поддержка, всё равно «не то» |
| Портирование 6 382 строк CSS и БЕМ-классов | Классы `.ConvoPane__spinner` не имеют смысла без DOM; вместо них QSS на `objectName`+`class` и палитра |
| Две схемы оформления `vkcom`/`vkui` | Одна нативная тема + light/dark. Различие схем — артефакт веба |
| DOM-иерархия компонентов (вложенные flex-блоки) → вложенные QWidget | `QListView` со «строкой-виджетом» (`setItemWidget`) убивает производительность на 5k+ сообщениях. Нужен `paint()` в делегате |
| `<Transition>`, анимации появления/исчезновения, hover-переходы | Кроме функциональных (прогресс загрузки, подсветка нового сообщения) — чистый шум и источники багов |
| Кастомный титлбар (`shouldUseCustomTitlebar`, Win7) | Нативный заголовок `QMainWindow`. Никаких frameless-окон и ручных кнопок |
| Иконки 1-в-1 (89 SVG vkui) | ~30 нужных иконок, монохром, перекрас под палитру |
| `overflow: overlay`, скроллбар-стили | `QScrollBar` + стилизация 10 строками, если вообще понадобится |
| vue-router, `provide/inject`, `exposeFeatures()`, `attachDebugger` (CDP 9229) | В едином процессе не нужны; отладка — `debugpy` |
| @electron/remote, подмена заголовков `X-User-Agent`/`X-Origin` | Упрощение: UA/Origin/Referer ставятся прямо в `QNetworkRequest` |

Отдельно: **QWebEngineView не используется нигде**, включая просмотр фото, стикеров, предпросмотр
ссылок и «открыть vk.com» (это `QDesktopServices.openUrl` в браузер системы).

---

## 2. Бюджет переноса

Исходник (LOC по слоям) → судьба:

| Слой оригинала | LOC | Судьба | Ожидаемо в Python |
|---|---:|---|---:|
| `services/` (Api/Auth/Engine/Uploader/Lang + контракты) | 3 880 | ~60% — DTO-типы, остальное порт 1:1 | 1 600 |
| `model/` (Peer/Message/Convo/History/Lists/Attach) | 2 672 | Порт семантики; ~70% — декларации типов | 900 |
| `converters/` | 849 | Порт 1:1 (механический) | 600 |
| `actions/` | 1 934 | Порт 1:1 → контроллеры | 1 400 |
| `store/` | 437 | Порт → `AppState` + сигналы | 600 |
| `hooks/` | 932 | Частично → `QTimer`/`QShortcut`; остальное не нужно | 250 |
| `misc/` (utils, Semaphore, jsonSerializer, dateTime, translit) | 637 | Порт нужного | 400 |
| `lang/` (ru + типизация) | 588 | Словарь переносится, типизация не нужна | 350 |
| `ui/` (98 `.tsx`) | 9 420 | Переписывается на виджеты/модели/делегаты | 4 200 |
| `main-process/` | 332 | Исключается кроме настроек окна | 120 |
| `*.css` | 6 382 | Не переносится | ~80 (QSS) |
| **Итого (сумма строк таблицы)** | **28 063** | | **≈ 10 500** |

Правило оценки: там, где TS описывает типы, Python либо берёт `dataclass`+`match` (нужно), либо не
берёт ничего (не нужно) — поэтому `model/` и контракты сжимаются сильнее всего, а `actions/` почти нет.

---

## 3. Ключевые архитектурные решения

### 3.1 PyQt6 vs PySide6 — принято: PySide6 ✅

- PyQt6 лицензирован **GPLv3 или коммерчески** (Riverbank). С ним релиз собственного кода под MIT
  (§14.1) невозможен без GPL-сборки или покупки лицензии у Riverbank.
- PySide6 — **LGPL v3**: динамическая линковка, закрытые сборки допустимы, официальная от Qt.
- API различается косметически: `from PySide6.QtWidgets import ...`, `Signal`/`Slot` вместо
  `pyqtSignal`/`pyqtSlot`, `exec()` одинаково, enum-пути одинаковые (`Qt.AlignmentFlag.AlignLeft`).
  Весь код плана пишется под PySide6; при осознанном выборе PyQt6 правки сводятся к импортам и
  декораторам — зафиксировать в `compat.py` (единая точка импорта Qt), чтобы не плодить `if`.

Версия: Python **3.12+** (нужен `match`/`case`, `type`-алиасы, PEP 695 generics при желании),
Qt/PySide6 **6.7+** (нужны `styleHints().colorScheme()`, `QtMultimedia` ffmpeg-backend).
Минимальная проверяемая сборка в CI — 6.7; максимум, что стоит поддержать, — 6.7…6.9.

### 3.2 Сеть и модель потоков

Единственный вариант по умолчанию: **`QNetworkAccessManager` в GUI-потоке**. Он асинхронный, поэтому
долгий longpoll (15 с) и пачка запросов не блокируют UI; отмена — `QNetworkReply.abort()` по
`AbortSignal.timeout`-эквиваленту (`QTimer` + abort, `QNetworkRequest.setTransferTimeout`);
прокси/TLS/cookies — из коробки; заголовки `User-Agent`/`Origin`/`Referer` ставятся на запрос —
вся логика подмены заголовков из `main-process/index.ts` просто исчезает.

- `threading.Thread` и `QThread` **запрещены** для сети: нужен только один Qt event loop, а мостик
  «поток → виджеты» — источник 80% гонок в Qt-приложениях.
- `QThreadPool` + `QRunnable` — только для CPU-работ: парсинг больших ответов (тысячи сообщений в
  `getDiffContent`), ресэмплинг изображений/превью, подсчёт размеров в делегате. Результат — сигнал в
  GUI-поток. Никаких обращений к виджетам из Runnable.
- Rate limiter `Semaphore(3, 1000мс)` из `misc/Semaphore.ts` → `AsyncRateLimiter(QObject)`: очередь
  запросов + `QTimer.singleShot`, никакого сна.
- Ретраи: экспоненциальная задержка `500 * 2**min(n-1,5)` + equal jitter → `QTimer.singleShot(delay, retry)`;
  captcha-модалка и refresh токена — `QObject` с фьючерсом-обёрткой (`PendingOperation`), как
  `globalErrorHandler` в `Api.ts`.

Диаграмма данных:

```
Engine (QNAM longpoll) ──updates──► actions.handle_engine_updates()
                                     │  load_missing_data() → execute-батч (QNAM)
                                     │  converters.from_api_* / from_engine_*
                                     ▼
                              AppState (dict + Signals)   ←── actions.* (единственная точка мутаций)
                                     │  convoChanged / messagesInserted / …
                                     ▼
      ConvosModel / HistoryModel (QAbstractListModel)  ←─ подписаны на нужные сигналы
                                     │  dataChanged / rowsInserted
                                     ▼
      QListView + QStyledItemDelegate (только paint)
```

### 3.3 Состояние: один store + гранулярные сигналы

Vue-реактивность переносится не «обёртками», а **явными сигналами**. Правило: виджет не узнаёт об
изменении, читая словарь, — он подписан на конкретный сигнал. Иначе на одном longpoll-бачте улетит
тысяча `dataChanged`.

```python
class AppState(QObject):
    # списки диалогов: 'main' | 'unread' | 'archive' | 'folder:<id>' | 'unread_folder:<id>'
    list_changed       = Signal(str)
    list_rows_appended = Signal(str, list)      # (list_name, [peer_id, ...])
    list_rows_removed  = Signal(str, list)
    convo_changed      = Signal(int)            # peer_id
    convo_created      = Signal(int)
    connection_changed = Signal(str)            # 'init'|'initFailed'|'connected'|'syncing'
    typing_changed     = Signal(int, list)      # peer_id, [user_id, ...]

    messages_inserted  = Signal(int, list)      # peer_id, [cmid, ...]
    messages_removed   = Signal(int, list)
    message_changed    = Signal(int, int)       # peer_id, cmid
    readstate_changed  = Signal(int, int, int)  # peer_id, in_read_by, out_read_by

    def __init__(self) -> None:
        self.convos: dict[int, Convo] = {}
        self.peers: dict[int, Peer] = {}
        self.lists = Lists.defaults()
        self.sessions: dict[int, ConvoSession] = {}
```

- Мутации — только из `actions/` (`send_message`, `insert_convos`, `handle_engine_updates`, …).
  Виджетам чтение разрешено, запись — запрещена (код-ревью правило).
- `convo_sessions` (viewport, navigation request, selected cmids, load locks) живёт здесь же, как в
  `store/convos.ts`, и **не** в атрибутах виджета: переключение диалога не теряет позицию прокрутки.
- `computed` → методы с инвалидацией по сигналу (например `ConvoViewModel.subtitle` кэширует строку и
  сбрасывает кэш на `message_changed`/`typing_changed`).
- `watch` → `connect`. `debounce`/`throttle` → однократный `QTimer` + `setInterval`-паттерн.

### 3.4 Списки: QAbstractItemModel + делегаты (центральный пункт)

Это то место, где «сохранять стили вредно» превращается в конкретную инженерию. Никаких
`setItemWidget`, никаких виджетов на сообщение и никаких `QWidget`-ов внутри `QListView`:
сообщение рисуется в `QStyledItemDelegate.paint()` (текст, пузырёк, аватар, время, галки, превью).

| Что в вебе | Что в Qt |
|---|---|
| `v-for` по диалогам + ручная пагинация | `ConvosModel(QAbstractListModel)` c `beginInsertRows`/`endInsertRows` по сигналам стора |
| `ConvoMessage` — 1 DOM-узел + CSS | `MessageDelegate.paint()`: метрики через `QFontMetrics`, размеры кэшируются в `sizeHint()` |
| Измерение высоты сообщения DOM-ом | `_metrics_cache: dict[cmid, QSize]`, инвалидация при смене ширины/шрифта (`SizeHintRole`) |
| Виртуализация («окно» истории) | Бесплатно: `QListView` создаёт видимые строки сам |
| `History` с `Gap` | Gap — отдельная строка модели с role `PlaceholderRow` → делегат рисует «сообщения скрыты/загружаются» |
| `topFiller` + `viewportPosition` | Не нужны. Ленивая подгрузка — по `verticalScrollBar().valueChanged` (порог N строк от края) + `scrollToItem(row, PositionAtCenter)` |
| «Вниз» кнопка, sticky pinned | `QPushButton` поверх viewport (`setViewportMargins` / overlay-виджет) |
| `<img loading="lazy">` | Делегат не грузит сам: модель по `Qt.ItemDataRole.DecorationRole` отдаёт кэш-хит, иначе `ImageLoader.request(url)`; по завершении — `dataChanged(index)`. Отмена при уходе строки из viewport |
| `ConvoTyping`, `SyncStatus` | Отдельные виджеты-панели, подписанные на сигналы |
| `ActionMenu` (свои поповеры) | `QMenu` (+ `QStyle` палитра). Подменю/иконки — стандартно |
| `@floating-ui` Popper | `QMenu` или `QWidget` с флагом `Qt.WindowType.Popup`; позиционирование вручную через `availableGeometry()` экрана |
| Модальные оверлеи | `QDialog` (`exec()` или `open()` для non-modal), `MessageViewerModal` → `QDialog` со своим `QListView` |

Требования к моделям (фиксируем как стандарт):

1. Один индекс = одна строка. Никаких «виртуальных» индексов на вложенные элементы.
2. Роли: `CmidRole`, `PeerIdRole`, `KindRole` — делегат получает модельные данные, а не обращается в `AppState`.
3. Массовые изменения — только батчами (`beginResetModel` в крайнем случае; сброс модели на longpoll = запрещён).
4. `sizeHint` не должен читать сеть/диск.
5. Все списки >50 элементов обязаны быть модель+view+делегат (проверяется на ревью).

### 3.5 Навигация и компоновка

```
QMainWindow
└── QStackedWidget  (Auth | Messenger)        ← заменитель vue-router
    ├── AuthView (QStackedWidget: main | confirmation | multiaccount | qr)
    └── MessengerView
        └── QSplitter(Horizontal)
            ├── ConvoListPane (QLineEdit поиск + QTabBar + QListView + SyncStatus)
            └── ConvoPane (QStackedWidget: NoConvo | ConvoView)
                          ConvoView = QVBoxLayout(PinnedBar, HistoryView, Composer)
```

- Условие показа `AuthView` ⇔ `viewer.id == 0` (как гварды в `router.ts`); смена аккаунта → пересборка
  `MessengerView` вместо `location.reload()`.
- Поиск — не отдельный экран, а состояние `ConvoListPane` (замена `SearchView` как «маршрута»).
- Горячие клавиши → `QAction` с контекстами + `QShortcut`; вместо `useKeyboardZones` — стандартная
  Qt-иерархия фокуса (`setFocusPolicy`, `QKeySequence`), при необходимости `eventFilter` на pane.
- Мультиоконность (просмотр фото, пересланное сообщение) — `QDialog`, а не новая вкладка.

### 3.6 Оформление без переноса стилей

- `QApplication.setStyle("Fusion")` — детерминированный вид на всех ОС (нативный `windowsvista` ломает
  тёмную тему).
- Две палитры (`light`/`dark`) ~15 цветов, назначаемых через `QPalette`: `Window`, `Base`, `Text`,
  `WindowText`, `Highlight`, `HighlightedText`, `ToolTipBase/Text`, `Button`, `ButtonText`, `PlaceholderText`.
- `QStyleHints.colorScheme()` (Qt 6.5+) + флаг `system|light|dark` в настройках → выбор палитры на лету.
- Один файл `resources/qss/base.qss` (цель ≤ 120 строк): скругления пузырей, отступы панелей,
  hover/pressed для кнопок, стиль `QScrollBar`. Обращение — по `objectName` или через
  `QWidget.setProperty("kind", "bubble-in")` + селектор `QListView[kind="bubble-in"]`.
- Шрифт: системный (`QFont().family()`), размеры 13/12/11. Roboto-VK не переносим (не нужен).
- Никаких «токенов»: константы отступов живут в `ui/metrics.py` (`PAD_H = 8`, `RADIUS = 12`).

### 3.7 Персистентность

- Настройки приложения/окна: **`QSettings`** (INI/reestry/defaults) — заменяет `mainSettings` +
  `JsonStorage(FileSystemStorageBackend)`, геометрия окна — `saveGeometry()/restoreGeometry()`.
- Данные-состояние (черновики, скрытые закреплённые, недавние поиски, аккаунты/токены, per-account
  ключ `convos-<id>`): остаётся **JSON-файл** в `QStandardPaths.writableLocation(AppDataLocation)`.
  Причина: в оригинале там `Map`/`Set`/`undefined` и аддитивная миграция через слияние с дефолтами;
  `QSettings` это не выражает. Пишем свой `encode/decode` с обёртками `{"_type": "map"|"set"|"undefined"}`
  — порт `misc/jsonSerializer.ts` один-в-один (и его тест).
- Секреты (токены): см. §3.7.1 — там инвентарь того, что реально хранится, и разбор вариантов
  (файл 0600 vs OS-хранилище). Рекомендация — OS-хранилище + мастер-ключ, решение принимает человек.

#### 3.7.1 Секреты: что храним и где

Инвентарь из оригинала (`src/store/viewer.ts`, ключ `localStorage['viewer']`), целиком:

```ts
type Viewer = {
  id: Peer.UserId
  accounts: Map<UserId, Peer.User & {          // имя, фото-URL — не секрет
    accessToken: string            // VK access_token: полный доступ к API от имени юзера
    messengerToken: string
    messengerExchangeToken: string // refresh для messengerToken
  }>
  trustedHashes: Record<login, hash>           // 2fa «запомнить это устройство»
}
```

Три пожизненных токена на аккаунт + device-хеш. Это единственная секретная поверхность порта:
остальное (`settings`, `convos-<id>` с черновиками, `storage-v1.json` с настройками окна) — не секреты,
хотя черновики и содержат приватный текст.

Как сейчас в оригинале: `localStorage` Electron → leveldb в `%APPDATA%/vk-desktop/Local Storage/`,
**plaintext на диске**, читается любым процессом от имени юзера и попадает в бэкапы профиля. Порт не
обязан это повторять, но и не обязан улучшать — отсюда два реальных варианта:

| Вариант | Что делать | Цена | Плюсы | Минусы |
|---|---|---:|---|---|
| **A. Паритет с оригиналом** | `accounts.json` с правами 0600 (Win — ACL на `%LOCALAPPDATA%\vk-desktop`, best-effort `icacls`) | 0.5–1 чд | Ноль зависимостей, профиль копируется между машинами, поведение привычное | Уровень защиты ровно как у Electron-версии: plaintext для любого процесса того же юзера |
| **B. OS-хранилище + мастер-ключ (рекомендую)** | В OS-хранилище лежит один случайный 32-байтный мастер-ключ (не токены!), им AES-GCM/Fernet закрыт `accounts.json`. Бэкенды: Win — `CryptProtectData` (ctypes, без зависимостей), macOS — Keychain (`SecItemAdd`, PyObjC или `security` CLI), Linux — Secret Service (`org.freedesktop.secrets`) c явным фолбэком на A + предупреждение в UI | 3–4 чд | Токены не лежат открытым текстом; один элемент хранилища вместо 3·N; атомарная запись; миграция plaintext → шифрование при первом запуске | Профиль перестаёт быть переносимым между машинами (DPAPI привязан к юзеру+машине, Keychain — к связке); на Linux без Secret Service — тихий деградационный путь; на неподписанной macOS-сборке Keychain спрашивает разрешение |
| **C. Библиотека `keyring`** | Готовые бэкенды Win/macOS/Linux | 1.5–2 чд | Быстро | Лишняя зависимость; на Linux тянет `SecretStorage` и падает без демона (нужен всё равно фолбэк); бэкенды через entry points ломаются в PyInstaller (`hiddenimports`); нет контроля надо «чем именно закрыт файл» |

Мелочи, которые решаются вместе с выбором: секреты пишем в `AppDataLocation`/`AppDataLocal`
(**не** Roaming — токены не должны кочевать за доменным профилем, как это делает `%APPDATA%` у оригинала);
`trustedHash` можно оставить открытым (его утечка даёт только пропуск 2FA на этом аккаунте, а не токен);
при варианте B добавить явную обработку «мастер-ключ не читается» → не удалять файл, а просить логин заново;
экспорт аккаунта (зашированный blob + passphrase) — отложить, но не делать профиль единственным
копией состояния без пути восстановления.

**Что выбрать:** если порт задуман как «тот же клиент, только Qt» — A, и честно записать в README,
что защита токенов равна Electron-версии. Если порт хоть когда-то планируется как основной канал
релизов — **B принято (§14.1)**, 3–4 чд против доступа к полному VK-токену. B реализается целиком внутри `core/secrets.py`
(интерфейс `get_bytes(key) / set_bytes(key, value) -> None`), так что отложить его нельзя только в одном:
формат `accounts.json` надо сразу делать через этот интерфейс, иначе потом переписывать M3.


### 3.8 i18n

Один словарь `ru.py` (241 ключ) переносится как есть; типобезопасность Vue-версии не воспроизводится,
вместо неё — runtime-проверка в тесте (все `{var}` словари против ключей вызовов). Плюралы и роды
(`one/few/many/other` + `single`, `male/female/you`) переписываются вручную — правила `Intl.PluralRules`
для `ru` известны и занимают ~15 строк. Интерфейсные строки — только через `L.get(key, **vars)`
(обёртка над `QCoreApplication.translate`, чтобы в будущем можно было включить `lupdate`/`.ts`).
`lang/dictionaries.ts` → `resources/i18n/ru.py`; генерация из TS — скриптом (`tools/gen_i18n.py`),
не руками.

### 3.9 Мультимедиа и вложения

- Голосовые: `QMediaPlayer` + `QAudioOutput` (один экземпляр-синглтон на приложение: воспроизведение
  нового выключает предыдущее), перемотка `setPosition`, длительность из метаданных, проигрывание
  «прослушано» → `messages.markAsPlayed`. Риск: MP3-кодек на Linux — проверять ffmpeg-backend Qt 6.5+
  в smoke-тесте CI; фолбэк — `messages.recogniseAudioMessage` (текст) как есть.
- Фото: `PhotoViewer` — свой виджет (Zoom + pan + стрелки по массиву фото), **не** QML и не WebView.
  Превью: `ImageLoader` с `QNetworkDiskCache` (200 МБ) + LRU `QPixmap`-кэш + отмена по уходу из viewport.
- Отправка файлов: `QFileDialog` + `drag&drop` (`setAcceptDrops(True)`, `QDropEvent.mimeData().urls()`),
  вставка из буфера — `QClipboard.mimeData()` (в оригинале — `clipboardData.files`).
  Прогресс загрузки — signals от `QNetworkReply.uploadProgress`. Лимит 10 вложений (`MAX_MESSAGE_ATTACHES`).

### 3.10 Иконки

Из 89 SVG оригинала выбирается ~30 реально используемых (отправка, скрепка, микрофон, поиск, галки,
закрепление, mute, шестерёнка, закрыть, скачать, репост, стрелки). Монохромные SVG перекрашиваются
под палитру (`QSvgRenderer` → `QPixmap` → перекрас по `alpha`, либо `QIcon` + `QPalette.Disabled`).
Каталог: `resources/icons/` + `resources/icons.qrc`. Имена сохраняем (`send`, `attach`, `voice`, `pin`),
префикс `Icon{размер}` — выбрасываем.

### 3.11 Платформы, упаковка, что теряется

| Платформа | Оригинал | Порт | Комментарий |
|---|---|---|---|
| Windows 7+ (x64 **и ia32**) | есть | **Win10+ x64** | Qt 6 не поддерживает Win7; PySide6 не даёт win32-wheels. Отказ фиксируется в README |
| macOS 10.13+ x64/arm64 | есть | macOS 12+ universal2 | Qt 6 требует новые версии; подпись/notarization обязательны |
| Linux x64/arm64 | zip | AppImage + tar.gz (x86_64, arm64) | AppImage практичнее «зипа» с Qt-плагинами |

Отказ от старых платформ **подтверждён** (§14.1): CI не собирает win32, не запускает тесты на Win7 и
macOS 10.x, в README — явный список поддерживаемых версий.

Инструменты: `PyInstaller` (spec с явными `hooks` на `PySide6.plugins`: `platforms`, `styles`,
`imageformats`, `multimedia`) → `Inno Setup` (конфиги можно взять за основу из `../vk-desktop/build/*.iss`),
`create-dmg`, `linuxdeploy`. CI: сборка в GitHub Actions matrix (windows-2022 / macos-14 / ubuntu-22.04).

Платформенные фичи оригинала и их судьба: `alwaysOnTop` → `setWindowFlag(WindowStaysOnTopHint)` +
`show()` (пересоздание окна); кастомный титлбар — нет; проверка орфографии Chromium — разбор в §3.12;
`shell.openExternal` → `QDesktopServices.openUrl`. Уведомлений в оригинале нет — не добавляем;
tray — отложённая фича.

### 3.12 Проверка орфографии: что именно теряется и чем закрывается

Оригинал подключает её одной строкой (`main-process/index.ts:79` —
`session.setSpellCheckerLanguages(['ru', 'en-US'])`), и вместе с ней бесплатно получает четыре вещи:
волнистое подчёркивание неизвестных слов в поле ввода, контекстное меню «предложить замену /
заменить все / добавить в словарь», загрузку словарей самим Chromium по запросу и определение языка
в тексте. Всё это — сервисы Blink, а не фичи приложения: **Qt Widgets не даёт ничего из четырёх**.
Проверено по исходникам Qt 6.12: `QTextCharFormat::UnderlineStyle` =
`{NoUnderline, SingleUnderline, DashUnderline, DotLine, DashDotLine, DashDotDotLine, WaveUnderline,
SpellCheckUnderline}` (старые `SpellErrorBorder`/`SpellCorrectBorder` из Qt 5 удалены), готового
spell-сервиса нет, `QPlainTextEdit::setExtraSelections(QList<QTextEdit::ExtraSelection>)` — есть.

Важная рамка для решения: в оригинале это **не UX-решение**, а побочный продукт Chromium.
Telegram Desktop и WhatsApp Desktop орфографию в поле ввода не проверяют вовсе, поэтому отказ —
легитимный исход, а не обязательная работа.

| Вариант | Содержание | Цена |
|---|---|---:|
| **A. Отказ** | Ничего не делаем, в README — пункт «проверка орфографии не поддерживается» | 0 |
| **B. Только подчёркивание** | Проверка по двум словарям + волна под словом, без предложений | 2–3 чд + 1–2 чд на укладку словарей в сборки |
| **C. B + контекстное меню** | Предложения замен, «игнорировать», «добавить в пользовательский словарь» (`suggest()`, свой persist-слой) | 4–6 чд |
| **D. Нативный macOS-путь** | `NSSpellChecker` через PyObjC: подчёркивание + предложения + автообучение системы | +1–2 чд, **но** поведение расходится по ОС |

Из чего собирается B/C:

- **Бэкенд — `pyenchant` (Enchant 2).** Windows-wheels `pyenchant` начиная с 3.3.0 включают сам
  `libenchant` 3.4.4; **macOS-wheels с 3.0.0 библиотеку не включают** (нужен Homebrew на дев-машине и
  ручная укладка в `.app`), на Linux — системный `libenchant-2`. То есть сборка AppImage/dmg обязана
  везти и библиотеку, и словари сама: `hooks`-правки PyInstaller обязательны.
- **Словари тащим свои**: `ru_RU.dic/.aff` (AOT, LGPL-2.1) + `en_US.dic/.aff` (SCOWL/Moby,
  разрешительная лицензия), ~1.5–3 МБ, отдельными файлами + запись в `NOTICE`. Ни на одной платформе
  наличие нужных словарей не гарантировано, поэтому поведение «словарь не найден → функция выключена,
  не падаем» обязательно.
- Чистые Python-подходы (`pyspellchecker` и прочие «список слов + расстояние Левенштейна») для русской
  морфологии не годятся: число форм огромное, качество низкое. Прямые hunspell-биндинги требуют сборки
  C-библиотеки в CI — берём только если `pyenchant` упрётся в ограничения.
- **Рендер**: `setExtraSelections` + `QTextCharFormat.WaveUnderline` + `setUnderlineColor(красный из
  палитры)`, либо `QSyntaxHighlighter` по видимому блоку. `QTextEngine` читает
  `charFormat.underlineStyle()` (`qtextengine.cpp`, ветка `TextUnderlineStyle`), то есть стиль подчёркивания
  из формата доходит до отрисовки — ожидание благоприятное. **Но** траекторию именно `WaveUnderline` в
  пути `QPlainTextEdit` надо подтвердить спайком на 0.5 чд: если волна не рисуется, подложку рисуем сами
  в overlay-виджете над viewport (паттерн `QPlainTextEditOverlay`, поиск слов через `document().find()`),
  это +1–2 чд.
- **Токенизация и шум**: `\p{L}+(?:['’-]\p{L}+)*`, пропускать URL, `@mentions`, VK-конструкции вида
  `id123456` / `club123` / `doc-12345`, числа, слова из капса, emoji-коды. Иначе поле будет красным.
- **Производительность**: debounce 250 мс, проверка только видимого блока (или первых N слов, как
  в Chromium), словарь прогревать в `QThreadPool` при старте (первый запрос грузит его на 50–200 мс и
  десятки МБ), отмена проверки при правке. Синхронная проверка всего текста в обработчике — запрещена.
- Настройка в `settings`: `spellcheck: off | ru | ru+en` (в оригинале включены оба языка всегда).

**Рекомендация:** не решать сейчас и не делать частью MVP. Взять **B** целью на M8+ (после того как
срез «читаю/пишу» работает), перед оценкой — спайк отрисовки; **C** только по явному запросу
пользователей; **D** не делать — расхождение поведения по ОС дороже выгоды.


---

## 4. Сопоставление Vue/Electron → Qt (справочная таблица)

| Оригинал | Порт | Примечание |
|---|---|---|
| `defineComponent` + TSX-рендер | `QWidget`/`QFrame`-потомок, конструктор собирает layout | Свойств-пропсов нет; данные — в модель/сеттеры |
| `props` + `slots` | Аргументы конструктора, композиция layout-ов | |
| Pinia store (`Map`/`Set`) | `AppState(QObject)` + `dict` + `Signal` | §3.3 |
| `$subscribe` → persist | Явный `storage.save()` в мутаторе или `QSettings` sync | |
| `shallowRef`/`shallowReactive` | Не нужно (явные сигналы) | |
| `computed` | Метод + кэш с инвалидацией по сигналу | |
| `watch` / `watchEffect` | `Signal.connect` | |
| `provide`/`inject` (`ConvoSession`) | DI: `session` передаётся в конструктор `ConvoView` | |
| vue-router (2 маршрута, `useRoute('Convo')`) | `QStackedWidget` + `set_current_peer(peer_id)` | |
| `v-for`, ручная виртуализация истории | `QAbstractListModel` + `QListView` | §3.4 |
| CSS (БЕМ, 6 382 строки) | QPalette + `base.qss` + `metrics.py` | §3.6 |
| `@vkontakte/vkui-tokens`, `schemes/*.css` | Не переносятся | |
| `<Transition>`, анимации | `QPropertyAnimation` только где нужно | |
| `@floating-ui/dom` (`Popper`) | `QMenu` / popup-виджет | |
| `navigator.clipboard` | `QApplication.clipboard()` | |
| `new Audio(...)` | `QMediaPlayer` + `QAudioOutput` | §3.9 |
| `window` (event listeners, resize) | `resizeEvent`, `showEvent`, `changeEvent` | |
| `useNow()` (тикающие часы) | `QTimer(1000)` в одном месте | |
| `debounce`/`throttle` (`misc/utils`) | `Debounce`-обёртка над `QTimer` | |
| `Semaphore(capacity, window)` | `AsyncRateLimiter(QObject)` | §3.2 |
| `jsonSerializer` (Map/Set/undefined) | Порт 1:1 + его pytest | §3.7 |
| BrowserWindow + `@electron/remote` + IPC | Не нужны: единый процесс | |
| `main-process/index.ts` (окно, хедеры, macOS-меню) | `main.py` + `QMenuBar` (нативное, без IPC-пересборки) | |
| `shouldUseCustomTitlebar`, `bounds` IPC | `QSettings` + `saveGeometry` | |
| `exposeFeatures()` (devtools) | Не нужно; `debugpy` | |
| Vitest + `__tests__` | pytest + pytest-qt, `QT_QPA_PLATFORM=offscreen` | §11 |
| husky + lint-staged (eslint full + `vitest related`) | pre-commit: `ruff check` + `ruff format --check` + `mypy` + `pytest --related` (см. §11) | |
| electron-builder + Inno | PyInstaller + Inno/dmg/AppImage | §3.11 |

---

## 5. Целевая структура

```
vk-desktop-qt/
├── pyproject.toml            # ruff, mypy(strict для core/domain), pytest, coverage
├── PLAN.md                   # этот файл
├── README.md
├── src/vk_desktop/
│   ├── main.py               # QApplication, палитра, AppState wiring, MainWindow
│   ├── core/
│   │   ├── constants.py      # ✅ версии, таймауты, backoff, app_id/secret/scope, списки методов, коды ошибок
│   │   ├── errors.py         # ✅ ApiError / FetchError / AbortError / MethodError / ExecuteError
│   │   ├── utils.py          # ✅ scalarToStr, toUrlParams, equalJitterBackoff, randomInt (+ debounce, translit)
│   │   ├── ratelimit.py      # ✅ RateLimiter (семафор 3/1000 мс) + `Scheduler`: QTimer или блокирующий
│   │   ├── transport.py      # ✅ Transport-протокол: QNAM (GUI) и urllib (CLI-снапшоттер)
│   │   ├── api.py            # ✅ ApiClient: retry+backoff+jitter, captcha/refresh hooks, execute
│   │   ├── json_serializer.py# ✅ порт misc/jsonSerializer.ts (Map/Set/undefined в JSON)
│   │   ├── storage.py        # ✅ JsonStorage + backend (fsync + chmod) + encode/decode
│   │   ├── auth.py           # OAuth password/2FA/trusted_hash, messenger token (M3)
│   │   ├── qr_auth.py        # QR-вход (M3)
│   │   ├── engine.py         # longpoll: a_check, failed 1/2/4 (M5)
│   │   ├── uploader.py       # photos.getMessagesUploadServer / saveMessagesPhoto / docs (M9)
│   │   ├── image_cache.py    # QNetworkDiskCache + LRU QPixmap + отмена (M9)
│   │   ├── secrets.py        # мастер-ключ в OS-хранилище + обёртка над accounts.json (M3, §14.2-B)
│   │   └── i18n.py           # L.get, плюралы/роды, генератор из ru.py (M6)
│   ├── dto/                  # ответы VK API (TypedDict/dataclass), генерируется из TS
│   │   ├── methods.py        # параметры/ответы 48 методов
│   │   └── objects.py        # 20 объектов
│   ├── domain/               # чистые типы + функции, БЕЗ импорта Qt
│   │   ├── peer.py  message.py  convo.py  history.py  lists.py  attach.py  draft.py
│   ├── converters/           # dto → domain (from_api_*, from_engine_*)
│   ├── state/                # AppState, Viewers, Settings, ConvoSession
│   ├── actions/              # engine_updates, engine_resync, load_initial_data, send_message, ...
│   ├── ui/
│   │   ├── main_window.py  metrics.py  theme.py
│   │   ├── auth/             # AuthView, PasswordForm, ConfirmationForm, QrForm, MultiaccountForm
│   │   ├── convo_list/       # pane, model, delegate, search_field, sync_status
│   │   ├── convo_view/       # pane, history_view, history_model, message_delegate,
│   │   │                     #   pinned_bar, composer, typing_label, scroll_controls
│   │   ├── attaches/         # photos_grid_delegate, voice_widget, link_widget, wall_widget, sticker
│   │   ├── modals/           # settings, peer_info, photo_viewer, message_viewer,
│   │   │                     #   forward, delete_message, captcha, convo_select
│   │   └── widgets/          # avatar, icon_button, load_error, counter, tabs, spinner
│   └── resources/            # icons/, i18n/ru.py, qss/base.qss, icons.qrc
├── tools/
│   ├── gen_dto.py            # TS-контракты → dto/*.py   (§7, M2)
│   ├── gen_i18n.py           # ru.ts → ru.py (M6)
│   ├── redact.py             # ✅ детерминированное обезличивание ответов перед коммитом фикстур
│   └── snap_fixtures.py      # ✅ разовый снимок ответов API (токен из аргумента, запись только redacted)
├── tests/                    # pytest; fixtures/vk/*.json + manifest.json (обезличено)
└── packaging/                # vk.spec, *.iss, Info.plist, linuxdeploy
```

Границы слоёв — те же, что в оригинале (`eslint.config.mjs` → импорт-тест):

- `domain`, `dto`, `converters` **не импортируют** `PySide6` вообще (это и есть переносимое ядро:
  домен + DTO + конвертеры тестируются без GUI, §10.6). `core` и `resources` Qt используют легально
  (`core/api.py` на QNAM, `core/i18n.py` на `QCoreApplication.translate`).
- `domain`, `dto`, `converters`, `core`, `resources` не импортируют `ui`, `state`, `actions`.
- `state` не импортирует `ui`, `actions`.
- `actions` не импортирует `ui`.
- ничто в `src/vk_desktop` не импортирует `tools/`: скрипты разработки (съёмка фикстур,
  генераторы) живут вне приложения и не должны становиться его зависимостью.
- `ui` не импортирует `core.api` напрямую — только через `actions/` (единственное исключение —
  `image_cache` из делегатов/моделей по явной лицензии).
- Проверка — `tests/test_architecture.py` на `ast`: парсер импортов, запрет по префиксу модуля.

---

## 6. Доменная модель

Типы оригинала переносятся как `@dataclass(frozen=True)` (для неизменяемой части) или обычный
`@dataclass` (для мутабельного состояния стора); discriminated unions — `match` + `kind`.

```python
# domain/peer.py
PeerId = NewType('PeerId', int)          # единая числовая прямая, как в Peer.ts
UserId, GroupId, ChatId = ..., ..., ...  # NewType поверх PeerId; чаты = 2_000_000_000 + chat_id

@dataclass
class User:
    kind: ClassVar[Literal['user']] = 'user'
    id: UserId
    first_name: str
    last_name: str
    ...
    photo_200: str | None = None

Peer = User | Group | Chat               # PEP 604 union вместо union-by-kind интерфейса

def to_real_id(peer_id: PeerId) -> int: ...       # порт Peer.ts
def resolve_peer_id(raw: int) -> PeerId: ...      # валидирует диапазоны
def is_chat(peer_id: PeerId) -> bool: ...
```

```python
# domain/history.py — порт 1:1, включая тесты
@dataclass
class Gap:
    kind: ClassVar[Literal['gap']] = 'gap'
    from_id: int
    to_id: int

@dataclass
class Item(Generic[T]):
    kind: ClassVar[Literal['item']] = 'item'
    id: int
    item: T

History = list[Item[T] | Gap]

def around(history, around_id, prefer_neighbor_slice_at_gap_boundary=True) -> AroundResult: ...
def last_item(history): ...
def find_node(history, node_id, exact: bool) -> int | None: ...
```

`match` вместо `switch` + `exhaustivenessCheck`: `case _: raise AssertionError(value)`.
`mypy --strict` на `domain/` и `core/` обязателен; на `ui/` — `mypy` без strict (Qt-делегаты шумят).

---

## 7. DTO из TypeScript: полуавтоматическая генерация

`services/contracts/api/**` — это 48 методов и 20 объектов, т.е. ~3.5 тыс. строк механической работы.
Пишем `tools/gen_dto.py`:

1. Разбор `src/services/contracts/api/methods/*.ts` + `objects/*.ts` (через `ts-morph` в docker-образе с
   Node, либо через `tree-sitter-typescript`, если не хотим зависеть от Node).
2. Эмит `dto/objects.py` (`@dataclass(kw_only=True, slots=True)` с `from_json()`; опциональность через
   `| None`; неизвестные поля игнорируются — в VK приходит больше, чем описано) и `dto/methods.py`
   (`MethodParams`/`MethodResponse` на метод + `Method`-Literal).
3. Ручные правки — только в `dto/_overrides.py`, генератор их не трогает.
4. Проверка: сгенерированные модели прогоняются по 100% зафиксированных JSON-фикстур (§11).

Экономия: 5–8 чд и, главное, отсутствие расхождений «забыли поле».

---

## 8. Протокольный слой — чек-лист переносимого

Обязательно воспроизводится **точь-в-точь** (иначе аккаунт банят/ломается логика):

- `User-Agent: VKDesktop/<version>` (`misc/constants.appUserAgent`), `Origin`, `Referer` на запросах к VK.
- Rate limit: 3 запроса / 1000 мс; таймаут fetch 20 с; `API_MIN_RETRY_DELAY=500`,
  `delay = 500 * 2**min(attempts-1, 5)` + equal jitter; обработка кодов **5** (refresh messenger token /
  logout), **6** (sleep 1000 мс + ретрай без backoff), **14** (captcha-модалка, повтор с
  `captcha_sid`/`captcha_key`), `needSkipBackoff`/`resetAttempts`.
- Официальный messenger-токен (`messengerToken`) только для белого списка методов из `Api.ts`
  (`messages.getConversations`, `getDiff*`, `account.setSilenceMode`, ban/unban, archive/unarchive,
  `markAsUnreadConversation`, pin/unpinConversation, `getMessageReadPeers`, `markAsPlayed`,
  `recogniseAudioMessage`); refresh через `auth.getExchangeToken`.
- `fetchMany`/`fetchParallel`: генерация кода `return [API.x({...}), ...]` и `fork()/wait()` — порт 1:1
  (формат JSON-сериализации параметров важен).
- `Auth.MESSENGER_APP_ID=51453752`, `SECRET`, `SCOPE=1454174`, `grant_type=password`,
  `2fa_supported=1`, `trusted_hash`, `v='5.238'`.
- Longpoll: `act=a_check`, `mode = (1<<1)|(1<<3)|(1<<5)|(1<<7)|(1<<9)|(1<<10)`, `VERSION = 21`,
  `ts`/`pts`, `failed:1` → resync (`getDiff`+`getDiffContent`), `failed:2` →
  `getLongPollServer({retries: Infinity})`, `failed:4` → перегрузка версии; соединение 10 с,
  таймаут 15 с; **21** тип апдейта (`IEngine.ts`) + `IncompleteUpdate`-варианты.
- `PEER_FIELDS` / `PEER_USER_EXTRA_FIELDS` / `PEER_GROUP_EXTRA_FIELDS`, `CONVOS_PER_PAGE=20`,
  `MAX_PINNED_CONVOS=5`, `MAX_MESSAGE_ATTACHES=10`, typing `TYPING_DURATION=5000`.

Фикстуры: `tools/snap_fixtures.py` — чистый Python, тот же `core/api.py`, что и у приложения;
разово снимает ответы реального аккаунта в `tests/fixtures/vk/` через `tools/redact.py`
(детерминированное обезличивание, §15.2). Это дешевле ручных моков и одновременно служит
проверкой эквивалентности порта: фикстуры описаны ответами оригинала, а не нашим воображением.

---

## 9. Вехи

Объём — чистые человеко-дни на одного разработчика, знакомым с Qt (AI-ассистент учитан как ускоритель
написания boilerplate, но не как устранение отладки). DoD = критерий приёмки.

| # | Веха | Содержимое | Объём | Зависит | DoD |
|---|---|---|---:|---|---|
| M0 | Скелет | `pyproject` (ruff/mypy/pytest), `main.py`, `MainWindow`, `theme.py`, QSS-заготовка, CI (lint+test offscreen), `packaging/vk.spec` + release-workflow (матричная сборка на 3 ОС перенесена в M12) | 4–6 | — | `pip install -e . && python -m vk_desktop` открывает пустое окно; `ruff`+`mypy --strict`+`pytest` зелёные; CI-джоба дополнительно гоняет запуск приложения headless на win/mac/linux |
| M1 | Core-сеть | `api.py` (QNAM, retry/jitter, captcha-hook, refresh-hook, `fetchMany/Parallel`), `ratelimit.py`, `utils.py`, `storage.py` + serializer | 6–8 | M0 | Юнит-тесты: задержки ретраев, jitter в диапазоне, батч-код `execute`, сериализатор (порт `jsonSerializer.test.ts`) |
| M2 | Протокол-типы + домен | `tools/gen_dto.py`, `dto/*`, `domain/*`, `converters/*`, `History` | 8–10 | M1 | Порт `History.test.ts` → pytest зелёный; конвертеры прогоняются на фикстурах |
| M3 | Авторизация | `auth.py`, `qr_auth.py`, `ViewersState`, хранение токенов через `core/secrets.py` (вариант B, §14.1) | 8–11 | M1 | Логин паролем+2FA и по QR в реальном аккаунте; мультиаккаунт-каркас; `cat accounts.json` не даёт валидный токен; при недоступном OS-хранилище — явный предупреждающий диалог и фолбэк A |
| M4 | Долгие данные | `load_initial_data`, `load_more_convos`, `load_convo_history`, списки/папки (`Lists`) | 5–7 | M2 | Список диалогов прогружается пагинацией в debug-CLI/тестовой модели |
| M5 | Longpoll | `engine.py`, `actions/engine_updates.py` (21 апдейт), `engine_resync.py` | 6–8 | M4 | Новый текст в чате появляется в CLI-модели без перезапуска; `failed:2` восстанавливается |
| M6 | Walking skeleton UI | `AuthView`, `MessengerView`, `ConvoListPane` (модель+делегат), `NoConvo` | 6–8 | M3,M5 | **Первый срез**: зашёл по QR → вижу список диалогов → открываю диалог (история хотя бы примитивом) |
| M7 | История сообщений | `HistoryModel`, `MessageDelegate` (текст/аватар/время/галки), `sizeHint`-кэш, gap-строки, lazy-load, `scrollToItem` + навигация к cmid/unread, pinned-бар, кнопка «вниз» | 10–14 | M6 | Прокрутка 5k сообщений без лагов (<16 мс/кадр), корректная высота с переносами, переход к закреплённому/непрочитанному |
| M8 | Отправка | `Composer` (`QPlainTextEdit` + рост), `send_message`/`retry_pending`/`edit`/`delete`, pending-состояния, typing-отправка, `markAsRead`, menu действий | 8–10 | M7 | Отправка/редактирование/удаление (в т.ч. «у всех»), pending→confirmed, статусы прочтения |
| M9 | Вложения | `uploader.py`, превью-отправка файлов, drag&drop, буфер обмена, `ImageLoader`, `AttachPhotos`, `AttachVoice` (QMediaPlayer + `markAsPlayed`), `AttachLink`, `AttachSticker`, `AttachWall`, `PhotoViewer` | 8–12 | M8 | Отправка фото/файла/голосового; приём всех 6 kinds из `Attach.Attaches`; воспроизведение голоса |
| M10 | Модалки и меню | `Settings`, `PeerInfo`, `ForwardMessage`, `DeleteMessage`, `Captcha`, `ConvoSelect`, `MessageViewer`; действия с диалогом (pin/archive/unread/mute/ban) | 6–8 | M8 | Капча решается и запрос повторяется; пересылка работает |
| M11 | Поиск | `searchConversations`/`messages.search`, recent searches, подсветка совпадений | 3–5 | M6 | Поиск по диалогам и по тексту сообщений |
| M12 | Полировка + релиз | light/dark/system, горячие клавиши, `alwaysOnTop`, геометрия, логи (`QLoggingCategory` → файл), README, артефакты, i18n-тест ключей | 6–8 | все | Три установщика из CI; журнал ошибок пишется; ручной смоук-прогон не падает |
| — | **MVP (M0–M8 + Captcha из M10)** | сумма строк M0…M8 + капча | **62–83** | | |
| — | **Полный паритет (M0–M12)** | | **84–115** | | |

Порядок жёсткий: M2 до M6 (иначе UI начнёт изобретать свои типы), M5 до M6 (иначе UI пишется под
запросы вместо потоков обновлений), M7 до M8 (свойства делегата нужны для pending-сообщений).

Все цифры уже включают хранение токенов по **варианту B** (§14.1): +3–4 чд сидят в M3 (8–11 чд),
остальные вехи — как в §3.7.1 при варианте A.

---

## 10. Правила кода (для будущих правок)

1. Только один GUI-поток. Никаких обращений к виджетам вне него; `QRunnable`/`QThreadPool` — чистые
   вычисления + сигнал.
2. Никаких `time.sleep`, `QThread.msleep`, `exec()` в обработчиках событий.
3. Вся сеть — через `ApiClient`; виджетам и моделям доступ к `QNetworkAccessManager` запрещён, кроме
   `image_cache` и `uploader`.
4. Виджеты не мутируют `AppState`: только вызовы функций из `actions/`.
5. Любые списки — модель+view+делегат. `setItemWidget` и виджет-на-строку запрещены (исключение —
   `Composer`, `PinnedBar`).
6. Никакого Qt-импорта в `domain/`, `converters/`, `dto/` — архитектуру сторожит
   `tests/test_architecture.py`.
7. Строки пользователя — только через `L.get()`/`tr()`, без f-строк с текстом.
8. Константы протокола живут в `core/constants.py` (единственный источник, сверяется с
   `../vk-desktop/src/misc/constants.ts`).
9. Никакого QSS-«каскада» ради цвета: цвета — из `QPalette`; QSS только для форм-фактора.
10. Каждая веха обязана оставить приложение запускаемым (no long-lived broken main).
11. Именование: модули/функции `snake_case`, классы `PascalCase`, сигналы `*_changed` в
    `snake_case`, константы `UPPER_SNAKE`. Типы домена — порт имён оригинала (`peer_id`, `cmid`),
    чтобы читалось бок-о-бок с TS.
12. Свойства виджетов задавать сеттерами (`w.setObjectName(...)`), а не kwargs конструктора
    (`QWidget(objectName=...)`): именованные аргументы свойств работают в рантайме, но отсутствуют
    в stable stubs → `mypy --strict` их не принимает. Проверено на PySide6 6.12 (M0).
13. Доступ к ресурсам (QSS, иконки, i18n) — только через `importlib.resources`
    (`vk_desktop/resources/__init__.py`), иначе PyInstaller-сборка (M12) не найдёт файлы. Пакет
    содержит `py.typed`.
14. Смоук-контракт для CI: `VK_DESKTOP_SMOKE=1` закрывает окно сразу после показа, поэтому
    «приложение запускается» проверяется в offscreen-режиме на трёх ОС без дисплея.



16. Происхождение коммита не скрывается: каждый коммит содержит трейлер
    `Generated-by: DeepSeek Harness + qwen3.8-flash-next (strata)`. Правки человека допускаются без
    трейлера; если коммит смешанный — оба факта указываются в теле сообщения.

---

## 11. Тесты и CI

- `pytest` + `pytest-qt` (`qtbot`), `QT_QPA_PLATFORM=offscreen`.
- Слои: `domain/History` + `core/jsonSerializer` + `converters/*` (фикстуры реальных ответов) —
  100% покрытие ядра; `actions/engine_updates` — табличные тесты на всех 21 типах апдейта;
  `ui` — смоук: модель диалогов/истории (rows, dataChanged, sizeHint) + `qtbot.waitSignal`.
- Фикстуры — снимок `tools/snap_fixtures.py` (обезличенные ответы в `tests/fixtures/vk/`) и
  вручную записанные кортежи longpoll-событий всех 21 типа (M5): сырые `updates` снимаются
  коротким `--longpoll-wait`, но позиционные кортежи в таком виде непригодны для тестов.
- `mypy --strict`: весь пакет `vk_desktop` (не только `core/domain/converters/actions` — дешевле
  держать один режим, чем два; `tests.*` ослаблены). `ruff` (lint+format, `line-length=100`,
  `isort`, `T20` на `print` вместо `no-console`). Из `RUF` исключены `RUF001..RUF003`
  («похожие на латиницу» символы): код и комментарии по-русские, это ложные срабатывания; Markdown
  исключён из `ruff format` — он правит выравнивание в примерах PLAN.md.
- `pre-commit`: ruff check + ruff format --check + mypy (только изменённые) + pytest-affected.
- `tests/test_architecture.py` — импорт-границы (§5).
- GitHub Actions: `verify.yml` (static: ruff+mypy → test: pytest на 3 ОС + шаг «приложение стартует
  headless» с `VK_DESKTOP_SMOKE=1`), `release.yml` (matrix + PyInstaller + Inno/dmg/AppImage +
  загрузка артефактов; на Linux для offscreen-Qt ставятся `libgl1 libegl1 libxkbcommon0 libdbus-1-3
  libfontconfig1`).

---

## 12. Риски

| Риск | Вероятн. | Ущерб | Митигация |
|---|---|---|---|
| Изменение VK API/longpoll (недокументированный протокол) | высокая | частичная неработоспособность | Протокольный слой держать в `core/` + фикстуры; быстрая сверка с апстримом `../vk-desktop`; логировать все `failed`/`error_code` |
| Бан/антиспам за неофициальный клиент | средняя | потеря аккаунта юзера | Точный порт rate-limit/UA/скоупов; никаких «своих» агрессивных поллингов |
| Производительность истории (тысячи строк, изображения) | средняя | лаги, ОЗУ | Делегаты + `sizeHint`-кэш + `ImageLoader` с отменой; бюджет: <16 мс на кадр при fling-скролле (проверять в M7) |
| Лицензия PyQt6 (GPL) | закрыт | — | Решение принято: PySide6 (LGPL), `compat.py` как единая точка импорта |
| Qt6 не даёт Win7/32-bit | закрыт (подтверждённый dropout, §14.1) | отток пользователей оригинала | Осознанный отказ в README; при требовании Win7 — отдельная ветка на PyQt5 (вне этого порта) |
| MP3/кодеки на Linux (голосовые) | средняя | не играет голос | Смоук-тест `QMediaPlayer` в CI; фолбэк — расшифровка `recogniseAudioMessage` |
| Регрессия: нет проверки орфографии | высокая (факт) | UX-ухудшение | Осознанный отказ в MVP; план B на M8+ и обязательный спайк отрисовки — §3.12 |
| Орфография: `pyenchant` не переживает упаковку (на macOS wheels нет `libenchant`, на Linux нет словарей) | средняя | фича не работает у пользователя | Тащить `libenchant` + `ru_RU`/`en_US` `.dic/.aff` в сборки самому; тест «словарь не найден → функция выключена, не падает» |
| Секреты: профиль с мастер-ключом не переносится между машинами (вариант B, §3.7.1) | средняя | «на новом ПК надо логиниться заново» | Явный текст в UI + миграция при первом запуске; экспорт аккаунта — отложенная фича |
| Подпись/notarization macOS, SmartScreen Windows | средняя | приложение нельзя установить | Заложить в M12 отдельно; на время alpha — инструкция `xattr -r -d com.apple.quarantine`, как в оригинале |
| Расхождение с оригиналом из-за «перевод по памяти» | средняя | тихие баги | Фикстуры вместо моков; домен-тесты портом из `__tests__`; сверяться с TS-эталонами |
| QSS/палитра «на глаз» (нет дизайн-референса) | низкая | некрасиво | Это **не-цель**: принимаем Fusion-вид, спорные места решаем в `metrics.py` |
| Размер сборки: PySide6 onedir = 202 МБ на Linux (замерено в M0, `pyinstaller packaging/vk.spec`) | высокая | большой установщик, медленная загрузка | В M12: вырезать незадействованные Qt-модули (QML/Quick/WebEngine/3D/Charts…), оставить QtCore/QtGui/QtWidgets/QtNetwork/QtMultimedia; проверять размер в релизном workflow как регрессию |

---

## 13. Если нужен срез дешевле (что выкидывается из полного паритета)

Все цифры — вычет из диапазона «полный паритет» (84–115 чд):

| Убираем | −чд | Что теряем |
|---|---:|---|
| QR-вход (`qr_auth.py`, `QrForm`) | −3 | остаётся пароль + 2FA |
| Мультиаккаунт (`ViewersState` на несколько аккаунтов, переключение) | −3 | один аккаунт |
| `AttachWall`, репосты, стикеры | −3 | чужие записи и стикеры не рендерятся (`unknown`) |
| `MessageViewerModal` (просмотр пересланного) | −2 | пересылка без предпросмотра оригинала |
| Поиск сообщений (`messages.search`, recent searches) | −4 | остаётся поиск по диалогам |
| **M9 вложения целиком** (фото, файлы, голосовые, загрузчик) | **−8…−12** | текстовый мессенджер |
| M12 полировка и релизные артефакты (кроме Captcha) | −6…−8 | запуск только из исходников |
| `tools/gen_dto.py` — написать DTO руками | **+4** | **не делать**: это единственная задача, где генератор экономит и время, и расхождения |

- «Паритет без хвостов» (без QR, мультиаккаунта, wall/стикеров, MessageViewer, поиска сообщений;
  сумма вычетов −15 чд): ≈ **69–100 чд**.
- «Текстовый минимум» — считается не вычетом, а своей суммой вех: M0 4–6, M1 6–8, M2 8–10,
  M3 без QR но с секретами B 5–8, M4 5–7, M5 6–8, M6 без мультиаккаунта 5–7,
  M7 без pinned/навигации к непрочитанному 7–10, M8 8–10, капча 1 → ≈ **55–75 чд**.
  Ниже этой планки порт опускать не стоит: `History` с гэпами, ленивая подгрузка и `sizeHint`-кэш —
  это не полировка, а то, на чём мессенджер либо работает, либо лагает навсегда.

---

## 14. Решения

### 14.1 Принято

| Решение | Итог | Где в плане |
|---|---|---|
| Биндинги | **PySide6** (LGPL) | §3.1 |
| Платформы | **Win10+ x64 / macOS 12+ universal2 / Linux x86_64+arm64**; Win7, ia32, macOS <12 — вне поддержки, отказ в README | §3.11 |
| Секреты (токены) | **B**: мастер-ключ в OS-хранилище (Win `CryptProtectData`, macOS Keychain, Linux Secret Service) + AES-GCM/Fernet для `accounts.json`; если хранилища нет — явный предупреждающий диалог и фолбэк plaintext+0600. Все чтения/записи — только через `core/secrets.py` (`get_bytes`/`set_bytes`), с M3 | §3.7.1 |
| Фикстуры для тестов протокола | **Python-снапшоттер `tools/snap_fixtures.py`** с разовым вводом логина+2FA (или `--token`), без сборки Electron-оригинала. Обязателен режим `--redact`: фикстуры коммитятся в репозиторий | §15.2 |

| Лицензия | **MIT** на собственный код + `NOTICE` и `LICENSE.upstream` (Apache-2.0, © danyadev): производные от vk-desktop части переведены с TypeScript, поэтому уведомление об авторстве и текст Apache сохраняются при распространении. до M12 публикация на PyPI запрещена classifier'ом `Private :: Do Not Upload` | README, NOTICE |

| Происхождение кода | **AI-driven порт**: код пишет агент (DeepSeek Harness + qwen3.8-flash-next в strata), человек ставит задачи, принимает архитектурные решения и ревьюит. В каждом коммите — трейлер `Generated-by: …`; происхождение не скрывается ни в README, ни в NOTICE | README, NOTICE |

Последствие для M0: минимум по CI — `windows-2022`, `macos-14`, `ubuntu-22.04`, только x64+arm64;
никаких win32-артефактов и compat-слоя под старые ОС.

### 14.2 Осталось (привязано к вехам, не блокирует M1–M2)

1. **Проверка орфографии** — A/B/C/D разобраны в §3.12, решение перенесено на M8+ (нужен спайк
   отрисовки `WaveUnderline`). Сейчас достаточно зафиксировать, что **в MVP её нет**.
2. **Формат сборки** — PyInstaller (+hooks на Qt-плагины) vs `pyoxidizer`; обязателен ли AppImage
   на Linux — принять в M12. Заодно решить, чем режем 202 МБ Qt-зависимостей (§12).
3. **Одновременная работа** того же аккаунта из оригинального клиента и Qt-порта (конкуренция
   longpoll-сессий и `pts`) — проверить на M5 и зафиксировать поведение.

---

## 15. Первые три шага (конкретика, чтобы не зависнуть в планировании)

1. ✅ **Выполнено (M0 закрыта).** Созданы `pyproject.toml` (ruff + `mypy --strict` + pytest/pytest-qt),
   `src/vk_desktop/main.py` (`QApplication` + `Fusion` + палитра + `MainWindow` с каркасом
   `QStackedWidget`/`QSplitter`), `tests/test_smoke.py` (24 теста, включая проверку запуска бинаря в
   offscreen), `tests/test_architecture.py` (границы §5), CI `verify.yml` (3 ОС) и `packaging/vk.spec`
   (onedir-сборка собрана и запущена на Linux). Остался §15 шаг 2.
2. ✅ **Выполнено.** `tools/snap_fixtures.py` + `tools/redact.py` — чистый Python, без Electron и без
   Qt в самом обезличивании (Qt в `core.transport` и в `TimerScheduler`; для снапшоттера к ним
   прилагается `UrllibTransport` + `SleepScheduler`). Отклонения от первоначального текста:

   * **вход только по токену** (`--token` / `VK_FIXTURES_TOKEN`): цепочка `auth.login` + 2FA +
     `trusted_hash` — это M3 (`core/auth.py`), не стоит её писать дважды;
   * **список методов взят из исходника, а не из предположения**: приложение не вызывает
     `account.getInfo`, `docs.getUploadServer` и `messages.getById`. Снимаются `users.get` (self и
     по id из ответов), `groups.getById`, `messages.getConversations` (2 страницы по
     `start_from_minor_sort_id`), `getConversationsById`, `getHistory`, `getByConversationMessageId`,
     `getMessageReadPeers`, `getDiff`, `getDiffContent`, `search`, `searchConversations`,
     `getLongPollServer`, `photos.getMessagesUploadServer` — то есть ровно то, что читают
     `loadInitialData`/`loadConvoHistory`/`handleEngineUpdates`;
   * **конверты ошибок** (`--error-samples`) снимаются заведомо неверными читающими аргументами и
     пишутся как `errors/*.json` — формат `error` нигде не документирован;
   * **longpoll**: `messages.getLongPollHistory` приложением не вызывается (longpoll — прямой
     `POST ?act=a_check` из `Engine.ts`), поэтому снимается тот же POST (`--longpoll-wait`), а
     ответы обычно пустые. Заставить VK прислать ≥ 8 из 21 типа событий по требованию нельзя →
     **сырые кортежи событий пишутся руками по `contracts/IEngine.ts` в M5**; снапшоттер даёт
     только реальные «живые» ответы и проверяет на них позиционный разбор;
   * **обезличивание по умолчанию и без RNG**: один `Redactor` на запуск (связи «беседа ↔ сообщение
     ↔ автор» между файлами сохраняются), id → синтетические того же рода (отрицательные остаются
     отрицательными, беседы ≥ 2·10⁹ — в диапазоне бесед), тексты → той же длины с сохранением
     пробелов и пунктуации (иначе тесты вёрстки врут), имена → «User N»/«Group N», ссылки и
     `upload_url` → `https://stub.invalid/…`, токены/телефоны/почты/`hash`/`key` вырезаются.
     Курсоры порядка (`major_id`, `minor_sort_id`, …) и метки времени не меняются намеренно.
     Перед записью каждого файла ответ проверяется на вхождение токена (`ensure_clean`) — при
     попадании снапшоттер падает, а не пишет файл. Сводка подмен + незнакомые ключи longpoll →
     `manifest.json`, затем обязателен ручной `git diff`.

3. ✅ **Выполнено.** `core/api.py` — порт `Api.ts` (тот же порядок параметров `{access_token, v, lang,
   ...params}`, `X-User-Agent`, `Semaphore(3, 1000)` с отложенным релизом, `equalJitterBackoff`,
   `execute`-батчинг со строчным кодом байт-в-байт, обработчики `5`/`6`/`14` и общий gate
   обновления messenger-токена). 30+ тестов на подставном транспорте (`tests/fakes.py`): счёт
   запросов и диапазоны задержек ретраев, jitter, код батча, разделение `fetchMany`/`fetchParallel`,
   шлюз капчи и шлюз refresh, «ошибка refresh → ровно один logout». Три осознанных отличия
   зафиксированы в докстринге модуля (нет переклассификации `ServerError` → `NetworkError`;
   отмена запроса — в M5 вместе с `engine.py`; ожидающий шлюза проваливает собственную ошибку
   метода, а не причину отказа refresh). M2–M5 идут поверх этого ядра.
