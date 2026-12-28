from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from llm import LLMUnavailableError, load_backend_env

# Load backend/.env before importing routers or modules that read os.environ
load_backend_env()

from db import UPLOADS_DIR, get_conn, init_db
from helpers import expire_stale_sessions
from realtime import hub
from routers import agent, clubs, complaints, exam_prep, library, lost_found, memory, overview, rag, study, today, yogunluk

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


async def _expiry_broadcaster() -> None:
    """Checks every 5s for Pomodoro timers that expired naturally and pushes instant WS alerts."""
    while True:
        await asyncio.sleep(5)
        try:
            conn = get_conn()
            try:
                expired = expire_stale_sessions(conn)
            finally:
                conn.close()
            for ev in expired:
                await hub.broadcast({
                    "type": "table_updated",
                    "action": "expired",
                    "table_id": ev["table_id"],
                    "label": ev["label"],
                })
                if ev["watchers"]:
                    await hub.send_to_watchers(ev["watchers"], {
                        "type": "seat_opened",
                        "table_id": ev["table_id"],
                        "label": ev["label"],
                        "building": ev["building"],
                        "zone": ev["zone"],
                    })
        except asyncio.CancelledError:
            raise
        except Exception:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    task = asyncio.create_task(_expiry_broadcaster())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="WeAta Backend API", version="1.0.0", lifespan=lifespan)


@app.exception_handler(LLMUnavailableError)
async def llm_unavailable_handler(request: Request, exc: LLMUnavailableError):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/health", tags=["Health"])
def health_check():
    return {"ok": True, "service": "WeAta Backend API"}


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Feature routers — teammates edit their own router file cleanly.
app.include_router(overview.router)
app.include_router(library.router)
app.include_router(yogunluk.router)
app.include_router(lost_found.router)
app.include_router(complaints.router)
app.include_router(study.router)
app.include_router(rag.router)
app.include_router(agent.router)
app.include_router(today.router)
app.include_router(memory.router)
app.include_router(clubs.router)
app.include_router(exam_prep.router)

app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket, user: str | None = None):
    await hub.connect(ws, user_id=user)
    try:
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_text("pong")
    except WebSocketDisconnect:
        await hub.disconnect(ws)
    except Exception:
        await hub.disconnect(ws)


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(404, "API route not found")
    if FRONTEND_DIST.exists():
        candidate = (FRONTEND_DIST / full_path).resolve()
        if full_path and candidate.is_file() and str(candidate).startswith(str(FRONTEND_DIST.resolve())):
            return FileResponse(candidate)
        index = FRONTEND_DIST / "index.html"
        if index.is_file():
            return FileResponse(index)
    return {"status": "WeAta Backend API running", "docs": "/docs"}
