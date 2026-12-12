"""Character creation: options from the world, ability rolls, AI backstory drafts, saving."""

from __future__ import annotations

import time
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.api.access import current_account
from app.play import adventures
from app.api.lore import _ready
from app.api.worlds import _open, _state
from app.characters.backstory import BackstoryDraft, BackstoryRequest, draft_backstory
from app.characters.homebrew import ClassIdea, draft_class, save_class
from app.characters.powers import setup_powers
from app.domain import Alignment
from app.editor.fields import EditError
from app.llm.client import LLMError
from app.rules.character import (
    ABILITIES,
    POINT_BUY_BUDGET,
    POINT_BUY_COST,
    SKILL_CHOICES,
    SKILLS,
    STANDARD_ARRAY,
    CharacterChoices,
    build_sheet,
    check_scores,
)
from app.rules.dice import Dice
from app.rules.items import starting_kit
from app.rules.leveling import status

router = APIRouter(prefix="/api", tags=["characters"])
dice = Dice()


@router.get("/worlds/{world_id}/character-options")
def options(world_id: str, request: Request) -> dict[str, Any]:
    """What the creator can offer: the world's playable peoples and its classes, plus the rules."""
    from app.worldgen import continents as ct

    store = _ready(request, world_id)
    races = [
        r for r in store.list_entities("race") if r["data"].get("playable", True) and ct.playable(store, r)
    ] or store.list_entities("race")
    settings = store.get_meta("settings") or {}
    return {
        "ruleset": settings.get("ruleset", "5e_like"),
        "races": races,
        "classes": [c for c in store.list_entities("class") if ct.playable(store, c)],
        "alignments": [a.value for a in Alignment if a != Alignment.UNALIGNED],
        "abilities": ABILITIES,
        "skills": SKILLS,
        "skill_choices": SKILL_CHOICES,
        "standard_array": STANDARD_ARRAY,
        "gimmicks": _gimmicks(),
        "point_buy": {"budget": POINT_BUY_BUDGET, "costs": POINT_BUY_COST},
    }


@router.post("/worlds/{world_id}/ability-rolls")
def roll_abilities(world_id: str, request: Request) -> dict[str, Any]:
    """Roll 4d6, keep the highest 3, six times. The game remembers the result so it can't be edited."""
    store = _ready(request, world_id)
    rolls = [dice.roll("4d6kh3").to_dict() for _ in range(6)]
    roll_id = uuid.uuid4().hex[:12]
    store.set_meta(
        f"roll:{roll_id}", {"values": [r["total"] for r in rolls], "at": time.time()}
    )
    store.log_event("ability_roll", {"roll_id": roll_id, "rolls": rolls})
    return {"roll_id": roll_id, "rolls": rolls}


@router.post("/worlds/{world_id}/backstory")
async def backstory(
    world_id: str, body: BackstoryRequest, request: Request
) -> BackstoryDraft:
    """AI draft of a backstory, appearance and personality. Nothing is saved."""
    store = _ready(request, world_id)
    try:
        return await draft_backstory(_state(request).llm, store, body)
    except KeyError as exc:
        raise HTTPException(400, "Pick a people and a class first") from exc
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


class ClassForm(BaseModel):
    form: dict[str, Any]


def _gimmicks() -> list[dict[str, Any]]:
    from app.play.cards import gimmicks as gm

    return gm.previews()


@router.post("/worlds/{world_id}/classes/draft")
async def draft_player_class(world_id: str, idea: ClassIdea, request: Request) -> dict[str, Any]:
    """The DM model drafts a class from the player's idea, for them to change. Nothing is saved."""
    store = _ready(request, world_id)
    try:
        return {"form": await draft_class(_state(request).llm, store, idea)}
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/worlds/{world_id}/classes", status_code=201)
def create_player_class(world_id: str, body: ClassForm, request: Request) -> dict[str, Any]:
    """Save the player's own class. Its numbers come from the role's template, like any class."""
    store = _ready(request, world_id)
    try:
        klass = save_class(store, body.form)
    except EditError as exc:
        raise HTTPException(400, str(exc)) from exc
    store.log_event("class_created", {"class_id": klass["id"], "name": klass["name"]})
    return klass


