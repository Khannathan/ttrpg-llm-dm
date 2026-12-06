"""Save slots and rewind: list, save, load, rename and delete copies of a world."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.lore import _ready
from app.api.play import _locks
from app.play import saves, session

router = APIRouter(prefix="/api/worlds/{world_id}/saves", tags=["saves"])


class SaveRequest(BaseModel):
    name: str = Field("", max_length=200)


class RenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)


def _call(fn):
    try:
        return fn()
    except saves.SaveError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("")
def list_saves(world_id: str, request: Request) -> list[dict[str, Any]]:
    return saves.list_saves(_ready(request, world_id))


@router.post("", status_code=201)
def make_save(world_id: str, body: SaveRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _call(lambda: saves.save(store, "manual", body.name))


@router.post("/{save_id}/load")
async def load(world_id: str, save_id: str, request: Request) -> dict[str, Any]:
    """Load a save (or rewind to an autosave). Returns the restored game."""
    store = _ready(request, world_id)
    lock = _locks.setdefault(world_id, asyncio.Lock())
    if lock.locked():
        raise HTTPException(409, "Wait for the DM to finish first")
    async with lock:
        entry = _call(lambda: saves.load(store, save_id))
    return {
        "loaded": entry,
        "state": session.view(store),
        "saves": saves.list_saves(store),
    }


@router.patch("/{save_id}")
def rename(
    world_id: str, save_id: str, body: RenameRequest, request: Request
) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _call(lambda: saves.rename(store, save_id, body.name))


@router.delete("/{save_id}", status_code=204)
def delete(world_id: str, save_id: str, request: Request) -> None:
    store = _ready(request, world_id)
    _call(lambda: saves.delete(store, save_id))
