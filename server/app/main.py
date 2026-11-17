from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import BASE_DIR, settings
from .db import init_db
from .routers import admin, agent, inbound, media, ws
from .routers import settings as settings_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="IM Relay",
    description="Self-hosted IM bridge: durable delivery protocol with pluggable client channels",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(agent.router)
app.include_router(media.router)
app.include_router(inbound.agent_router)
app.include_router(inbound.admin_router)
app.include_router(admin.public_router)
app.include_router(admin.router)
app.include_router(settings_router.router)
app.include_router(ws.router)


@app.get("/health")
def health() -> dict:
    return {"ok": True, "service": "im-relay", "version": "0.1.0"}


dist = BASE_DIR.parent / "web" / "dist"
if dist.exists():
    app.mount("/", StaticFiles(directory=Path(dist), html=True), name="web")
else:
    @app.get("/")
    def index() -> JSONResponse:
        return JSONResponse(
            {
                "service": "im-relay",
                "docs": "/docs",
                "hint": "build web/ (npm run build) to serve the admin UI here",
            }
        )