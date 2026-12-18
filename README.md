# tg-quality-monitor — сборщик корпоративных переписок в Telegram

Система собирает сообщения из рабочих Telegram-чатов с помощью бота и
анализирует качество коммуникаций через **Yandex GPT**: корректность, стиль
общения, вежливость, токсичность, соответствие корпоративным стандартам и
скорость ответов. Администратор получает историю переписки с фильтрами и
список распознанных проблем качества командами в Telegram.

Проект выполнен в рамках производственной практики (ПМ.02 «Осуществление
интеграции программных модулей»).

## Возможности

- **Сбор сообщений**: бот добавляется в рабочие группы (супергруппы) и
  автоматически сохраняет все входящие текстовые сообщения (и подписи к медиа)
  в PostgreSQL. Боты игнорируются.
- **База данных**: PostgreSQL + SQLAlchemy 2.0. Хранятся пользователи, чаты,
  сообщения, взаимодействия (время ответа), оценки качества и проблемы.
- **Пайплайн анализа качества**: каждое новое сообщение оценивается по шкале
  0–10:
  - `correctness` — корректность;
  - `style` — стиль общения;
  - `politeness` — вежливость;
  - `toxicity` — токсичность (чем выше, тем токсичнее);
  - `compliance` — соответствие корпоративным стандартам;
  - `score` — итоговая оценка;
  - `summary` — краткий вывод модели;
  - `issues` — список распознанных проблем (категория, важность, описание).
  - локально, без LLM, считается `response_time_seconds` — время до ответа
    другого пользователя в чате.
- **Интерфейс администратора** (команды бота): история переписки с фильтрами,
  распознанные проблемы качества, статистика, оценка конкретного сообщения,
  повторный анализ.

## Архитектура

Модульная архитектура (как в плане реализации проекта):

```
tg-quality-monitor/
├── app/
│   ├── config.py            # настройки из .env (load_dotenv)
│   ├── main.py              # точка входа: init_db + запуск polling
│   ├── db/                  # модуль интеграции с БД
│   │   ├── base.py          # engine, SessionLocal, init_db()
│   │   ├── models.py        # User, Chat, Message, Interaction,
│   │   │                    # QualityAssessment, QualityIssue
│   │   └── repository.py    # функции работы с БД для всех модулей
│   ├── telegram/            # модуль интеграции с Telegram
│   │   ├── collector.py     # сбор сообщений -> БД (+ фоновый анализ)
│   │   ├── admin.py         # команды администратора (интерфейс)
│   │   └── bot.py           # сборка Bot/Dispatcher
│   └── analysis/            # модуль анализа качества
│       ├── yandex_gpt.py    # клиент Yandex GPT (OpenAI-совместимый API)
│       ├── metrics.py       # локальные метрики (скорость ответа)
│       └── pipeline.py      # пайплайн: сообщение -> оценка -> БД
├── tests/                   # pytest: метрики, репозиторий, пайплайн
├── .env.example             # пример .env со всеми полями
├── .gitignore               # .env, venv, __pycache__ и т. п.
├── requirements.txt         # все зависимости
└── README.md
```

Общий модуль — `app/telegram/bot.py` (соединяет модули: БД, сбор, анализ,
админ-интерфейс) и `app/main.py`.

Подробнее:
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — архитектура, поток данных,
  модель БД;
- [docs/TELEGRAM_RESEARCH.md](docs/TELEGRAM_RESEARCH.md) — изучение Telegram
  (Bot API vs TDLib), выбор способа сбора данных.

## Установка и запуск

### 1. PostgreSQL

Установите PostgreSQL, создайте пользователя и базу:

```sql
CREATE ROLE tg_quality LOGIN PASSWORD 'tg_quality_pass';
CREATE DATABASE tg_quality_db OWNER tg_quality;
```

### 2. Виртуальное окружение и зависимости

```bash
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Файл `.env`

Скопируйте `.env.example` в `.env` и заполните секретные данные:

```bash
cp .env.example .env
```

| Переменная | Обязательна | Описание | Пример |
|---|---|---|---|
| `BOT_TOKEN` | да | Токен Telegram-бота от @BotFather | `1234567890:AAH...` |
| `ADMIN_IDS` | да | ID администраторов через запятую — кому разрешены команды бота | `123456789,987654321` |
| `TELEGRAM_PROXY` | нет | Прокси для `api.telegram.org`, если Telegram заблокирован (HTTP/SOCKS5) | `http://127.0.0.1:40000` |
| `DB_HOST` | да | Адрес сервера PostgreSQL | `localhost` |
| `DB_PORT` | да | Порт PostgreSQL | `5432` |
| `DB_NAME` | да | Имя базы данных | `tg_quality_db` |
| `DB_USER` | да | Пользователь PostgreSQL | `tg_quality` |
| `DB_PASSWORD` | да | Пароль пользователя PostgreSQL | `tg_quality_pass` |
| `YANDEX_API_KEY` | да (для анализа) | API-ключ сервисного аккаунта Yandex Cloud (роль `ai.languageModels.user`) | `AQVN...` |
| `YANDEX_FOLDER_ID` | да (для анализа) | ID каталога (folder) Yandex Cloud | `b1g...` |
| `YANDEX_MODEL` | нет | Модель YandexGPT | `yandexgpt/latest` |
| `YANDEX_API_URL` | нет | Эндпоинт OpenAI-совместимого API | `https://llm.api.cloud.yandex.net/v1/chat/completions` |
| `YANDEX_TIMEOUT` | нет | Таймаут запроса к LLM, секунд | `60` |
| `ANALYSIS_ENABLED` | нет | Включён ли автоматический анализ (`true`/`false`) | `true` |
| `ANALYSIS_CONTEXT_MESSAGES` | нет | Сколько предыдущих сообщений чата передавать в контекст | `6` |
| `ANALYSIS_MAX_CONCURRENCY` | нет | Максимум одновременных запросов к LLM | `2` |
| `LOG_LEVEL` | нет | Уровень логирования | `INFO` |

