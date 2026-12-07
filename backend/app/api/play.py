"""Playing: talk to the DM, roll checks, fight, travel and rest."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.access import current_account
from app.api.characters import may_own
from app.play import adventures
from app.storage.world_store import ADVENTURE
from app.api.lore import _ready
from app.api.worlds import _state
from app.llm.client import LLMError
from app.llm.structured import STREAM_SINK
from app.play import saves, session
from app.play import world as wld
from app.rules.dice import Dice
from app.rules.leveling import LevelUpChoice

router = APIRouter(prefix="/api/worlds/{world_id}/play", tags=["play"])
dice = Dice()
_locks: dict[str, asyncio.Lock] = {}
# The narration the DM is writing right now, per world, for the UI to show as it arrives.
_live: dict[str, str] = {}


class StartRequest(BaseModel):
    character_id: str
    restart: bool = False
    difficulty: Literal["story", "normal", "hard"] = "normal"
    permadeath: bool = False


class ActRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class CombatRequest(BaseModel):
    action: Literal["attack", "dodge", "flee", "ability", "charge"]
    target_id: str | None = None
    ability_id: str | None = None


class AbilityRequest(BaseModel):
    ability_id: str
    target_id: str | None = None
    text: str = Field("", max_length=2000)


class TravelRequest(BaseModel):
    hex: tuple[int, int]


MAX_WAITING = 8  # actions queued for one world before more are turned away
_waiting: dict[str, int] = {}


async def _run(request: Request, world_id: str, coro_fn, store=None, before: str = "") -> dict[str, Any]:
    """One DM call per world at a time. Anyone else who acts meanwhile waits their turn.

    Everyone looking at the world hears who the DM is writing for, sees the narration as
    it arrives, and is told to reload when it's done. With ``before``, the world is
    autosaved first so the host can rewind to this moment.
    """
    hub = _state(request).events
    account = current_account(request)
    who = account["name"] if account else ""
    hero = ADVENTURE.get()
    lock = _locks.setdefault(world_id, asyncio.Lock())
    if _waiting.get(world_id, 0) >= MAX_WAITING:
        raise HTTPException(409, "Too many actions are waiting for the DM. Try again in a moment.")
    _waiting[world_id] = _waiting.get(world_id, 0) + 1
    if lock.locked():
        hub.publish(world_id, "queue", {"waiting": _waiting[world_id], "who": who})
    counted = True
    try:
        async with lock:
            _waiting[world_id] -= 1
            counted = False
            if before and store is not None:
                saves.autosave(store, before)
            _live[world_id] = ""
            hub.publish(world_id, "busy", {"who": who, "hero": hero, "label": before, "waiting": _waiting[world_id]})

            def sink(text: str) -> None:
                _live[world_id] = text
                hub.publish(world_id, "live", {"who": who, "hero": ADVENTURE.get(), "text": text})

            token = STREAM_SINK.set(sink)
            try:
                return await coro_fn()
            except session.PlayError as exc:
                raise HTTPException(400, str(exc)) from exc
            except LLMError as exc:
                raise HTTPException(502, f"The DM couldn't answer: {exc}") from exc
            finally:
                STREAM_SINK.reset(token)
                _live.pop(world_id, None)
                hub.publish(world_id, "idle", {"who": who, "waiting": _waiting.get(world_id, 0)})
    finally:
        if counted:  # gave up while waiting (the browser went away)
            _waiting[world_id] -= 1
        if _waiting.get(world_id) == 0:
            _waiting.pop(world_id, None)


@router.get("/live")
def live(world_id: str, request: Request, after: int = 0) -> dict[str, Any]:
    """What the DM has written so far in the answer it's working on, and with ``after``,
    the messages the game has already settled (a roll, combat blows) while it writes."""
    lock = _locks.get(world_id)
    writing = bool(lock and lock.locked())
    messages = []
    if after and writing:
        messages = _ready(request, world_id).list_messages(after_id=after, limit=100)
    return {"writing": writing, "text": _live.get(world_id, ""), "messages": messages}


def _clip(text: str, n: int = 70) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


@router.get("")
def get_play(world_id: str, request: Request, after: int = 0) -> dict[str, Any]:
    store = _ready(request, world_id)
    return session.view(store, after_id=after)


def _take_up(request: Request, store, character_id: str) -> dict[str, Any]:
    """Make this hero the one this player is playing, and this request about their adventure."""
    character = store.get_character(character_id)
    if not character:
        raise HTTPException(404, "No such character")
    if not may_own(request, character):
        raise HTTPException(403, "That hero belongs to another player")
    account = current_account(request)
    if account:
        adventures.set_active(store, account["id"], character_id)
    ADVENTURE.set(character_id)
    request.state.hero_id = character_id
    return character


class SwitchRequest(BaseModel):
    character_id: str


def _alone(request: Request, world_id: str) -> bool:
    """Is this player the only one in the world right now? (Only then may they skip time.)"""
    app = _state(request)
    me = (current_account(request) or {}).get("id")
    here = set(app.events.watching(world_id))
    for account in app.accounts.online(app.events.connected()):
        if account["role"] == "host" or app.accounts.is_member(account["id"], world_id):
            here.add(account["id"])
    return not (here - {me})


@router.post("/switch")
def switch(world_id: str, body: SwitchRequest, request: Request) -> dict[str, Any]:
    """Play another of your heroes: their own adventure, where they left it."""
    store = _ready(request, world_id)
    _take_up(request, store, body.character_id)
    return session.view(store)


@router.post("/start")
async def start(world_id: str, body: StartRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    character = _take_up(request, store, body.character_id)
    if character.get("owner") != "player":
        raise HTTPException(400, "Pick one of your heroes")
    if body.restart:
        saves.autosave(store, "Before starting over")
    return await _run(request,
        world_id, lambda: session.start(
            llm,
            store,
            body.character_id,
            restart=body.restart,
            difficulty=body.difficulty,
            permadeath=body.permadeath,
        )
    )


@router.post("/act")
async def act(world_id: str, body: ActRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request,
        world_id,
        lambda: session.act(llm, dice, store, body.text),
        store,
        f"“{_clip(body.text)}”",
    )


@router.post("/roll")
async def roll(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request,
        world_id, lambda: session.roll_check(llm, dice, store), store, "A roll"
    )


@router.post("/combat")
async def combat(
    world_id: str, body: CombatRequest, request: Request
) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request,
        world_id,
        lambda: session.combat_action(
            llm, dice, store, body.action, body.target_id, body.ability_id
        ),
    )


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


@router.get("/route")
def route(world_id: str, col: int, row: int, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    try:
        return session.route_preview(store, [col, row])
    except session.PlayError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/travel")
async def travel(
    world_id: str, body: TravelRequest, request: Request
) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request,
        world_id,
        lambda: session.travel(llm, dice, store, list(body.hex)),
        store,
        "A journey",
    )


@router.post("/rest")
async def rest(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    llm = _state(request).llm

    async def go() -> dict[str, Any]:
        return await session.long_rest(llm, store)

    return await _run(request, world_id, go, store, "A long rest")


@router.post("/short-rest")
async def short_rest(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)

    async def go() -> dict[str, Any]:
        return session.short_rest(store, dice)

    return await _run(request, world_id, go, store, "A short rest")


class PassTimeRequest(BaseModel):
    days: int = Field(ge=1, le=14)


@router.post("/pass-time")
async def pass_time(world_id: str, body: PassTimeRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm

    alone = _alone(request, world_id)

    async def go() -> dict[str, Any]:
        return await session.pass_time(llm, store, body.days, alone=alone)

    return await _run(request, world_id, go, store, f"Passing {body.days} days")


@router.get("/world")
def world_news(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: wld.overview(store))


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


class ItemRequest(BaseModel):
    item_id: str


class TradeRequest(BaseModel):
    item_id: str
    qty: int = Field(1, ge=1, le=99)


def _sync(fn):
    try:
        return fn()
    except session.PlayError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/equip")
def equip(world_id: str, body: EquipRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.equip(store, body.item_id, body.equip))


@router.post("/use")
async def use(world_id: str, body: ItemRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request,
        world_id, lambda: session.use_item(llm, dice, store, body.item_id)
    )


@router.post("/drop")
def drop(world_id: str, body: ItemRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.drop_item(store, body.item_id))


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


class MarkerRequest(BaseModel):
    place_id: str | None = None


@router.post("/quests/{quest_id}/marker")
def quest_marker(world_id: str, quest_id: str, body: MarkerRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.quest_marker(store, quest_id, body.place_id))


class OrderRequest(BaseModel):
    ally_id: str
    order: Literal["free", "focus", "hold"]
    target_id: str | None = None


@router.post("/combat/order")
def combat_order(world_id: str, body: OrderRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _sync(lambda: session.combat_order(store, body.ally_id, body.order, body.target_id))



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
