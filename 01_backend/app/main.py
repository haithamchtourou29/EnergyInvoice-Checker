# File: backend/app/main.py
"""
Système d'Extraction de Factures — FastAPI Backend [Reload Triggered]
"""
import traceback

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.api import auth, documents, export

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Prechargement des modeles lourds au demarrage (avant la premiere requete)."""
    import logging
    logger = logging.getLogger("startup")

    from app.pipeline.ocr.paddle_engine import is_remote_mode

    if is_remote_mode():
        import os
        kaggle_url = os.getenv("KAGGLE_OCR_URL", "")
        logger.info(f"[STARTUP] Mode OCR REMOTE actif -> {kaggle_url}")
        logger.info("[STARTUP] Pas de chargement PaddleOCR local (GPU Kaggle).")
    else:
        logger.info("[STARTUP] Mode OCR LOCAL (CPU). Prechargement PaddleOCR...")
        loop = asyncio.get_event_loop()
        with ThreadPoolExecutor(max_workers=1) as pool:
            from app.pipeline.ocr.paddle_engine import get_ocr_engine
            await loop.run_in_executor(pool, get_ocr_engine)

    # Prechargement TableService
    from app.pipeline.tables.table_service import get_table_service
    get_table_service()

    logger.info("[STARTUP] API prete.")
    yield
    logger.info("[SHUTDOWN] Nettoyage.")

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "API REST pour l'extraction automatique de données depuis des factures "
        "(images / PDF) via OCR PaddleOCR (PP-OCRv4) et contrôle de cohérence financière."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# ── CORS ──────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:5500",
        "http://localhost:5500",
    ],
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    tb_str = traceback.format_exc()
    print("=== SERVER EXCEPTION TRACEBACK ===", flush=True)
    print(tb_str, flush=True)
    print("=================================", flush=True)
    return JSONResponse(
        status_code=500,
        content={"detail": f"{type(exc).__name__}: {exc}\n\nTraceback:\n{tb_str}"},
    )

# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(export.router)

from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import os

_base_parent = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
frontend_dir = os.path.join(_base_parent, "02_frontend")
if not os.path.exists(frontend_dir):
    frontend_dir = os.path.join(_base_parent, "frontend")
if os.path.exists(frontend_dir):
    app.mount("/static", StaticFiles(directory=frontend_dir), name="static")

@app.get("/ui", tags=["Interface"])
async def serve_ui():
    index_path = os.path.join(frontend_dir, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return JSONResponse(status_code=404, content={"detail": "Frontend non trouvé"})

@app.get("/dashboard", tags=["Interface"])
async def serve_dashboard():
    dash_path = os.path.join(frontend_dir, "dashboard.html")
    if os.path.exists(dash_path):
        return FileResponse(dash_path)
    return JSONResponse(status_code=404, content={"detail": "Dashboard non trouvé"})

@app.get("/split-screen", tags=["Interface"])
async def serve_split_screen():
    split_path = os.path.join(frontend_dir, "split_screen.html")
    if os.path.exists(split_path):
        return FileResponse(split_path)
    return JSONResponse(status_code=404, content={"detail": "Split-Screen non trouvé"})


# ── Health check ──────────────────────────────────────────────────────────────
@app.get("/", tags=["Health"])
async def root():
    return {
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "running",
        "ui": "/ui",
        "docs": "/docs",
    }


@app.get("/health", tags=["Health"])
async def health():
    return {"status": "ok"}

