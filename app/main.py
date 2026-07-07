from __future__ import annotations
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from app.api.routes import router
from app.config import get_settings
from app.utils.logging import setup_logging

settings = get_settings()
setup_logging(settings.log_level)

app = FastAPI(title=settings.app_name)
app.include_router(router)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / 'static'
app.mount('/static', StaticFiles(directory=STATIC_DIR), name='static')
app.mount('/storage', StaticFiles(directory=settings.storage_dir), name='storage')


@app.get('/')
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / 'index.html')
