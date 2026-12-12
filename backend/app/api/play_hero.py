"""The hero: abilities, rests, the deck, levels, subclasses, gear, relics and artifacts.

Routes under the same prefix as ``app.api.play``."""

from __future__ import annotations

from fastapi import APIRouter

from typing import Any, Literal
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field
from app.api.lore import _ready
from app.api.worlds import _state
from app.play import session
from app.rules.leveling import LevelUpChoice
from app.api.play import _run, _sync, dice

router = APIRouter(prefix="/api/worlds/{world_id}/play", tags=["play"])


class AbilityRequest(BaseModel):
    ability_id: str
    target_id: str | None = None
    text: str = Field("", max_length=2000)


@router.post("/ability")
async def ability(world_id: str, body: AbilityRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request,
        world_id,
        lambda: session.use_power(llm, dice, store, body.ability_id, body.target_id, body.text),
        store,
        "Using an ability",
    )


@router.post("/rest")
async def rest(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    llm = _state(request).llm

    async def go() -> dict[str, Any]:
        return await session.long_rest(llm, store)

    return await _run(request, world_id, go, store, "A long rest")


class DeckChange(BaseModel):
    action: Literal["choose", "camp", "upgrade", "remove", "salvage", "gimmick", "rider", "pick", "pass", "swap", "train", "level_upgrade"]
    card_id: str | None = None
    left_out: list[str] | None = None


@router.get("/deck")
def deck(world_id: str, request: Request) -> dict[str, Any]:
    """The playing hero's cards, and where they may change them."""
    store = _ready(request, world_id)
    try:
        return session.deck_info(store)
    except session.PlayError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/deck")
def change_deck(world_id: str, body: DeckChange, request: Request) -> dict[str, Any]:
    """Choose cards (town or camp), the free camp upgrade, or a trainer's upgrade/removal."""
    store = _ready(request, world_id)
    try:
        return session.deck_change(store, body.action, body.card_id, body.left_out)
    except session.PlayError as exc:
        raise HTTPException(400, str(exc)) from exc


class ForgeAsk(BaseModel):
    prompt: str = Field(min_length=3, max_length=300)


@router.post("/deck/forge")
async def forge_card(world_id: str, body: ForgeAsk, request: Request) -> dict[str, Any]:
    """Every 5 levels: a draft card of the hero's own, from the player's words. Ask again freely."""
    store = _ready(request, world_id)
    try:
        return await session.forge_card(store, _state(request).llm, body.prompt)
    except session.PlayError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/deck/library")
def card_library(world_id: str, request: Request) -> dict[str, Any]:
    """Every card the hero can be offered, the ones they have marked."""
    store = _ready(request, world_id)
    try:
        return session.card_library(store)
    except session.PlayError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/deck/forge/keep")
def keep_forged(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    try:
        return session.keep_forged(store)
    except session.PlayError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/short-rest")
async def short_rest(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.short_rest(store, dice)

    return await _run(request, world_id, go, store, "A short rest")


@router.get("/relics")
def relics(world_id: str, request: Request) -> dict[str, Any]:
    """The hero's relics and the world's."""
    store = _ready(request, world_id)
    return _sync(lambda: session.relics_view(store))


class RelicBody(BaseModel):
    relic_id: str = ""
    on: bool = True
    power: str = ""
    target: str = ""


@router.post("/relics/seek")
async def relic_seek(world_id: str, body: RelicBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.relic_seek(store, body.relic_id)

    return await _run(request, world_id, go, store)


@router.post("/relics/guardian")
async def relic_guardian(world_id: str, body: RelicBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.relic_guardian(llm, dice, store, body.relic_id), store, "Before the guardian")


@router.post("/relics/wear")
def relic_wear(world_id: str, body: RelicBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.relic_wear(store, body.relic_id, body.on))


@router.post("/relics/use")
async def relic_use(world_id: str, body: RelicBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.relic_use(store, body.power, body.target)

    return await _run(request, world_id, go, store)


@router.get("/artifacts")
def artifacts(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.artifacts_view(store))


class ArtifactBody(BaseModel):
    action: Literal["design", "tier", "evolve"]
    item_id: str = ""
    index: int = Field(0, ge=0, le=2)
    name: str = Field("", max_length=40)
    slot: str = ""
    description: str = Field("", max_length=300)


@router.post("/artifacts")
async def artifact_action(world_id: str, body: ArtifactBody, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(
        request, world_id,
        lambda: session.artifact_action(llm, store, body.action, body.item_id, body.index, body.name, body.slot, body.description),
        store,
    )  # fmt: skip


@router.get("/level-up")
def level_preview(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.level_preview(store))


@router.post("/level-up")
async def level_up(world_id: str, body: LevelUpChoice, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.level_up(store, body, dice)

    return await _run(request, world_id, go, store, "Before leveling up")


class SubclassDraftRequest(BaseModel):
    concept: str = Field("", max_length=400)


class SubclassRequest(BaseModel):
    subclass_id: str | None = None
    form: dict[str, Any] | None = None


@router.get("/subclass")
def subclass_options(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.subclass_options(store))


@router.post("/subclass/draft")
async def subclass_draft(world_id: str, body: SubclassDraftRequest, request: Request) -> dict[str, Any]:
    """The DM drafts a subclass from the player's idea, for them to change. Nothing is saved."""
    store = _ready(request, world_id)
    llm = _state(request).llm

    async def go() -> dict[str, Any]:
        return await session.subclass_draft(llm, store, body.concept)

    return await _run(request, world_id, go)


@router.post("/subclass")
async def choose_subclass(world_id: str, body: SubclassRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.choose_subclass(store, body.subclass_id, body.form)

    return await _run(request, world_id, go, store, "Before choosing a subclass")


# ---- gear and shops ----------------------------------------------------------------


class EquipRequest(BaseModel):
    item_id: str
    equip: bool = True
    # "offhand": a light weapon in the off hand; ring1/ring2/earring1/earring2: which of a pair
    slot: Literal["offhand", "ring1", "ring2", "earring1", "earring2"] | None = None


class ItemRequest(BaseModel):
    item_id: str


@router.post("/equip")
def equip(world_id: str, body: EquipRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.equip(store, body.item_id, body.equip, body.slot))


@router.post("/use")
async def use(world_id: str, body: ItemRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request,
        world_id, lambda: session.use_item(llm, dice, store, body.item_id)
    )


class SalvageRequest(BaseModel):
    item_id: str
    into: Literal["gold", "materials"] = "gold"


@router.post("/learn")
def learn(world_id: str, body: ItemRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.learn_scroll(store, body.item_id))


@router.post("/salvage")
def salvage(world_id: str, body: SalvageRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.salvage_item(store, body.item_id, body.into))


@router.post("/drop")
def drop(world_id: str, body: ItemRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.drop_item(store, body.item_id))
