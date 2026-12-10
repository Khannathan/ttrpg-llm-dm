"""Skills: train on your tile, see your levels, use your bank."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.access import current_account
from app.api.lore import _ready
from app.api.worlds import _state
from app.llm.client import LLMError
from app.play import parties, shop
from app.skills import bank as bnk
from app.skills import catalog as cat
from app.skills import jobs as jbs
from app.skills import recipes as rcp
from app.skills import service
from app.skills import training as trn

router = APIRouter(prefix="/api/worlds/{world_id}/skills", tags=["skills"])


class TrainRequest(BaseModel):
    skill: str
    tier: int = Field(ge=0, le=cat.TIERS - 1)
    minutes: int = Field(10, ge=1, le=trn.MAX_MINUTES)
    away: bool = True  # keep going (at half speed, up to 6 hours) after you leave


class MakeRequest(BaseModel):
    recipe: str
    count: int = Field(10, ge=1, le=500)
    away: bool = True


class JobRequest(BaseModel):
    job_id: str


class SkillName(BaseModel):
    id: str
    name: str = Field(min_length=1, max_length=40)
    text: str = Field("", max_length=240)


class NamesRequest(BaseModel):
    skills: list[SkillName]


class BankRequest(BaseModel):
    item_id: str
    qty: int | None = Field(None, ge=1)


def _hero(request: Request, store) -> dict[str, Any]:
    hero_id = getattr(request.state, "hero_id", "")
    hero = store.get_character(hero_id) if hero_id else None
    if not hero:
        raise HTTPException(400, "Pick a hero first")
    return hero


def _account(request: Request, hero: dict[str, Any]) -> str:
    return hero.get("account_id") or _state(request).accounts.host()["id"]


def _call(fn) -> Any:
    try:
        return fn()
    except (trn.SkillError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


def _day(store) -> int:
    return int((store.get_meta("clock") or {}).get("day", 1))


def _view(request: Request, store, hero: dict[str, Any]) -> dict[str, Any]:
    hero = store.get_character(hero["id"]) or hero
    hex_ = parties.hex_of(store, hero["id"])
    town = shop.settlement_here(store)
    play = store.get_meta("play") or {}
    return {
        "hero": {"id": hero["id"], "name": hero["name"]},
        "skills": trn.summary(store, hero),
        "total_level": trn.total_level(hero),
        "training": hero.get("training"),
        "here": trn.options(store, hero, hex_) if play else [],
        "make": rcp.options(store, hero, bool(town), trn.levels(hero)) if play else [],
        "jobs": jbs.with_counts(jbs.board(store, town, _day(store)), hero) if town and play else [],
        "guild": bool(town and jbs.has_guild(town)),
        "fighting": play.get("mode") == "combat",
        "started": bool(play),
        "pack": {"used": cat.PACK_SLOTS - trn.free_slots(hero), "slots": cat.PACK_SLOTS},
        "inventory": [i for i in hero.get("inventory", []) if not i.get("equipped")],
        "bank": {"open": bool(town), "town": town["name"] if town else None, "items": bnk.contents(store, _account(request, hero))},
        "materials_named": bool(store.get_world_meta("materials")),
        "pace": cat.pace(store),
        "now": time.time(),
    }


@router.get("")
def skills(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    hero = _hero(request, store)
    service.settle(store, hero["id"])
    return _view(request, store, hero)


def _ready_to_work(store) -> None:
    play = store.get_meta("play") or {}
    if not play:
        raise HTTPException(400, "Set out on your adventure first")
    if play.get("mode") == "combat":
        raise HTTPException(400, "Not in the middle of a fight")


@router.post("/train")
def train(world_id: str, body: TrainRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    hero = _hero(request, store)
    _ready_to_work(store)
    service.settle(store, hero["id"])
    hero = store.get_character(hero["id"])
    _call(lambda: trn.start(store, hero, parties.hex_of(store, hero["id"]), body.skill, body.tier, body.minutes, away=body.away))
    service.save(store, hero)
    return _view(request, store, hero)


@router.post("/make")
def make(world_id: str, body: MakeRequest, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    hero = _hero(request, store)
    _ready_to_work(store)
    service.settle(store, hero["id"])
    hero = store.get_character(hero["id"])
    town = bool(shop.settlement_here(store))
    _call(lambda: trn.start_make(store, hero, parties.hex_of(store, hero["id"]), town, body.recipe, body.count, away=body.away))
    service.save(store, hero)
    return _view(request, store, hero)


@router.post("/jobs")
def hand_in(world_id: str, body: JobRequest, request: Request) -> dict[str, Any]:
    """Hand in the goods for one of today's jobs in this settlement."""
    store = _ready(request, world_id)
    hero = _hero(request, store)
    _ready_to_work(store)
    town = shop.settlement_here(store)
    if not town:
        raise HTTPException(400, "Jobs are posted in settlements")
    service.settle(store, hero["id"])
    hero = store.get_character(hero["id"])
    job = _call(lambda: jbs.hand_in(store, town, _day(store), hero, body.job_id))
    service.save(store, hero)
    play = store.get_meta("play") or {}
    store.add_message("skill", f"{hero['name']} hands {job['qty']} × {job['item']} to {job['giver']}: {job['gold']} gold and {job['xp']} {job['skill_name']} XP.", {"type": "job", "job": job["id"], "hero": hero["id"]}, play.get("turn", 0))
    return _view(request, store, hero)


