"""Playing: talk to the DM, roll checks, fight, travel and rest."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.access import current_account
from app.api.characters import may_own
from app.api.lore import _ready
from app.api.worlds import _state
from app.llm.client import LLMError
from app.llm.structured import STREAM_SINK
from app.play import adventures, parties, saves, session
from app.play import world as wld
from app.rules.dice import Dice
from app.rules.leveling import LevelUpChoice
from app.storage.world_store import ADVENTURE

router = APIRouter(prefix="/api/worlds/{world_id}/play", tags=["play"])
dice = Dice()
_locks: dict[str, asyncio.Lock] = {}
# The narration the DM is writing right now, per adventure, for the UI to show as it arrives.
_live: dict[str, str] = {}


class StartRequest(BaseModel):
    character_id: str
    restart: bool = False
    difficulty: Literal["story", "normal", "hard"] = "normal"
    permadeath: bool = False


class ActRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class AbilityRequest(BaseModel):
    ability_id: str
    target_id: str | None = None
    text: str = Field("", max_length=2000)


class TravelRequest(BaseModel):
    hex: tuple[int, int]


MAX_WAITING = 8  # actions queued for one adventure before more are turned away
_waiting: dict[str, int] = {}


def _key(world_id: str, adventure: str | None = None) -> str:
    """Turns are one at a time per adventure (a hero's own, or a party's); different
    adventures in a world take turns at the model side by side."""
    return f"{world_id}:{ADVENTURE.get() if adventure is None else adventure}"


def world_busy(world_id: str) -> bool:
    """Is any adventure in this world waiting on the DM right now?"""
    prefix = f"{world_id}:"
    return any(k.startswith(prefix) and lock.locked() for k, lock in _locks.items())


async def _run(request: Request, world_id: str, coro_fn, store=None, before: str = "") -> dict[str, Any]:
    account = current_account(request)
    result = await _run_as(_state(request).events, world_id, account["name"] if account else "", coro_fn, store, before)
    return await _fight_upkeep(_state(request), world_id, _ready(request, world_id), result)


async def _run_as(hub, world_id: str, who: str, coro_fn, store=None, before: str = "") -> dict[str, Any]:
    """One DM call per adventure at a time. Anyone else in it who acts meanwhile waits.

    Everyone looking at the world hears who the DM is writing for, sees the narration as
    it arrives, and is told to reload when it's done. With ``before``, the world is
    autosaved first so the host can rewind to this moment.
    """
    hero = ADVENTURE.get()
    key = _key(world_id)
    lock = _locks.setdefault(key, asyncio.Lock())
    if _waiting.get(key, 0) >= MAX_WAITING:
        raise HTTPException(409, "Too many actions are waiting for the DM. Try again in a moment.")
    _waiting[key] = _waiting.get(key, 0) + 1
    if lock.locked():
        hub.publish(world_id, "queue", {"waiting": _waiting[key], "who": who, "hero": hero})
    counted = True
    try:
        async with lock:
            _waiting[key] -= 1
            counted = False
            if before and store is not None:
                saves.autosave(store, before)
            _live[key] = ""
            hub.publish(world_id, "busy", {"who": who, "hero": hero, "label": before, "waiting": _waiting[key]})

            def sink(text: str) -> None:
                _live[key] = text
                hub.publish(world_id, "live", {"who": who, "hero": hero, "text": text})

            token = STREAM_SINK.set(sink)
            try:
                return await coro_fn()
            except session.PlayError as exc:
                raise HTTPException(400, str(exc)) from exc
            except parties.PartyError as exc:
                raise HTTPException(400, str(exc)) from exc
            except LLMError as exc:
                raise HTTPException(502, f"The DM couldn't answer: {exc}") from exc
            finally:
                STREAM_SINK.reset(token)
                _live.pop(key, None)
                hub.publish(world_id, "idle", {"who": who, "hero": hero, "waiting": _waiting.get(key, 0)})
    finally:
        if counted:  # gave up while waiting (the browser went away)
            _waiting[key] -= 1
        if _waiting.get(key) == 0:
            _waiting.pop(key, None)


@router.get("/live")
def live(world_id: str, request: Request, after: int = 0) -> dict[str, Any]:
    """What the DM has written so far in the answer it's working on, and with ``after``,
    the messages the game has already settled (a roll, combat blows) while it writes."""
    key = _key(world_id)
    lock = _locks.get(key)
    writing = bool(lock and lock.locked())
    messages = []
    if after and writing:
        messages = _ready(request, world_id).list_messages(after_id=after, limit=100)
    return {"writing": writing, "text": _live.get(key, ""), "messages": messages}


def _clip(text: str, n: int = 70) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


@router.get("")
def get_play(world_id: str, request: Request, after: int = 0) -> dict[str, Any]:
    store = _ready(request, world_id)
    if (store.get_meta("play") or {}).get("loot"):
        session.settle_loot(store, set(_online_players(request, store, ADVENTURE.get())), dice)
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
    adventures.act_as(store, character_id)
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


# ---- the group action window ------------------------------------------------------
# In a party with more than one player online, each player's action waits for the others
# (or for the window to close), and the DM answers them all in one scene.

_gathering: dict[str, dict[str, Any]] = {}  # adventure key -> {deadline, actions, ...}


def _online(request: Request) -> set[str]:
    return _online_app(_state(request))


def _online_app(app) -> set[str]:
    return {a["id"] for a in app.accounts.online(app.events.connected())}


def _online_players(request: Request, store, adventure: str) -> list[str]:
    return _present(_state(request), store, adventure)


def _present(app, store, adventure: str) -> list[str]:
    """Players' heroes in this adventure whose player is here right now."""
    online = _online_app(app)
    host = app.accounts.host()["id"]
    out = []
    for hero_id in parties.players(store, adventure):
        hero = store.get_character(hero_id) or {}
        account = hero.get("account_id") or host
        # Online, and playing this hero right now (not another of theirs elsewhere).
        if account in online and adventures.active_hero(store, account) == hero_id:
            out.append(hero_id)
    return out


