"""A class's ability book: every spell and ability with its numbers, generating it early,
and tweaking it within the balance curve (see app/characters/book.py)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.lore import _ready
from app.api.worlds import _state
from app.characters import book
from app.characters.subclass import SUBCLASS_LEVEL, subclasses_of
from app.rules import levels as lv
from app.characters.powers import ensure_class_powers, progression_of, ruleset_of
from app.rules import abilities as abl
from app.llm.client import LLMError
from app.play.session import get_play
from app.storage.world_store import WorldStore

router = APIRouter(prefix="/api", tags=["classes"])


class AbilityList(BaseModel):
    abilities: list[dict[str, Any]] = Field(max_length=40)


class Guidance(BaseModel):
    guidance: str = Field("", max_length=600)


def _class(store: WorldStore, class_id: str) -> dict[str, Any]:
    klass = store.get_entity(class_id)
    if not klass or klass["kind"] != "class":
        raise HTTPException(404, "No such class")
    return klass


def _payload(store: WorldStore, klass: dict[str, Any], character_id: str | None = None) -> dict[str, Any]:
    d = klass["data"]
    role = d.get("role", "martial")
    hero = store.get_character(character_id) if character_id else None
    if hero and (hero.get("class") or {}).get("id") != klass["id"]:
        hero = None
    ruleset = ruleset_of(store, hero) if hero else (store.get_meta("settings") or {}).get("ruleset", "5e_like")
    generated = bool(d.get("abilities"))
    progression = d.get("abilities") or (progression_of(store, hero) if hero else [])
    return {
        "class": {"id": klass["id"], "name": klass["name"], "role": role, "key_ability": d.get("key_ability")},
        "generated": generated,
        "ruleset": ruleset,
        "hero_level": int(hero.get("level", 1)) if hero else None,
        # Ability levels in a class's book are ranks (rank 3 = level 11): see rules.levels.
        "hero_rank": lv.class_rank(int(hero.get("level", 1))) if hero else None,
        "abilities": book.described(klass, progression, ruleset),
        "limits": book.limits(role),
        "pool": abl.pool_info(role, d.get("resource_name") or ""),
        "subclass_level": SUBCLASS_LEVEL,
        "subclass_hero_level": lv.first_level(SUBCLASS_LEVEL),
        "subclasses": [
            {
                "id": s["id"],
                "name": s["name"],
                "description": s["data"].get("description", ""),
                "features": s["data"].get("features", []),
                "abilities": book.described(klass, s["data"].get("abilities") or [], ruleset),
                "mine": bool(hero and (hero.get("subclass") or {}).get("id") == s["id"]),
            }
            for s in subclasses_of(store, klass["id"])
        ],
    }


def _not_fighting(store: WorldStore) -> None:
    play = get_play(store)
    if play and play.get("combat"):
        raise HTTPException(409, "Finish the fight first; abilities can't change mid-battle")


@router.get("/worlds/{world_id}/classes/{class_id}/abilities")
def ability_book(world_id: str, class_id: str, request: Request, character_id: str | None = None) -> dict[str, Any]:
    store = _ready(request, world_id)
    return _payload(store, _class(store, class_id), character_id)


@router.post("/worlds/{world_id}/classes/{class_id}/abilities/generate")
async def generate(world_id: str, class_id: str, request: Request) -> dict[str, Any]:
    """Write the class's abilities now (the DM model), instead of when the first hero is made."""
    store = _ready(request, world_id)
    _class(store, class_id)
    await ensure_class_powers(_state(request).llm, store, class_id)
    return _payload(store, _class(store, class_id))


@router.post("/worlds/{world_id}/classes/{class_id}/abilities/check")
def check(world_id: str, class_id: str, body: AbilityList, request: Request) -> dict[str, Any]:
    """Validate a tweaked list and show its numbers, without saving."""
    store = _ready(request, world_id)
    klass = _class(store, class_id)
    try:
        progression = book.check(klass["data"].get("role", "martial"), body.abilities)
    except book.BookError as exc:
        raise HTTPException(400, str(exc)) from exc
    ruleset = (store.get_meta("settings") or {}).get("ruleset", "5e_like")
    return {"abilities": book.described(klass, progression, ruleset)}


@router.put("/worlds/{world_id}/classes/{class_id}/abilities")
def save(world_id: str, class_id: str, body: AbilityList, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    _class(store, class_id)
    _not_fighting(store)
    try:
        book.save(store, class_id, body.abilities)
    except book.BookError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _payload(store, _class(store, class_id))


@router.post("/worlds/{world_id}/classes/{class_id}/abilities/draft")
async def draft(world_id: str, class_id: str, body: Guidance, request: Request) -> dict[str, Any]:
    """A fresh list from the DM model, steered by the player, to review before saving."""
    store = _ready(request, world_id)
    klass = _class(store, class_id)
    try:
        progression = await book.redraft(_state(request).llm, store, class_id, body.guidance)
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    ruleset = (store.get_meta("settings") or {}).get("ruleset", "5e_like")
    return {"abilities": book.described(klass, progression, ruleset)}
