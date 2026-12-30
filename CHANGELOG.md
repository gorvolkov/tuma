# Changelog

Все заметные изменения проекта документируются в этом файле.

Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.0.0/),
а версии следуют [Semantic Versioning](https://semver.org/lang/ru/).

## [Unreleased]

### Fixed

- Исправлена адаптивность интерфейса для iOS Safari: начальный масштаб, горизонтальное переполнение, размер полей ввода и высота с динамической адресной строкой.

## [v0.2.0] - 2026-12-30

### Changed

- Интерфейс переведён на «Тума»: добавлен эпиграф, переименованы темы, убран `display_name` из UI.
- Backend, API и WebSocket перешли на `login`/`from_login`; колонка `users.display_name` удалена миграцией Alembic с `batch_alter_table`.

## [v0.1.4] - 2026-12-30

### Added

- Автоматический deploy на VPS через `appleboy/ssh-action` после успешной сборки и публикации GHCR image.
- Горячий SQLite/WAL backup через `sqlite3.backup` с gzip-сжатием, хранением в `/opt/tuma/backups/` и удалением архивов старше 14 дней.

## [v0.1.3] - 2026-12-30

### Added

- GitHub Actions собирает и публикует `ghcr.io/gorvolkov/tuma:latest` после успешного smoke-теста при push в `main`.

### Changed

- Docker Compose использует готовый GHCR image; запуск на VPS выполняется через `docker compose pull && docker compose up -d` без сборки образа.

## [v0.1.2] - 2026-12-30

### Changed

- Правило проверки: smoke-тест выполняется GitHub Actions после push/PR, локальный запуск используется только для диагностики или при изменениях CI.

## [v0.1.1] - 2026-12-30

### Added

- Правила приватности: регистрация только по никнейму и инвайт-коду, без email, телефонов, реальных ФИО и сторонних трекеров.

## [v0.1.0] - 2026-12-30

### Added

- Базовый мессенджер на FastAPI и WebSockets: комнаты, личные диалоги, онлайн-статус и история сообщений.
- Адаптивный интерфейс с марсианскими темами для ПК и мобильных устройств.
- Закрытая регистрация по одноразовым инвайтам, admin API и лимит `MAX_USERS`.
- Миграции Alembic для асинхронной SQLite и автоматическое применение при старте.
- Ограничение частоты запросов к `/auth/login` и `/auth/register`: 10 попыток в минуту с одного IP, ответ 429.
- GitHub Actions CI со smoke-тестом при push и pull request в `main`.

### Changed

- Схема SQLite переведена под управление Alembic; `create_all` больше не вызывается при старте.