def gathering(world_id: str, adventure: str) -> dict[str, Any] | None:
    g = _gathering.get(_key(world_id, adventure))
    if not g:
        return None
    return {
        "deadline": g["deadline"],
        "actions": [{"hero": h, "name": a["name"], "text": a["text"]} for h, a in g["actions"].items()],
        "waiting_for": g["waiting_for"],
    }


def _publish_gathering(hub, world_id: str, adventure: str) -> None:
    hub.publish(world_id, "gather", {"hero": adventure, "gathering": gathering(world_id, adventure)})


async def _flush(world_id: str, adventure: str) -> dict[str, Any] | None:
    """Send everything gathered so far to the DM as one turn."""
    key = _key(world_id, adventure)
    g = _gathering.pop(key, None)
    if not g:
        return None
    if g.get("timer") and g["timer"] is not asyncio.current_task():
        g["timer"].cancel()
    group = [{"hero": h, **a} for h, a in g["actions"].items()]
    store, llm, hub = g["store"], g["llm"], g["hub"]
    hub.publish(world_id, "gather", {"hero": adventure, "gathering": None})
    from app.storage.world_store import HERO

    ADVENTURE.set(adventure)
    HERO.set(group[0]["hero"])
    label = "“" + _clip(" / ".join(f"{a['name']}: {a['text']}" for a in group)) + "”"
    result = await _run_as(
        hub,
        world_id,
        ", ".join(a["name"] for a in group),
        lambda: session.act(llm, dice, store, group[0]["text"], group=group),
        store,
        label,
    )
    return await _fight_upkeep(g["app"], world_id, store, result)


async def _flush_later(world_id: str, adventure: str, delay: float) -> None:
    await asyncio.sleep(delay)
    try:
        await _flush(world_id, adventure)
    except HTTPException:  # nobody is waiting on this answer; the log shows what happened
        pass
    except Exception:
        import logging

        logging.getLogger(__name__).exception("A party turn failed")