@router.post("/stop")
def stop(world_id: str, request: Request) -> dict[str, Any]:
    store = _ready(request, world_id)
    hero = _hero(request, store)
    service.settle(store, hero["id"])
    hero = store.get_character(hero["id"])
    if trn.stop(hero, "You stop."):
        service.save(store, hero)
        service.settle(store, hero["id"])  # nothing left to settle; tells the log
    return _view(request, store, hero)


def _bank(request: Request, world_id: str, body: BankRequest, fn) -> dict[str, Any]:
    store = _ready(request, world_id)
    hero = _hero(request, store)
    if not shop.settlement_here(store):
        raise HTTPException(400, "Banks are in settlements")
    service.settle(store, hero["id"])
    hero = store.get_character(hero["id"])
    _call(lambda: fn(store, _account(request, hero), hero, body.item_id, body.qty))
    service.save(store, hero)
    return _view(request, store, hero)


@router.post("/bank/deposit")
def deposit(world_id: str, body: BankRequest, request: Request) -> dict[str, Any]:
    return _bank(request, world_id, body, bnk.deposit)


@router.post("/bank/withdraw")
def withdraw(world_id: str, body: BankRequest, request: Request) -> dict[str, Any]:
    return _bank(request, world_id, body, bnk.withdraw)


@router.get("/spots")
def spots(world_id: str, col: int, row: int, request: Request) -> list[dict[str, Any]]:
    """What can be trained on a tile, for the map."""
    from app.skills.spots import spots_at

    store = _ready(request, world_id)
    out = []
    for spot in spots_at(store, [col, row]):
        s = cat.skill(store, spot["skill"])
        out.append({**spot, "name": s["name"], "best": cat.product(store, s, spot["tier"], [col, row]), "need": cat.TIER_LEVEL[spot["tier"]]})
    return out


@router.post("/materials")
async def name_materials(world_id: str, request: Request) -> dict[str, Any]:
    """Host: have the world-building model name this world's materials (and its skills,
    if the world uses its own). For worlds made before skills existed."""
    from app.worldgen.pipeline import name_materials as run
    from app.worldgen.settings import WorldSettings

    store = _ready(request, world_id)
    account = current_account(request) or {}
    if account.get("role") != "host":
        raise HTTPException(403, "Only the host can do that")
    stored = store.get_meta("settings") or {}
    settings = WorldSettings.model_validate({"prompt": "existing world", **stored})
    store.set_meta("gen:materials", None)
    store.set_meta("gen:skill_names", None)
    try:
        await run(_state(request).llm, store, settings)
    except LLMError as exc:
        raise HTTPException(502, f"The model couldn't answer: {exc}") from exc
    return {"materials": cat.materials(store), "skills": [{"id": s["id"], "name": s["name"]} for s in cat.skills(store)]}


@router.put("/names")
def rename_skills(world_id: str, body: NamesRequest, request: Request) -> list[dict[str, Any]]:
    """Host: rename this world's skills or reword what they're about. What each one does
    (its template) doesn't change."""
    store = _ready(request, world_id)
    account = current_account(request) or {}
    if account.get("role") != "host":
        raise HTTPException(403, "Only the host can do that")
    own = {s["id"]: s for s in (store.get_world_meta("skill_names") or []) if isinstance(s, dict)}
    for s in body.skills:
        if s.id not in cat.SKILL_IDS:
            raise HTTPException(400, f"No skill {s.id!r}")
        base = next(x for x in cat.SKILLS if x["id"] == s.id)
        own[s.id] = {"id": s.id, "name": " ".join(s.name.split()), "text": " ".join(s.text.split()) or base["text"]}
    store.set_world_meta("skill_names", list(own.values()))
    return [{"id": x["id"], "name": x["name"], "text": x["text"], "group": x["group"]} for x in cat.skills(store)]


@router.get("/names")
def skill_names(world_id: str, request: Request) -> list[dict[str, Any]]:
    store = _ready(request, world_id)
    return [{"id": x["id"], "name": x["name"], "text": x["text"], "group": x["group"]} for x in cat.skills(store)]
