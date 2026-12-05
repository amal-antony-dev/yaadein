"""FastAPI app: sender API, the static sender pages, and published gifts (recipient API + edit links).

    uv run uvicorn yaadein.api.main:app --reload
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from yaadein.api.routes import gifts, recipient
from yaadein.core.db.pool import DBBusy, close_pool, open_pool
from yaadein.core.events import hub

STATIC = Path(__file__).parent / "static"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await open_pool()
    await hub.start()
    yield
    await hub.stop()
    await close_pool()


app = FastAPI(title="Yaadein", lifespan=lifespan)
app.include_router(gifts.router)
app.include_router(recipient.router)
@app.exception_handler(DBBusy)
async def db_busy(_request: Request, _exc: DBBusy):
    return JSONResponse({"detail": "We're very busy right now. Please try again in a moment."},
                        status_code=503, headers={"Retry-After": "5"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/make", include_in_schema=False)
async def make_start():
    """The sender app's welcome page (the old test page stays at / for development)."""
    return FileResponse(STATIC / "make" / "start.html")


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC / "index.html")
