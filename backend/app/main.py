"""FastAPI entry point: ``uvicorn app.main:app`` from the backend folder.

Serves the JSON API under ``/api`` and the built browser UI (``frontend/dist``) at ``/``.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.api import access, auth, characters, classes, editor, lore, play, rebuild, review, saves, skills, system, trade, worlds
from app.api import play_fights, play_hero, play_holdings, play_town
from app.config import REPO_ROOT
from app.state import AppState
from app.art.draw import ArtWorker
from app.ticker import Ticker
from app.worldgen.continents import ContinentWorker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

UI_DIR = REPO_ROOT / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.app = AppState.create()
    app.state.app.ticker = Ticker(app.state.app)
    app.state.app.ticker.start()
    app.state.app.artist = ArtWorker(app.state.app)
    app.state.app.artist.start()
    app.state.app.continents = ContinentWorker(app.state.app)
    app.state.app.continents.start()
    yield
    await app.state.app.continents.stop()
    await app.state.app.artist.stop()
    await app.state.app.ticker.stop()
    await app.state.app.llm.aclose()


app = FastAPI(title="TTRPG LLM DM", version="0.5.0", lifespan=lifespan)
app.middleware("http")(access.middleware)
app.include_router(auth.router)
app.include_router(system.router)
app.include_router(worlds.router)
app.include_router(review.router)
app.include_router(rebuild.router)
app.include_router(lore.router)
app.include_router(characters.router)
app.include_router(play.router)
for _r in (play_hero, play_fights, play_town, play_holdings):
    app.include_router(_r.router)
app.include_router(saves.router)
app.include_router(editor.router)
app.include_router(classes.router)
app.include_router(skills.router)
app.include_router(trade.router)

if (UI_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=UI_DIR / "assets"), name="assets")


@app.get("/", include_in_schema=False, response_model=None)
def index() -> FileResponse | HTMLResponse:
    page = UI_DIR / "index.html"
    if page.exists():
        # Always check for a newer page, so an update's new scripts load without a hard refresh.
        return FileResponse(page, headers={"Cache-Control": "no-cache"})
    return HTMLResponse(
        "<h1>The game UI isn't built</h1><p>Run <code>npm install</code> and <code>npm run build</code> "
        "in the <code>frontend</code> folder, or use the API at <a href='/docs'>/docs</a>.</p>",
        status_code=503,
    )
