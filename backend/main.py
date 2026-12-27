from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from db import UPLOADS_DIR, init_db
from routers import agent, complaints, exam_prep, library, lost_found, meal, overview, rag, study

app = FastAPI(title="WeAta Backend API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@app.on_event("startup")
def on_startup() -> None:
    init_db()


# Feature routers — teammates edit their own router file cleanly.
app.include_router(overview.router)
app.include_router(library.router)
app.include_router(meal.router)
app.include_router(lost_found.router)
app.include_router(complaints.router)
app.include_router(study.router)
app.include_router(rag.router)
app.include_router(agent.router)
app.include_router(exam_prep.router)

app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")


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
