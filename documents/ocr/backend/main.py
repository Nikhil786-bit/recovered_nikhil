"""FastAPI entrypoint for Toyota Tsusho – AI-Based Document Verification.

Run from documents/ocr:
    ../.venv_paddleocr_vl/bin/python -m uvicorn backend.main:app --reload --port 8000
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .database import SessionLocal, init_db
from .routers import comparison, dashboard, documents, reports, system
from .routers import accuracy
from .routers import extraction
from .services import workflow_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()

    # Seed existing output_pagewise documents once (in background)
    if config.SEED_EXISTING:
        db = SessionLocal()
        try:
            synced = workflow_service.get_setting(db, "legacy_synced", "0")
            running = workflow_service.get_setting(db, "legacy_sync_status", "")
        finally:
            db.close()
        if synced != "1" and running != "running":
            workflow_service.start_legacy_sync(force=False)

    yield


app = FastAPI(
    title=config.APP_TITLE,
    description=f"{config.TAGLINE}. PaddleOCR-VL based document extraction, cross-verification and Excel reporting.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API routers
app.include_router(dashboard.router, prefix="/api")
app.include_router(documents.router, prefix="/api")
app.include_router(documents.batches_router, prefix="/api")
app.include_router(comparison.router, prefix="/api")
app.include_router(comparison.discrepancies_router, prefix="/api")
app.include_router(reports.router, prefix="/api")
app.include_router(system.router, prefix="/api")
app.include_router(accuracy.router, prefix="/api")
app.include_router(extraction.router, prefix="/api")

# Optional: serve built frontend (frontend/dist) from the same server
FRONTEND_DIST = config.OCR_ROOT / "frontend" / "dist"

if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def serve_frontend(full_path: str):
    if full_path.startswith("api"):
        return {"detail": "Not Found"}
    dist = Path(FRONTEND_DIST)
    if dist.exists():
        candidate = dist / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        index = dist / "index.html"
        if index.exists():
            return FileResponse(index)
    return {
        "message": f"{config.APP_TITLE} API is running.",
        "docs": "/docs",
        "frontend": "Run `npm run dev` in documents/ocr/frontend or build it with `npm run build`.",
    }
