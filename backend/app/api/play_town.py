"""Towns: pets, renown, squires, mounts, shops, companions, standing, quests and the notice board.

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


@router.get("/pets")
def pets(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.pets_view(store))


class PetBody(BaseModel):
    animal: str = ""
    sale_id: str = ""
    pet_id: str = ""
    action: Literal["activate", "rest", "release", "rename"] = "activate"
    name: str = ""


@router.post("/pets/tame")
async def pet_tame(world_id: str, body: PetBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.pet_tame(store, dice, body.animal)

    return await _run(request, world_id, go, store)


@router.post("/pets/buy")
async def pet_buy(world_id: str, body: PetBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.pet_buy(store, body.sale_id)

    return await _run(request, world_id, go, store)


@router.post("/pets/manage")
def pet_manage(world_id: str, body: PetBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.pet_manage(store, body.pet_id, body.action, body.name))


@router.get("/renown")
def renown(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.renown_view(store))


class RenownBody(BaseModel):
    buff: Literal["spoils", "bargain", "trade", "valor"]


@router.post("/renown")
def renown_buy(world_id: str, body: RenownBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.renown_buy(store, body.buff))


class SquireBody(BaseModel):
    action: Literal["hire", "dismiss", "give", "take", "sell", "rations"]
    item_id: str = ""
    qty: int = 0


@router.post("/squire")
def squire_action(world_id: str, body: SquireBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.squire_action(store, body.action, body.item_id, body.qty))


@router.post("/squire/promote")
async def squire_promote(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.squire_promote(llm, store))


@router.get("/mounts")
def mounts(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.mounts_view(store))


class MountBody(BaseModel):
    action: Literal["ride", "dismount", "stable", "buy", "sell", "horn"]
    mount_id: str = ""


@router.post("/mounts")
async def mount_action(world_id: str, body: MountBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.mount_action(store, body.action, body.mount_id)

    return await _run(request, world_id, go, store)


class TradeRequest(BaseModel):
    item_id: str
    qty: int = Field(1, ge=1, le=99)


@router.get("/shop")
def shop(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.shop_view(store))


@router.post("/shop/buy")
def buy(world_id: str, body: TradeRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.shop_trade(store, "buy", body.item_id, body.qty))


@router.post("/shop/sell")
def sell(world_id: str, body: TradeRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.shop_trade(store, "sell", body.item_id, body.qty))


@router.post("/shop/specials")
async def specials(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.shop_specials(llm, store))


# ---- companions -----------------------------------------------------------------------


class PartRequest(BaseModel):
    companion_id: str | None = Field(
        None, description="Leave out to turn down the candidate"
    )


@router.post("/companion/find")
async def find_companion(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.find_companion(llm, store))


@router.post("/companion/recruit")
def recruit(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.recruit(store))


@router.post("/companion/part")
def part(world_id: str, body: PartRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.part_ways(store, body.companion_id))


class BenchBody(BaseModel):
    companion_id: str
    on: bool = True


@router.post("/companion/bench")
def bench(world_id: str, body: BenchBody, request: Request) -> dict[str, Any]:
    """Leave a companion at camp, or call them back (rework stage 14)."""
    store = _ready(request, world_id)
    return _sync(lambda: session.bench(store, body.companion_id, body.on))


@router.get("/standing")
def standing(world_id: str, request: Request) -> list[dict[str, Any]]:
    store = _ready(request, world_id)
    return _sync(lambda: session.standings(store))


class QuestRequest(BaseModel):
    action: Literal["accept", "decline", "abandon"]


@router.post("/quests/{quest_id}")
def quest(world_id: str, quest_id: str, body: QuestRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.quest_action(store, quest_id, body.action))


@router.get("/board")
def notice_board(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.notice_board(store))


@router.post("/board/{job_id}")
def take_job(world_id: str, job_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.take_job(store, job_id))


class MarkerRequest(BaseModel):
    place_id: str | None = None


@router.post("/quests/{quest_id}/marker")
def quest_marker(world_id: str, quest_id: str, body: MarkerRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.quest_marker(store, quest_id, body.place_id))


@router.post("/shop/haggle")
def haggle(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.shop_haggle(store, dice))


class FineRequest(BaseModel):
    entity_id: str


@router.post("/standing/fine")
def fine(world_id: str, body: FineRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.pay_fine(store, body.entity_id))
