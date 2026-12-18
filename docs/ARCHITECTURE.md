# Архитектура проекта

## Цель

Система собирает сообщения из корпоративных Telegram-чатов и автоматически
оценивает качество коммуникаций (корректность, стиль, вежливость, токсичность,
соответствие корпоративным стандартам, скорость ответов). Администратор получает
историю переписки с фильтрами и список распознанных проблем командами бота.

## Модульная структура

Проект разделён на модули так, чтобы каждый отвечал за одну зону
ответственности (как в плане реализации проекта):

```
                    +--------------------------------------+
                    |        Telegram (группы/чаты)         |
                    |  сотрудники пишут сообщения в группе  |
                    +------------------+-------------------+
                                       | Bot API (long polling)
                                       v
   +--------------------------+   +----------------------------+
   |  telegram/collector.py   |-->|   db/repository.py         |
   |  сбор сообщений          |   |   запись в PostgreSQL      |
   +------------+-------------+   +-------------+--------------+
                |  фоновые задачи               |
                v                               v
   +--------------------------+   +----------------------------+
   |  analysis/pipeline.py    |-->|  analysis/yandex_gpt.py    |
   |  пайплайн анализа        |   |  Yandex GPT (AI Studio)    |
   +------------+-------------+   +----------------------------+
                |  оценки и проблемы
                v
   +--------------------------+   +----------------------------+
   |  telegram/admin.py       |<--|  PostgreSQL                |
   |  команды администратора  |   |  (SQLAlchemy 2.0)          |
   +--------------------------+   +----------------------------+
```

### Модуль интеграции с базой данных (`app/db/`)

- `base.py` — engine, фабрика сессий, `init_db()`, контекст `session_scope()`;
- `models.py` — таблицы SQLAlchemy (`users`, `chats`, `messages`,
  `interactions`, `quality_assessments`, `quality_issues`);
- `repository.py` — все функции работы с БД, которые вызывают другие модули
  (upsert пользователей/чатов, добавление сообщений, выборка истории с
  фильтрами, расчёт времени ответа, сохранение оценок и проблем, статистика).

### Модуль интеграции с Telegram для сбора данных (`app/telegram/collector.py`)

Обработчик aiogram на все сообщения в группах/супергруппах:

1. игнорирует ботов и сообщения без текста (учитываются `text` и `caption`);
2. создаёт/обновляет чат и пользователя;
3. сохраняет сообщение в БД;
4. пересчитывает «взаимодействие» (время ответа) для предыдущего и нового
   сообщения;
5. в фоне (с ограничением параллельности) запускает анализ нового сообщения.

### Модуль анализа качества (`app/analysis/`)

- `metrics.py` — локальные метрики без LLM: `response_time_seconds` (время до
  следующего сообщения от другого пользователя), длина сообщения;
- `yandex_gpt.py` — клиент OpenAI-совместимого API Yandex Cloud AI Studio
  (`POST https://llm.api.cloud.yandex.net/v1/chat/completions`, заголовок
  `Authorization: Api-Key ...`, модель `gpt://<folder_id>/yandexgpt/latest`);
- `pipeline.py` — пайплайн: контекст переписки + сообщение → системный промпт
  с требованием строгого JSON → парсинг ответа (устойчив к markdown-обёртке)
  → нормализация (0–10) → сохранение `QualityAssessment` и `QualityIssue`.
  Ошибки LLM не роняют процесс: оценка сохраняется со статусом `failed` и
  текстом ошибки.

### Интерфейс администратора (`app/telegram/admin.py`)

Команды бота (доступны только для `ADMIN_IDS`):

| Команда | Назначение |
|---|---|
| `/chats` | список чатов в БД |
| `/history [chat_id] [--from --to --user --limit]` | история с фильтрами |
| `/issues [chat_id] [--severity] [--limit]` | распознанные проблемы качества |
| `/stats [chat_id]` | сводная статистика |
| `/assessment <message_id>` | оценка конкретного сообщения |
| `/analyze <message_id>` | повторный анализ |

### Общий модуль

- `app/config.py` — настройки из `.env` (`load_dotenv()`) + свойства
  `database_url`, `yandex_model_uri`, `yandex_configured`;
- `app/telegram/bot.py` — сборка `Bot`/`Dispatcher`, подключение роутеров;
- `app/main.py` — точка входа: `init_db()`, запуск polling.

## Модель данных

```
users (tg_id, username, first_name, last_name, is_bot, is_admin)
chats (tg_chat_id, title, chat_type)
messages (tg_message_id, chat_id -> chats, user_id -> users,
          text, message_date, reply_to_tg_message_id)
interactions (message_id -> messages, response_message_id -> messages,
              response_time_seconds)
quality_assessments (message_id -> messages, correctness, style, politeness,
                     toxicity, compliance, score, response_time_seconds,
                     summary, raw_response, model, status, error)
quality_issues (assessment_id -> quality_assessments, category, severity,
                description)
```

## Поток данных

1. Сообщение в группе → `collector.on_message` → `messages` (+ `interactions`).
2. Фоновая задача → `pipeline.analyze_message` → контекст из `messages` →
   `YandexGPTClient.complete` → `quality_assessments` + `quality_issues`.
3. Администратор → команда бота → `repository` (SELECT) → ответ в Telegram.

## Конфигурация и секреты

Все секреты (токен бота, ключ Yandex Cloud, пароль БД) — только в `.env`,
который исключён из git; в репозитории есть `.env.example` и таблица полей в
`README.md`. Настройки читаются один раз при старте (`get_settings()`).
