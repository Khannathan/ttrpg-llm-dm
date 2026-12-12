"""Holdings: manpower, building, guilds, armies and ships.

Routes under the same prefix as ``app.api.play``."""

from __future__ import annotations

from fastapi import APIRouter

from typing import Any, Literal
from fastapi import Request
from pydantic import BaseModel, Field
from app.api.lore import _ready
from app.api.worlds import _state
from app.play import session
from app.api.play import _run, _sync, dice

router = APIRouter(prefix="/api/worlds/{world_id}/play", tags=["play"])


@router.get("/manpower")
def manpower(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.manpower_view(store))


class ManpowerBody(BaseModel):
    action: Literal["recruit", "mercs", "free", "assign", "dismiss", "dismiss_mercs", "collect"]
    n: int = Field(0, ge=0, le=10000)
    job: str = ""


@router.post("/manpower")
def manpower_action(world_id: str, body: ManpowerBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.manpower_action(store, body.action, body.n, body.job))


class ConvinceBody(BaseModel):
    npc_id: str


@router.post("/manpower/convince")
def manpower_convince(world_id: str, body: ConvinceBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.manpower_convince(store, dice, body.npc_id))


@router.get("/building")
def building(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.building_view(store))


class BuildingBody(BaseModel):
    action: Literal["found", "plot", "build", "upgrade", "stock", "unstock", "price", "collect"]
    kind: str = ""
    building_id: str = ""
    name: str = Field("", max_length=40)
    item_id: str = ""
    markup: float = Field(1.0, ge=0.5, le=2.0)


@router.post("/building")
async def building_action(world_id: str, body: BuildingBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.building_action(
            store, body.action, body.kind, body.building_id, body.name, body.item_id, body.markup
        )

    return await _run(request, world_id, go, store)


@router.get("/guild")
def guild(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.guild_view(store))


class GuildBody(BaseModel):
    action: Literal[
        "found", "join", "leave", "invite", "rank", "deposit", "withdraw", "vault_in", "vault_out",
        "donate", "quest", "buff", "charter", "tax",
    ]
    name: str = Field("", max_length=40)
    target: str = ""
    n: int = Field(0, ge=0, le=10_000_000)
    rank: str = ""


@router.post("/guild")
async def guild_action(world_id: str, body: GuildBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.guild_action(store, body.action, body.name, body.target, body.n, body.rank)

    return await _run(request, world_id, go, store)


@router.get("/army")
def army(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.army_view(store))


@router.post("/army/attack")
async def army_attack(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.army_attack(llm, store))


@router.get("/ships")
def ships(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.ships_view(store))


class ShipBody(BaseModel):
    action: Literal["buy", "sell", "choose", "repair", "order", "sail", "ashore"]
    ship_id: str = ""
    kind: str = ""
    name: str = Field("", max_length=40)


@router.post("/ships")
async def ship_action(world_id: str, body: ShipBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.ship_action(store, body.action, body.ship_id, body.kind, body.name)

    return await _run(request, world_id, go, store)


class BoardBody(BaseModel):
    target_id: str


@router.post("/naval/board")
async def naval_board(world_id: str, body: BoardBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.naval_board(llm, dice, store, body.target_id))
