"""FastAPI entry point: ``uvicorn app.main:app`` from the backend folder."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import system, worlds
from app.state import AppState

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.app = AppState.create()
    yield
    await app.state.app.llm.aclose()


app = FastAPI(title="TTRPG LLM DM", version="0.1.0", lifespan=lifespan)
app.include_router(system.router)
app.include_router(worlds.router)
