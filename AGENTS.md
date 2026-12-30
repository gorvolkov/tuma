# Tuma — AGENTS.md

Одностраничный мессенджер: FastAPI + WebSockets, весь интерфейс в одном HTML-файле. Корень репозитория = корень приложения.

## Запуск и зависимости

- Сервер: `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` **строго из корня репозитория**. `index()` отдаёт `FileResponse("index.html")` — путь относителен CWD, из другой папки будет 500 на `/`.
- Миграции Alembic применяются автоматически до запуска сервера. Вручную: `python -m alembic upgrade head`; путь к БД берётся из `DB_PATH`.
- UI: `http://127.0.0.1:8000`. Несколько вкладок = несколько участников.
- Зависимости: `python -m pip install -r requirements.txt`; Python 3.12.
- HTTP-маршруты: `GET /`, `GET /healthz`, `POST /auth/register`, `POST /auth/login`, `GET /auth/me`, `DELETE /auth/account`, `GET /rooms`, `POST /rooms`, `PATCH /rooms/{id}`, `DELETE /rooms/{id}`, `PATCH /messages/{id}`, `DELETE /messages/{id}`, `POST /messages/{id}/reactions`, `GET /dialogs`, `GET /invites`, `POST /invites`, `DELETE /invites/{id}`; WebSocket — `/ws`.
- HTTP auth — Bearer JWT. Для WebSocket токен передаётся параметром `/ws?token=<urlencoded JWT>`.

## Протокол WebSocket v2 (`/ws?token=<urlencoded>`)

- При подключении сервер проверяет JWT и существующего пользователя. При ошибке шлёт `error` и закрывает соединение кодом **4001**.
- Сервер → клиент при подключении: `hello{user_id,login}`.
- Клиент → сервер:
  - `{"type":"join","target":"room:N"}` — подключиться к существующей комнате;
  - `{"type":"join","target":"dm:A:B"}` — подключиться к диалогу; `A` и `B` — ID пользователей, target канонизируется как `dm:min(A,B):max(A,B)`, доступ только участникам;
  - `{"type":"leave_target","target":"..."}` — отписаться;
  - `{"type":"chat","target":"...","text":"...","reply_to_id":<id>}` — отправить сообщение, необязательно как ответ; пустой текст игнорируется;
  - `{"type":"typing","target":"..."}` — показать индикатор набора текста другим участникам target;
  - `{"type":"history","target":"...","before":<id>,"limit":50}` — подгрузить более старые сообщения уже подключённого target.
- Сервер → клиент: `history{target,messages,has_more}`, `join{target,user_id}`, `leave{target,user_id}`, `online{target,users}`, `chat{target,id,from_id,from_login,text,time,edited_at,is_edited}`, `message_updated{message_id,target,text,edited_at,is_edited}`, `message_deleted{message_id,target}`, `reaction_updated{message_id,target,reactions}`, `typing{target,user_id,login}`, `room_updated{room_id,target,name,owner_id}`, `room_deleted{room_id,target}`, `user_deleted{user_id}`, `account_deleted{user_id}`, `error{message,target?}`.
- `online.users` — список ID пользователей, подключённых к target. При входе и выходе рассылаются полные обновления списка.
- Сообщения в `chat` и `history` содержат `reactions[{emoji,count,user_ids}]`, `reply_to_id`, `reply` и `reply_deleted`. При удалении исходника `reply_to_id` становится `NULL`, а снимок автора и текста позволяет показать «Исходное сообщение удалено». `typing` не сохраняется в БД.
- История читается из SQLite. По умолчанию возвращаются последние 50 сообщений в хронологическом порядке; `before` означает «сообщения с id меньше указанного», `limit` ограничен 1–100. `has_more` показывает, есть ли ещё более старые сообщения.
- Сообщения сохраняются в SQLite до рассылки `chat`; после рестарта сервера история остаётся.

## Состояние и особенности