Секреты в репозиторий не попадают: `.env` исключён в `.gitignore`,
в репозитории лежит только `.env.example`.

### 4. Запуск

```bash
source venv/bin/activate
python -m app.main
```

При старте создаются таблицы в БД, бот подключается к Telegram и начинает
сохранять сообщения из групп, в которых он состоит.

### 5. Подключение бота к чатам

1. Создайте бота в @BotFather и получите `BOT_TOKEN`.
2. Добавьте бота в рабочую группу (супергруппу) Telegram.
3. Чтобы бот видел все сообщения в группе, отключите у него privacy mode
   (в @BotFather: `/setprivacy` → Disable) и/или сделайте бота администратором
   группы.
4. Напишите в группе текстовое сообщение — оно появится в БД, и для него
   запустится анализ.

## Команды администратора

| Команда | Описание |
|---|---|
| `/start`, `/help` | Справка по командам |
| `/chats` | Список чатов, которые видит бот |
| `/history [chat_id] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--user @username\|id] [--limit N]` | История переписки с фильтрами (по дате, пользователю, лимиту) |
| `/issues [chat_id] [--severity low\|medium\|high] [--limit N]` | Распознанные проблемы качества |
| `/stats [chat_id]` | Сводная статистика качества: средние оценки, токсичность, скорость ответа |
| `/assessment <message_id>` | Оценка качества конкретного сообщения |
| `/analyze <message_id>` | Повторно проанализировать сообщение |

У команды `/history` `chat_id` — числовой ID Telegram-чата (см. `/chats`).
Пример:

```
/history -1001234567890 --from 2025-12-01 --to 2025-12-31 --user @ivan --limit 30
```

## Как получить ключ Yandex GPT

1. В Yandex Cloud создайте каталог (folder) и сервисный аккаунт.
2. Назначьте сервисному аккаунту роль `ai.languageModels.user`.
3. Создайте API-ключ для сервисного аккаунта — это `YANDEX_API_KEY`,
   а `YANDEX_FOLDER_ID` — идентификатор каталога.
4. Получение и проверка ключа:
   [Yandex AI Studio — OpenAI-совместимый API](https://yandex.cloud/ru/docs/ai-studio/concepts/api).

## Модель данных

| Таблица | Назначение |
|---|---|
| `users` | Участники переписок Telegram (`tg_id`, `username`, имя, `is_admin`) |
| `chats` | Чаты (`tg_chat_id`, название, тип) |
| `messages` | Сообщения (`tg_message_id`, текст, дата, автор, чат, ответ на сообщение) |
| `interactions` | Взаимодействия: время ответа (`response_time_seconds`) |
| `quality_assessments` | Оценки качества сообщения от Yandex GPT |
| `quality_issues` | Распознанные проблемы качества (категория, важность, описание) |

## Тесты

```bash
source venv/bin/activate
pytest -q
```

Тесты используют SQLite в памяти и заглушку LLM (`MockYandexGPTClient`),
реальные токены и сеть не нужны.

## Демо без ключей (проверка работы)

Проверить пайплайн и БД без Telegram и Yandex GPT можно демо-скриптом с
заглушкой LLM:

```bash
source venv/bin/activate
python scripts/seed_demo.py --mock
```

Скрипт наполняет БД тестовым диалогом, запускает анализ и печатает историю,
статистику и распознанные проблемы. Без флага `--mock` используется настоящий
Yandex GPT (нужны `YANDEX_API_KEY` и `YANDEX_FOLDER_ID`).

## Видео-демонстрация

По результатам практики требуется снять видео-демонстрацию работы проекта.
Рекомендуемый сценарий:

1. Показать файл `.env` (без раскрытия полных ключей) и `pip install -r requirements.txt`.
2. Запустить `python -m app.main`, показать лог «Бот запущен…».
3. В тестовой группе написать несколько сообщений (в т. ч. одно токсичное).
4. Выполнить в боте `/chats`, `/history`, `/issues`, `/stats`, `/assessment`.
5. Показать запись в PostgreSQL: `SELECT * FROM messages; SELECT * FROM quality_assessments;`.
