"""FastAPI 入口。启动时建表，开发期允许 Vite 跨域。"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .admin import router as admin_router
from .api import router
from .ask_api import router as ask_router
from .claims_api import router as claims_router
from .corrections import router as corrections_router
from .eval import router as eval_router
from .feed import router as feed_router
from .story_api import router as story_router
from .config import DEV_ORIGIN, DB_PATH
from .db import init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Onefold API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[DEV_ORIGIN, "http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(admin_router)
app.include_router(eval_router)
app.include_router(corrections_router)
app.include_router(story_router)
app.include_router(claims_router)
app.include_router(ask_router)
app.include_router(feed_router)


@app.get("/health")
def health():
    return {"ok": True, "db": str(DB_PATH)}