@router.post("/worlds/{world_id}/characters", status_code=201)
async def create_character(
    world_id: str, choices: CharacterChoices, request: Request
) -> dict[str, Any]:
    store = _ready(request, world_id)
    race = store.get_entity(choices.race_id)
    klass = store.get_entity(choices.class_id)
    if not race or race["kind"] != "race":
        raise HTTPException(400, "Unknown people")
    if not klass or klass["kind"] != "class":
        raise HTTPException(400, "Unknown class")
    from app.worldgen import continents as ct

    if not ct.playable(store, race) or not ct.playable(store, klass):
        raise HTTPException(400, "No hero has set foot on that land yet")
    rolled = None
    if choices.method == "roll":
        saved = store.get_meta(f"roll:{choices.roll_id}") if choices.roll_id else None
        if not saved:
            raise HTTPException(400, "Roll your abilities first")
        rolled = saved["values"]
    try:
        check_scores(choices.method, choices.base_scores, rolled)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    settings = store.get_meta("settings") or {}
    sheet = build_sheet(choices, race, klass, settings.get("ruleset", "5e_like"))
    from app.play.cards import style

    style.fit(store, sheet)  # card-fight worlds count HP on the card scale
    start = store.get_meta("start") or {}
    data = {
        "pronouns": choices.pronouns,
        "alignment": choices.alignment.value,
        "ability_method": choices.method,
        "appearance": choices.appearance,
        "personality": choices.personality,
        "backstory": choices.backstory,
        "location": {
            "settlement_id": start.get("settlement_id"),
            "hex": start.get("hex"),
        },
        "inventory": [],
        "image_path": None,
        **sheet,
    }
    starting_kit(data)
    await setup_powers(_state(request).llm, store, data)  # writes the class's spells the first time
    account = current_account(request)
    if account:
        data["account_id"] = account["id"]
    character_id = store.put_character(choices.name.strip(), data, owner="player")
    if choices.roll_id:
        store.delete_meta_prefix(f"roll:{choices.roll_id}")
    store.log_event(
        "character_created", {"character_id": character_id, "name": choices.name}
    )
    return store.get_character(character_id)


@router.get("/worlds/{world_id}/characters")
def list_characters(world_id: str, request: Request) -> list[dict[str, Any]]:
    store = _open(request, world_id)
    return _with_players(request, store.list_characters(), store)


def _with_players(request: Request, characters: list[dict[str, Any]], store=None) -> list[dict[str, Any]]:
    """Name who plays each hero. Heroes made before accounts belong to the host."""
    accounts = _state(request).accounts
    host = accounts.host()
    names = accounts.names([c.get("account_id") or "" for c in characters])
    account = current_account(request)
    out = []
    for c in characters:
        if c["owner"] == "player":
            owner_id = c.get("account_id") or host["id"]
            c = {**c, "account_id": owner_id, "player_name": names.get(owner_id, host["name"]),
                 "mine": bool(account and account["id"] == owner_id)}
            if store is not None:
                c["adventure"] = adventures.summary(store, c["id"])
        out.append(c)
    return out


def owner_of(request: Request, character: dict[str, Any]) -> str:
    return character.get("account_id") or _state(request).accounts.host()["id"]


def may_own(request: Request, character: dict[str, Any]) -> bool:
    """Is this the signed-in player's own hero? Older heroes belong to the host."""
    account = current_account(request)
    if account is None:
        return True
    return owner_of(request, character) == account["id"]


def may_play(request: Request, character: dict[str, Any]) -> bool:
    """May this player delete or change the hero? Their own, or any for the host."""
    account = current_account(request)
    if account is None or account["role"] == "host":
        return True
    return may_own(request, character)


@router.get("/worlds/{world_id}/characters/{character_id}")
def get_character(world_id: str, character_id: str, request: Request) -> dict[str, Any]:
    character = _open(request, world_id).get_character(character_id)
    if not character:
        raise HTTPException(404, "No such character")
    from app.play.cards import abilities as cab
    from app.play.cards.decks import power_of

    fights = cab.describe(character) if character.get("abilities") else []
    return {**character, "leveling": status(character), "card_power": power_of(character), "in_fights": fights}


@router.get("/worlds/{world_id}/characters/{character_id}/deck")
def get_deck(world_id: str, character_id: str, request: Request) -> dict[str, Any]:
    """The hero's cards for card fights: what their gear, role and abilities give, each with
    its rules text. Read-only for now; building a deck comes later."""
    from app.play.cards import decks

    from app.worldgen import statuses as wst

    store = _open(request, world_id)
    character = store.get_character(character_id)
    if not character:
        raise HTTPException(404, "No such character")
    return decks.deck_view(character, wst.of(store))


@router.delete("/worlds/{world_id}/characters/{character_id}", status_code=204)
def delete_character(world_id: str, character_id: str, request: Request) -> None:
    store = _open(request, world_id)
    character = store.get_character(character_id)
    if not character:
        raise HTTPException(404, "No such character")
    if not may_play(request, character):
        raise HTTPException(403, "That hero belongs to another player")
    from app.play import artifacts

    artifacts.release_held(store, character)  # a boss's artifact goes back to its boss
    store.delete_character(character_id)
    adventures.forget_hero(store, character_id)
    store.log_event("character_deleted", {"character_id": character_id})