@router.post("/act")
async def act(world_id: str, body: ActRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    adventure = ADVENTURE.get()
    hero_id = getattr(request.state, "hero_id", "") or adventure
    online = _online_players(request, store, adventure)
    key = _key(world_id, adventure)
    if len(online) < 2 and key not in _gathering:
        return await _run(request,
            world_id,
            lambda: session.act(llm, dice, store, body.text),
            store,
            f"“{_clip(body.text)}”",
        )
    play = store.get_meta("play") or {}
    if play.get("mode") == "combat":
        raise HTTPException(400, session.fight_busy(play))
    hero = store.get_character(hero_id) or {}
    hub = _state(request).events
    g = _gathering.get(key)
    if g is None:
        window = _state(request).settings.get().server.action_window_s
        g = _gathering[key] = {
            "deadline": time.time() + window,
            "actions": {},
            "store": store,
            "llm": llm,
            "hub": hub,
            "app": _state(request),
            "waiting_for": [],
        }
        g["timer"] = asyncio.create_task(_flush_later(world_id, adventure, window))
    g["actions"][hero_id] = {"name": hero.get("name", "Someone"), "text": body.text.strip()}
    g["waiting_for"] = [
        (store.get_character(h) or {}).get("name", "")
        for h in online
        if h not in g["actions"]
    ]
    if not g["waiting_for"]:  # everyone here has spoken: no need to wait
        result = await _flush(world_id, adventure)
        return result or session.view(store)
    _publish_gathering(hub, world_id, adventure)
    return {**session.view(store), "gathering": gathering(world_id, adventure)}


@router.post("/act/now")
async def act_now(world_id: str, request: Request) -> dict[str, Any]:
    """Don't wait for the rest of the party: send what's been said so far."""
    store = _ready(request, world_id)
    result = await _flush(world_id, ADVENTURE.get())
    return result or session.view(store)


@router.delete("/act")
def take_back(world_id: str, request: Request) -> dict[str, Any]:
    """Take back your action before the DM answers."""
    store = _ready(request, world_id)
    adventure = ADVENTURE.get()
    g = _gathering.get(_key(world_id, adventure))
    hero_id = getattr(request.state, "hero_id", "")
    if g and hero_id in g["actions"]:
        g["actions"].pop(hero_id)
        if not g["actions"]:
            g["timer"].cancel()
            _gathering.pop(_key(world_id, adventure), None)
        _publish_gathering(_state(request).events, world_id, adventure)
    return {**session.view(store), "gathering": gathering(world_id, adventure)}


# ---- parties, table talk, who else is out there --------------------------------------


class ChatRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class InviteRequest(BaseModel):
    character_id: str


def _party_call(fn) -> Any:
    try:
        return fn()
    except (parties.PartyError, session.PlayError) as exc:
        raise HTTPException(400, str(exc)) from exc


def _me(request: Request) -> str:
    hero = getattr(request.state, "hero_id", "")
    if not hero:
        raise HTTPException(400, "Pick a hero first")
    return hero


def _may_lead(request: Request, store) -> None:
    """In a party, the leader picks where it goes (anyone may, while the leader is away)."""
    adventure = ADVENTURE.get()
    hero = getattr(request.state, "hero_id", "") or adventure
    if hero == adventure or adventure not in parties.players(store, adventure)[:1]:
        return
    if adventure in _online_players(request, store, adventure):
        leader = store.get_character(adventure) or {}
        raise HTTPException(403, f"{leader.get('name', 'Your leader')} leads the party and chooses where it goes")


@router.get("/party")
def party(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    hero = getattr(request.state, "hero_id", "")
    if not hero:
        return {"id": None, "members": [], "here": [], "invite": None, "room": parties.MAX_SIZE}
    roster = parties.roster(store, hero, _online(request), _state(request).accounts.host()["id"])
    return {**roster, "gathering": gathering(world_id, ADVENTURE.get())}


@router.post("/party/invite")
def party_invite(world_id: str, body: InviteRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    me = _me(request)
    _party_call(lambda: parties.invite(store, me, body.character_id))
    them = store.get_character(body.character_id) or {}
    _state(request).events.publish(
        world_id, "party", {"invited": body.character_id, "by": (store.get_character(me) or {}).get("name", ""), "to": them.get("name", "")}
    )
    return party(world_id, request)


@router.post("/party/accept")
def party_accept(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    me = _me(request)
    if world_busy(world_id):
        raise HTTPException(409, "Wait for the DM to finish first")
    _party_call(lambda: parties.accept(store, me))
    adventures.act_as(store, me)
    _state(request).events.publish(world_id, "party", {"joined": me})
    return session.view(store)


@router.post("/party/decline")
def party_decline(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    parties.decline(store, _me(request))
    return party(world_id, request)


@router.post("/party/leave")
def party_leave(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    me = _me(request)
    if world_busy(world_id):
        raise HTTPException(409, "Wait for the DM to finish first")
    _party_call(lambda: parties.leave(store, me))
    adventures.act_as(store, me)
    _state(request).events.publish(world_id, "party", {"left": me})
    return session.view(store)


@router.post("/chat")
def chat(world_id: str, body: ChatRequest, request: Request) -> dict[str, Any]:
    """Table talk: a word to the party that the DM doesn't act on (it does hear it)."""
    store = _ready(request, world_id)
    me = store.get_character(_me(request)) or {}
    play = store.get_meta("play") or {}
    if not play:
        raise HTTPException(400, "Start an adventure first")
    message = store.add_message("chat", body.text.strip(), {"hero": me.get("id"), "name": me.get("name", "")}, play.get("turn", 0))
    return {"message": message}


@router.get("/others")
def others(world_id: str, request: Request) -> list[dict[str, Any]]:
    """Every hero out in the world, where they stand, for the map."""
    store = _ready(request, world_id)
    me = getattr(request.state, "hero_id", "")
    return [
        o for o in parties.everyone(store, _online(request), _state(request).accounts.host()["id"])
        if o["id"] != me
    ]


@router.post("/roll")
async def roll(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request,
        world_id, lambda: session.roll_check(llm, dice, store), store, "A roll"
    )


class CardMove(BaseModel):
    move: Literal["play", "end", "flee", "surrender", "belt"]
    uid: str | None = None  # the card, for "play"
    target_id: str | None = None
    index: int | None = None  # the belt slot, for "belt"


@router.post("/cards")
async def cards(world_id: str, body: CardMove, request: Request) -> dict[str, Any]:
    """A move in a card fight."""
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request,
        world_id,
        lambda: session.card_action(llm, dice, store, body.move, body.uid, body.target_id, body.index),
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
    _may_lead(request, store)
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


class DeckChange(BaseModel):
    action: Literal["choose", "camp", "upgrade", "remove", "salvage", "gimmick", "rider", "pick", "pass", "swap", "train"]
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


@router.get("/grind")
def grind(world_id: str, request: Request) -> dict[str, Any]:
    """The grind spot here, the run there, and the spots the party has seen."""
    store = _ready(request, world_id)
    return _sync(lambda: session.grind_view(store))


@router.post("/grind/fight")
async def grind_fight(world_id: str, request: Request) -> dict[str, Any]:
    """The next fight at this grind spot. No DM call, and no autosave: runs are chained."""
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.grind_fight(llm, dice, store), store)


@router.post("/boss/fight")
async def boss_fight(world_id: str, request: Request) -> dict[str, Any]:
    """Challenge the great foe whose lair the party stands in."""
    store = _ready(request, world_id)
    llm = _state(request).llm
    return await _run(request, world_id, lambda: session.boss_fight(llm, dice, store), store, "Before the boss")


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
    # "offhand": a light weapon in the off hand; ring1/ring2/earring1/earring2: which of a pair
    slot: Literal["offhand", "ring1", "ring2", "earring1", "earring2"] | None = None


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


# ---- fights with friends ------------------------------------------------------------
# Each player plays their own hero's cards. A hero whose player is away is played by the
# game until they're back; with friends in the fight, a round left too long ends for them.

_turn_timers: dict[str, asyncio.Task] = {}


async def _fight_upkeep(app, world_id: str, store, result: Any) -> Any:
    """After anything that may start or move a fight: play the turns of heroes whose players
    are away, and start the turn timer."""
    adventure = ADVENTURE.get()
    play = session.get_play(store) or {}  # (a world from before card fights is moved over)
    if play.get("mode") != "combat" and not play.get("loot"):
        return result
    present = set(_present(app, store, adventure))
    away = set(parties.players(store, adventure)) - present
    if present and play.get("mode") == "combat":
        done = await _run_as(app.events, world_id, "the game", lambda: session.combat_auto(app.llm, dice, store, away))
        result = done or result
    _arm_turn_timer(app, world_id, adventure, store, present)
    return result


def _arm_turn_timer(app, world_id: str, adventure: str, store, present: set[str]) -> None:
    """With two or more players here in a fight, the game plays a turn left too long."""
    key = _key(world_id, adventure)
    old = _turn_timers.pop(key, None)
    if old:
        old.cancel()
    play = store.get_meta("play") or {}
    fight = play.get("combat")
    if play.get("mode") != "combat" or not fight or fight.get("status") != "active":
        if play.get("loot"):
            _turn_timers[key] = asyncio.create_task(_settle_later(app, world_id, adventure, store, present))
        return
    seconds = app.settings.get().server.turn_timer_s
    if fight.get("turn_seconds") != seconds:
        fight["turn_seconds"] = seconds
        store.set_meta("play", play)
    heroes = [f for f in fight["fighters"] if f["side"] == "party" and f.get("controlled") == "player"]
    started = fight.get("phase_started", 0)
    if len([c for c in heroes if c.get("character_id") in present]) < 2:
        return
    stamp = _turn_stamp(fight)
    wait = max(1.0, started + seconds - time.time())
    _turn_timers[key] = asyncio.create_task(_turn_later(app, world_id, adventure, store, stamp, wait, present))


def _turn_stamp(fight: dict[str, Any]) -> tuple:
    """Which round the timer was set for."""
    return (fight["id"], fight["round"])


async def _turn_later(app, world_id: str, adventure: str, store, stamp, wait: float, present: set[str]) -> None:
    await asyncio.sleep(wait)
    _turn_timers.pop(_key(world_id, adventure), None)
    ADVENTURE.set(adventure)
    fight = (store.get_meta("play") or {}).get("combat")
    if not fight or _turn_stamp(fight) != stamp:
        return
    try:
        await _run_as(app.events, world_id, "the game", lambda: session.combat_auto(app.llm, dice, store, None))
    except Exception:  # nobody is waiting on this answer; the log shows what happened
        import logging

        logging.getLogger(__name__).exception("A timed-out turn failed")
        return
    app.events.publish(world_id, "changed", {"area": "play", "by": "", "who": "the game", "hero": adventure})
    _arm_turn_timer(app, world_id, adventure, store, present)


async def _settle_later(app, world_id: str, adventure: str, store, present: set[str]) -> None:
    await asyncio.sleep(session.LOOT_WINDOW_S + 1)
    ADVENTURE.set(adventure)
    if session.settle_loot(store, present, dice):
        app.events.publish(world_id, "changed", {"area": "play", "by": "", "who": "the game", "hero": adventure})


class LootRequest(BaseModel):
    choice: Literal["need", "pass"]


@router.post("/loot/{loot_id}")
def loot(world_id: str, loot_id: str, body: LootRequest, request: Request) -> dict[str, Any]:
    """Need or pass on a share of the spoils."""
    store = _ready(request, world_id)
    hero = _me(request)
    _party_call(lambda: session.claim_loot(store, hero, loot_id, body.choice))
    session.settle_loot(store, set(_online_players(request, store, ADVENTURE.get())), dice)
    return session.view(store)
