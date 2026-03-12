from contextlib import asynccontextmanager

from fastapi import FastAPI

from queue_app.api import auth
from queue_app.api import queue as queue_router
from queue_app.api import participant as participant_router
from queue_app.api import ws as ws_router
from queue_app.db.database import engine, Base
from queue_app.db import models  # noqa

from fastapi.middleware.cors import CORSMiddleware

@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


app = FastAPI(
    title="Queue Management API",
    description="API для управления электронной очередью",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # в продакшене заменить на конкретный домен фронта
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(queue_router.router, prefix="/api", tags=["queue"])
app.include_router(participant_router.router, prefix="/participants", tags=["participants"])
app.include_router(ws_router.router, prefix="/ws", tags=["websocket"])


@app.get("/health", tags=["service"])
async def health():
    return {"status": "ok"}