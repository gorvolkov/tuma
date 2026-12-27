from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse

from app.api.auth import router as auth_router
from app.api.health import router as health_router
from app.db import engine, init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="tuma", lifespan=lifespan)
    app.include_router(auth_router, prefix="/auth", tags=["auth"])
    app.include_router(health_router)

    @app.get("/")
    async def index():
        return FileResponse("index.html")

    return app


app = create_app()
