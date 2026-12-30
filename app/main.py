import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse

from app.api.auth import router as auth_router
from app.api.dialogs import router as dialogs_router
from app.api.health import router as health_router
from app.api.invites import router as invites_router
from app.api.messages import router as messages_router
from app.api.rooms import router as rooms_router
from app.db import engine
from app.migrate import upgrade_database
from app.ws import handle


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(upgrade_database)
    try:
        yield
    finally:
        await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="tuma", lifespan=lifespan)
    app.include_router(auth_router, prefix="/auth", tags=["auth"])
    app.include_router(health_router)
    app.include_router(rooms_router, prefix="/rooms")
    app.include_router(messages_router, prefix="/messages")
    app.include_router(dialogs_router, prefix="/dialogs")
    app.include_router(invites_router, prefix="/invites", tags=["invites"])

    @app.get("/")
    async def index():
        return FileResponse("index.html")

    @app.websocket("/ws")
    async def websocket(ws_internal: WebSocket):
        await handle(ws_internal)

    return app


app = create_app()
