# План разработки Tuma

- **Этап 1:** каркас, auth, БД, `/healthz`.
- **Этап 2:** WS v2 (диалоги `dm:A:B` и комнаты `room:N`, история из SQLite, онлайн-список, обновление `AGENTS.md`).
- **Этап 3:** адаптивный фронтенд под ПК и мобильные экраны в одном `index.html` (логин/регистрация, списки комнат и диалогов, история сообщений с подгрузкой при скролле вверх, онлайн-список, токен в `localStorage`).
- **Этап 4:** Docker Compose (Dockerfile на `python:slim`, non-root, `HEALTHCHECK /healthz`, `docker-compose.yml` с портом 8000, volume для `/data` и `--workers 1`).
- **Этап 5:** финальный `README.md` с деплоем одной командой, `scripts/smoke.py` и очистка временных файлов.
- **Этап 6:** GitHub Actions CI (`.github/workflows/ci.yml`) с автоматическим запуском `python scripts/smoke.py` при push и pull request в `main`.
- **Этап 7:** закрытая регистрация по одноразовым инвайтам, admin API `/invites`, лимит `MAX_USERS`, фронтенд пригласительных ссылок и smoke-проверки.
