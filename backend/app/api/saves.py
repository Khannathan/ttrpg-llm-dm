"""Host backups: list them and restore one (host only; see app/play/saves.py)."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.api.lore import _ready
from app.api.play import world_busy
from app.api.worlds import _state
from app.play import saves

router = APIRouter(prefix="/api/worlds/{world_id}/backups", tags=["backups"])


@router.get("")
def list_backups(world_id: str, request: Request) -> list[dict[str, Any]]:
    return saves.list_saves(_ready(request, world_id))


@router.post("/{save_id}/restore")
async def restore(world_id: str, save_id: str, request: Request) -> dict[str, Any]:
    """Put the whole world back as it was in a backup. Every player goes back with it."""
    store = _ready(request, world_id)
    if world_busy(world_id):
        raise HTTPException(409, "Wait for the DM to finish first")
    try:
        entry = saves.restore(store, save_id)
    except saves.SaveError as exc:
        raise HTTPException(400, str(exc)) from exc
    minutes = max(1, round((time.time() - entry["created_at"]) / 60))
    account = getattr(request.state, "account", None) or {}
    _state(request).events.publish(
        world_id, "rewound", {"minutes": minutes, "name": entry["name"], "kind": entry["kind"], "by": account.get("id")}
    )
    return {"restored": entry, "backups": saves.list_saves(store)}