- Онлайн-состояние хранится в модульном `manager` (`dict target -> dict user_id -> WebSocket`), а все активные соединения — в `connections` для глобальных событий и закрытия сессий. Рестарт процесса = все «вышли»; история хранится в БД.
- Мёртвые сокеты удаляются лениво внутри `broadcast` под `ChatManager._lock`; события `leave` и `online` рассылаются в `finally` обработчика `/ws`.
- Модели: `User`, `Invite`, `Room`, `Message`, `MessageReaction`; настройки `SECRET`, `DB_PATH` и `MAX_USERS` читаются из `.env` или переменных окружения. При удалении пользователя сообщения сохраняются с `from_id = NULL` и показываются как «Тень Тумы» (`ON DELETE SET NULL`). У аккаунта `id = 1` удаление запрещено. У сообщений хранится `edited_at`; у комнат и сообщений есть авторизованные HTTP-обновления с WebSocket-уведомлениями.
- Ветка `main`, origin `https://github.com/gorvolkov/tuma.git`, уже трекает `origin/main` → после коммита достаточно `git push`. user.name/email предустановлены (gorvolkov / steppenwolfff@mail.ru), credential.helper=manager — пуш ходит без запросов.
- `core.autocrlf=true`: предупреждения `LF will be replaced by CRLF` при `git add` — ожидаемое поведение на Windows, не ошибка.
- `.gitignore` покрывает `__pycache__/`, `*.pyc`, venv, `.env`, `*.db*`. Лежащий в корне `__pycache__/` неотслеживаем — не удалять руками без причины.

## Стиль кода и миграции

- Используй строгую типизацию: type hints для функций, аргументов и возвращаемых значений.
- Docstrings добавляй только для сложной логики, не для тривиальных функций.
- Любые будущие изменения моделей БД оформляй только новой миграцией: `python -m alembic revision --autogenerate -m "описание"`. Не используй `create_all` и не изменяй схему вручную.
- Перед каждым push обновляй `CHANGELOG.md`. Smoke-тест выполняется GitHub Actions после push/PR; после пуша проверяй его результат.

## Тесты

GitHub Actions CI (`.github/workflows/ci.yml`) автоматически запускает `python scripts/smoke.py` при push и pull request в `main`. После пуша проверяй статус workflow и результат smoke-теста. Локальный запуск выполняй только для диагностики или при изменениях CI; регулярно перед пушем его не запускай. Smoke проверяет применение миграций, регистрация первого админа без инвайта, отказ остальных без инвайта, создание, использование и отзыв инвайта, лимит `MAX_USERS`, регистрацию и вход, лимит частоты auth-запросов (HTTP 429), комнаты, WebSocket `join`/`chat`/`online`/`leave`, DM и историю после reconnect, редактирование сообщений, переименование и удаление комнат, удаление сообщений и аккаунта, ответы и пометку удалённого исходника, добавление/снятие реакций, typing, защита аккаунта `id = 1`. Линтеров и форматтеров в репозитории нет. Не добавлять тулинг «на всякий случай» без задачи.

## Правила работы агента
- Отвечай максимально кратко и по делу, без длинных рассуждений в чате.
- Перед сохранением файла продумывай код целиком, чтобы не перезаписывать один файл по несколько раз.
- Фронтенд (index.html) делай адаптивным под мобильные экраны (responsive CSS + мета-тег viewport).
- Регистрация закрыта: первый пользователь (`id = 1`) становится администратором; остальным нужен валидный неиспользованный непросроченный инвайт и свободное место по `MAX_USERS`. API `/invites` доступен только администратору (`id = 1`).
- После push в `main` проверяй результат GitHub Actions CI; при падении smoke-теста исправляй причину. Локальный smoke-тест перед пушем не обязателен.
- После каждого завершенного этапа делай осмысленный `git commit` и `git push`, затем проверяй результат GitHub Actions CI.

## Приватность
В проекте принципиально не используются email, телефоны, реальные ФИО и сторонние трекеры/аналитика. Регистрация только по **никнейму и инвайт-коду**».
