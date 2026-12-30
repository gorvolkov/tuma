# Tuma

Одностраничный мессенджер на FastAPI + WebSockets: закрытая регистрация по одноразовым инвайтам, комнаты, личные диалоги, онлайн-статус и история сообщений в SQLite. Весь интерфейс находится в `index.html`.

## Запуск одним командой через Docker

Образ собирается и публикуется в GHCR после успешного smoke-теста в GitHub Actions. Сборка образа на сервере не нужна. Из корня репозитория:

```bash
docker compose pull && docker compose up -d
```

Откройте [http://127.0.0.1:8000](http://127.0.0.1:8000). Данные хранятся в Docker volume `tuma_data` и сохраняются между перезапусками контейнера.

Для боевого развертывания задайте длинный случайный `SECRET` в `.env` (пример — в `.env.example`); значение по умолчанию предназначено только для локальной работы.

Полезные команды:

```bash
docker compose logs -f          # журналы сервера
docker compose down             # остановка, volume с данными сохраняется
```

## Автоматический деплой и резервные копии

В GitHub Secrets добавьте:

- `VPS_HOST` — IP или домен VPS;
- `VPS_USER` — SSH-пользователь (обычно `root`);
- `VPS_SSH_KEY` — приватный SSH-ключ с доступом к VPS.

После успешной сборки и публикации образа job `deploy` выполняет на сервере `docker compose pull`, `docker compose up -d --remove-orphans` и `docker image prune -f`.

Бэкап SQLite создаётся через `sqlite3.backup`, сжимается в `.gz` и сохраняется в `/opt/tuma/backups/` с датой в имени. Архивы старше 14 дней удаляются автоматически.

Запуск на хосте с путём к примонтированной БД:

```bash
python3 scripts/backup_db.py --db /path/to/tuma.db --backup-dir /opt/tuma/backups
```

Ежедневный бэкап через контейнер. Добавьте строку в `crontab -e` на VPS:

```cron
0 3 * * * docker exec --user root tuma-tuma-1 python3 /app/scripts/backup_db.py --db /data/tuma.db --backup-dir /opt/tuma/backups >> /opt/tuma/backup.log 2>&1
```

## Локальный запуск

Требуется Python 3.12. Команды выполняются строго из корня репозитория:

```bash
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

По умолчанию БД создается в `./tuma.db`. При старте сервер автоматически применяет миграции Alembic; вручную это можно сделать командой `python -m alembic upgrade head`. Настройки `SECRET`, `DB_PATH` и `MAX_USERS` можно задать в `.env` или переменных окружения. Первый пользователь получает `id = 1` и права администратора без инвайта; его аккаунт нельзя удалить. Остальным нужен действующий одноразовый код приглашения. Админ может создавать инвайты через `POST /invites` и отзывать неиспользованные через `DELETE /invites/{id}`. Для `/auth/login` и `/auth/register` действует лимит 10 попыток в минуту с одного IP.

## Smoke-проверка

```bash
python scripts/smoke.py
```

Скрипт автономно поднимает сервер на свободном локальном порту и использует временную SQLite БД, которая удаляется после завершения. Проверяются применение миграций, инвайты и лимит регистраций, регистрация и вход, ограничение частоты auth-запросов, `/auth/me`, создание комнаты, WebSocket `join`/`chat`/`online`/`leave`, личные диалоги, пагинация истории, восстановление истории после переподключения, а также редактирование сообщений, переименование и удаление комнат, удаление сообщений и аккаунта, запрет удаления суперпользователя.

## HTTP API

- `GET /` — интерфейс;
- `GET /healthz` — проверка состояния;
- `POST /auth/register`, `POST /auth/login`, `GET /auth/me`, `DELETE /auth/account` (тело: текущий `password`);
- `GET /rooms`, `POST /rooms`, `PATCH /rooms/{id}`, `DELETE /rooms/{id}` — создателю комнаты или администратору (`id = 1`);
- `PATCH /messages/{id}` — только автору сообщения; пустой текст запрещён;
- `DELETE /messages/{id}` — только автору сообщения;
- `GET /dialogs`;
- `GET /invites`, `POST /invites`, `DELETE /invites/{id}` — только для администратора (`id = 1`).

HTTP-запросы используют `Authorization: Bearer <JWT>`. WebSocket подключается к `/ws?token=<urlencoded JWT>`. Сервер рассылает `message_updated`, `message_deleted`, `room_updated`, `room_deleted`, `user_deleted` и `account_deleted`; после удаления аккаунта его активные сокеты закрываются с кодом `4001`. Сообщения удалённого пользователя сохраняются с `from_id = NULL` и отображаются как «Тень Тумы». Подробности протокола и targets `room:N` / `dm:A:B` описаны в `AGENTS.md`.
