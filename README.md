# Tuma

Одностраничный мессенджер на FastAPI + WebSockets: регистрация, комнаты, личные диалоги, онлайн-статус и история сообщений в SQLite. Весь интерфейс находится в `index.html`.

## Запуск одним командой через Docker

Из корня репозитория:

```bash
docker compose up --build -d
```

Откройте [http://127.0.0.1:8000](http://127.0.0.1:8000). Данные хранятся в Docker volume `tuma_data` и сохраняются между перезапусками контейнера.

Для боевого развертывания задайте длинный случайный `SECRET` в `.env` (пример — в `.env.example`); значение по умолчанию предназначено только для локальной работы.

Полезные команды:

```bash
docker compose logs -f          # журналы сервера
docker compose down             # остановка, volume с данными сохраняется
```

## Локальный запуск

Требуется Python 3.12. Команды выполняются строго из корня репозитория:

```bash
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

По умолчанию БД создается в `./tuma.db`. Настройки `SECRET` и `DB_PATH` можно задать в `.env` или переменных окружения.

## Smoke-проверка

```bash
python scripts/smoke.py
```

Скрипт автономно поднимает сервер на свободном локальном порту и использует временную SQLite БД, которая удаляется после завершения. Проверяются регистрация и вход, `/auth/me`, создание комнаты, WebSocket `join`/`chat`/`online`/`leave`, личные диалоги, пагинация истории и восстановление истории после переподключения.

## HTTP API

- `GET /` — интерфейс;
- `GET /healthz` — проверка состояния;
- `POST /auth/register`, `POST /auth/login`, `GET /auth/me`;
- `GET /rooms`, `POST /rooms`;
- `GET /dialogs`.

HTTP-запросы используют `Authorization: Bearer <JWT>`. WebSocket подключается к `/ws?token=<urlencoded JWT>`. Подробности протокола и targets `room:N` / `dm:A:B` описаны в `AGENTS.md`.
