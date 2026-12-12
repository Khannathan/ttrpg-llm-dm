"""Fights outside the story: grind spots, bosses, wells, mythic beasts, away grinding, orders.

Routes under the same prefix as ``app.api.play``."""

from __future__ import annotations

from fastapi import APIRouter

from typing import Any, Literal
from fastapi import HTTPException, Request
from pydantic import BaseModel
from app.api.lore import _ready
from app.api.worlds import _state
from app.play import session
from app.storage.world_store import ADVENTURE
from app.api.play import _run, _sync, dice

router = APIRouter(prefix="/api/worlds/{world_id}/play", tags=["play"])


@router.get("/grind")
def grind(world_id: str, request: Request) -> dict[str, Any]:
    """The grind spot here, the run there, and the spots the party has seen."""
    store = _ready(request, world_id)
    return _sync(lambda: session.grind_view(store))


@router.post("/grind/fight")
async def grind_fight(world_id: str, request: Request) -> dict[str, Any]:
    """The next fight at this grind spot. No DM call: runs are chained."""
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.grind_fight(llm, dice, store), store)


@router.post("/boss/fight")
async def boss_fight(world_id: str, request: Request) -> dict[str, Any]:
    """Challenge the great foe whose lair the party stands in."""
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.boss_fight(llm, dice, store), store, "Before the boss")


@router.post("/raid/defend")
async def raid_defend(world_id: str, request: Request) -> dict[str, Any]:
    """Stand against the raid announced on the town the party is in."""
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.raid_defend(llm, dice, store), store, "Before the raid")


@router.post("/mounts/mythic")
async def mythic_fight(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.mythic_fight(llm, dice, store), store, "Before the mythic beast")


@router.post("/grind/well")
async def grind_well(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.grind_well(store, dice)

    return await _run(request, world_id, go, store)


@router.post("/away")
def away_start(world_id: str, request: Request) -> dict[str, Any]:
    """Leave the party grinding this spot once every player has gone."""
    from app.play import away

    store = _ready(request, world_id)
    app = _state(request)
    try:
        away.start(store, ADVENTURE.get())
    except (away.AwayError, session.PlayError) as exc:
        raise HTTPException(400, str(exc)) from exc
    if app.ticker is not None:
        app.ticker.background.add(world_id)
    return session.view(store)


@router.delete("/away")
def away_stop(world_id: str, request: Request) -> dict[str, Any]:
    from app.play import away

    store = _ready(request, world_id)
    away.stop(store, ADVENTURE.get())
    return session.view(store)


@router.post("/away/seen")
def away_seen(world_id: str, request: Request) -> dict[str, Any]:
    """The player has read the "While you were away" report."""
    from app.play import away

    store = _ready(request, world_id)
    away.seen(store)
    return session.view(store)


class OrderRequest(BaseModel):
    ally_id: str
    order: Literal["free", "focus", "hold"]
    target_id: str | None = None


@router.post("/combat/order")
def combat_order(world_id: str, body: OrderRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.combat_order(store, body.ally_id, body.order, body.target_id))
