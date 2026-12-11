"""Rebuilding a world, keeping the parts the player picks (see app/worldgen/rebuild.py)."""

from __future__ import annotations

import time
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.worlds import _open, _start_generation, _state
from app.worldgen import rebuild as rb
from app.worldgen.settings import WorldSettings

router = APIRouter(prefix="/api", tags=["rebuild"])


class PartChoice(BaseModel):
    mode: Literal["keep", "remake", "pick"] = "remake"
    keep: list[int] = Field(default_factory=list, description="With pick: the entries kept, by index")
    instructions: str = Field("", max_length=2000)


class RebuildRequest(BaseModel):
    settings: WorldSettings
    parts: dict[str, PartChoice] = Field(default_factory=dict)


def _ready(request: Request, world_id: str):
    store = _open(request, world_id)
    if _state(request).jobs.active_for(world_id):
        raise HTTPException(409, "The model is still working on this world")
    if store.get_meta("status") not in ("ready", "failed"):
        raise HTTPException(409, "Only a finished world, or one whose creation failed, can be rebuilt")
    return store


@router.get("/worlds/{world_id}/rebuild")
def rebuild_options(world_id: str, request: Request) -> dict[str, Any]:
    """What the Rebuild page offers: the world's settings and every part, with its entries."""
    return rb.options(_ready(request, world_id))


@router.post("/worlds/{world_id}/rebuild", status_code=202)
async def rebuild_world(world_id: str, body: RebuildRequest, request: Request) -> dict[str, Any]:
    """Make a new world from this one: what's kept is copied, the rest is made again. The old
    world is left as it is."""
    old = _ready(request, world_id)
    choices = {k: rb.Choice(c.mode, list(c.keep), c.instructions) for k, c in body.parts.items()}
    unknown = {k for k in choices if k not in rb.BY_KEY and not k.startswith(rb.CONTINENT)}
    if unknown:
        raise HTTPException(422, f"Unknown parts: {', '.join(sorted(unknown))}")
    name = rb.options(old)["name"] or body.settings.prompt[:40]
    new_id, new = _state(request).worlds.create(name[:24] or "world")
    try:
        notes = rb.seed_world(old, new, body.settings, choices)
    except rb.RebuildError as exc:
        _state(request).worlds.delete(new_id)
        raise HTTPException(422, str(exc)) from exc
    new.set_meta("name_hint", f"{name} (rebuilt)"[:80])
    new.set_meta("created_at", time.time())
    job = _start_generation(request, new_id, new, body.settings)
    return {"world_id": new_id, "job_id": job.id, "notes": notes}
