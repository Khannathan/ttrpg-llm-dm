"""Create, list and read worlds: overview, hex map, entities and lore codex."""

from __future__ import annotations

from app.play import fog, lands, raids

import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.play import bosses
from app.play import grind as grind_spots
from app.play.quests import markers as quest_markers
from app.jobs import Job
from app.storage.world_store import WorldStore
from app.worldgen.hexmap import REVEAL_RADIUS, reveal_around
from app.worldgen.pipeline import STEPS, WorldGenerator
from app.worldgen.settings import ADDONS, SIZE_COUNTS, WorldSettings

router = APIRouter(prefix="/api", tags=["worlds"])

ENTITY_KINDS = {"deity", "race", "class", "subclass", "region", "faction", "settlement", "poi", "npc"}


def _state(request: Request):
    return request.app.state.app


def _open(request: Request, world_id: str) -> WorldStore:
    worlds = _state(request).worlds
    if not worlds.exists(world_id):
        raise HTTPException(404, f"No world '{world_id}'")
    return worlds.open(world_id)


def _start_generation(request: Request, world_id: str, store: WorldStore, settings: WorldSettings) -> Job:
    state = _state(request)

    async def work(job: Job) -> None:
        await WorldGenerator(state.llm, store, settings, on_progress=job.progress).run()

    return state.jobs.start("worldgen", world_id, STEPS, work)


@router.get("/world-options")
def world_options() -> dict[str, Any]:
    """What the Create a world page offers: sizes and add-on rulesets (built or coming)."""
    return {
        "sizes": SIZE_COUNTS,
        "addons": [{"id": k, **v} for k, v in ADDONS.items()],
    }


@router.post("/worlds", status_code=202)
async def create_world(settings: WorldSettings, request: Request) -> dict[str, Any]:
    """Start generating a new world. Poll ``/api/jobs/{job_id}`` for progress."""
    world_id, store = _state(request).worlds.create(settings.prompt[:24] or "world")
    store.set_meta("name_hint", settings.prompt[:60])
    store.set_meta("created_at", time.time())
    job = _start_generation(request, world_id, store, settings)
    return {"world_id": world_id, "job_id": job.id}


@router.post("/worlds/{world_id}/resume", status_code=202)
async def resume_world(world_id: str, request: Request) -> dict[str, Any]:
    """Continue a generation that failed or was interrupted; finished steps are reused."""
    store = _open(request, world_id)
    active = _state(request).jobs.active_for(world_id)
    if active:
        return {"world_id": world_id, "job_id": active.id}
    if store.get_meta("status") == "ready":
        raise HTTPException(409, "This world is already finished")
    settings = WorldSettings.model_validate(store.get_meta("settings"))
    job = _start_generation(request, world_id, store, settings)
    return {"world_id": world_id, "job_id": job.id}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request) -> dict[str, Any]:
    job = _state(request).jobs.get(job_id)
    if not job:
        raise HTTPException(404, "No such job")
    return job.to_dict()


@router.get("/worlds")
def list_worlds(request: Request) -> list[dict[str, Any]]:
    """Every world for the host; for a player, the worlds they were invited to."""
    state = _state(request)
    worlds = state.worlds.list()
    account = getattr(request.state, "account", None)
    if account and account["role"] != "host":
        mine = state.accounts.worlds_of(account["id"])
        worlds = [w for w in worlds if w["id"] in mine]
    return worlds


@router.get("/worlds/{world_id}")
def get_world(world_id: str, request: Request) -> dict[str, Any]:
    store = _open(request, world_id)
    counts: dict[str, int] = {}
    for e in store.list_entities():
        counts[e["kind"]] = counts.get(e["kind"], 0) + 1
    return {
        "id": world_id,
        "status": store.get_meta("status"),
        "error": store.get_meta("error"),
        "settings": store.get_meta("settings"),
        "overview": store.get_meta("overview"),
        "opening": store.get_meta("opening"),
        "start": store.get_meta("start"),
        "map_size": store.get_meta("map_size"),
        "continents": store.get_world_meta("continents") or [],
        "counts": counts,
        "job_id": active.id if (active := _state(request).jobs.active_for(world_id)) else None,
    }


@router.get("/worlds/{world_id}/census")
def get_census(world_id: str, request: Request) -> dict[str, Any]:
    """What each continent holds against what its size calls for (app/worldgen/census.py)."""
    from app.worldgen import census

    return census.world(_open(request, world_id))


@router.delete("/worlds/{world_id}", status_code=204)
def delete_world(world_id: str, request: Request) -> None:
    _open(request, world_id)
    if _state(request).jobs.active_for(world_id):
        raise HTTPException(409, "This world is still generating")
    _state(request).worlds.delete(world_id)
    _state(request).accounts.forget_world(world_id)


@router.get("/worlds/{world_id}/map")
def get_map(world_id: str, request: Request) -> dict[str, Any]:
    store = _open(request, world_id)
    features = {
        e["id"]: {"id": e["id"], "kind": e["kind"], "name": e["name"], "type": e["data"].get("kind"), "hex": e["data"].get("hex")}
        for kind in ("settlement", "poi")
        for e in store.list_entities(kind)
    }
    regions = {e["id"]: {"id": e["id"], "name": e["name"], "biome": e["data"]["biome"]} for e in store.list_entities("region")}
    size = store.get_meta("map_size")
    start = store.get_meta("start") or {}
    party = store.get_meta("party") or ({"hex": start["hex"]} if start.get("hex") else None)
    revealed = fog.seen(store) or None
    if revealed is None and party and size:  # worlds made before fog of war existed
        revealed = reveal_around((size["cols"], size["rows"]), tuple(party["hex"]), REVEAL_RADIUS)
    return {
        "size": size,
        **store.load_map(),
        "features": features,
        "regions": regions,
        "lands": lands.overlay(store),
        "party": party,
        "journey": _journey(store),
        "revealed": revealed or [],
        "quests": quest_markers(store),
        "grind": [
            {k: g[k] for k in ("id", "name", "hex", "level", "band", "recommended", "offline", "hardest")}
            for g in grind_spots.visible(store, revealed or [])
        ],
        "bosses": [bosses.marker(b) for b in bosses.visible(store, revealed or [])],
        "raids": raids.markers(store),
    }


def _journey(store: Any) -> dict[str, Any] | None:
    from app.play.hubs import travel as _travel

    return _travel.on_road(store.get_meta("play"))


@router.get("/worlds/{world_id}/entities")
def list_entities(world_id: str, request: Request, kind: str | None = None) -> list[dict[str, Any]]:
    if kind and kind not in ENTITY_KINDS:
        raise HTTPException(400, f"kind must be one of {sorted(ENTITY_KINDS)}")
    return _open(request, world_id).list_entities(kind)


@router.get("/worlds/{world_id}/entities/{entity_id}")
def get_entity(world_id: str, entity_id: str, request: Request) -> dict[str, Any]:
    entity = _open(request, world_id).get_entity(entity_id)
    if not entity:
        raise HTTPException(404, "No such entity")
    return entity


@router.get("/worlds/{world_id}/lore")
def list_lore(world_id: str, request: Request, category: str | None = None) -> list[dict[str, Any]]:
    """The player's codex: only entries they've discovered."""
    store = _open(request, world_id)
    return [_how_it_plays(store, e) for e in store.list_lore(category)]


@router.get("/worlds/{world_id}/lore/{lore_id}")
def get_lore(world_id: str, lore_id: str, request: Request) -> dict[str, Any]:
    store = _open(request, world_id)
    entry = store.get_lore(lore_id)
    if not entry or not entry["discovered"]:
        raise HTTPException(404, "No such lore entry")
    return _how_it_plays(store, entry)


def _how_it_plays(store: Any, entry: dict[str, Any]) -> dict[str, Any]:
    """A class's codex entry also says how its deck plays (its gimmick), written by code."""
    if entry.get("category") != "class" or not entry.get("entity_id"):
        return entry
    from app.play.cards import gimmicks as gm

    e = store.get_entity(entry["entity_id"]) or {}
    if e.get("kind") == "subclass":  # a path twists its class's gimmick
        parent = (store.get_entity(e["data"].get("class_id") or "") or {}).get("data") or {}
        g = gm.get(parent.get("gimmick"))
        twist = gm.twist_of({"subclass": {"name": e["name"], **e["data"]}}, g.id) if g else ""
        if not twist:
            return entry
        return {**entry, "how_it_plays": f"Its twist on {g.name}: {g.twists[twist]}."}
    data = e.get("data") or {}
    if not data.get("gimmick"):
        return entry
    return {**entry, "how_it_plays": gm.how_it_plays(data["gimmick"], data)}


@router.get("/worlds/{world_id}/builder")
def get_builder(world_id: str, request: Request) -> dict[str, Any]:
    """What the models are doing for this world right now: the in-game World builder panel.

    World building (creation, a redone step), continents still being shaped in the
    background, pictures waiting to be drawn, and every model request in line or running,
    with the last few finished (app/llm/activity.py)."""
    from app.art import gallery
    from app.llm.activity import TRACKER
    from app.llm.structured import two_machines
    from app.worldgen import continents
    from app.worldgen.pipeline import STEPS

    labels = dict(STEPS)
    state = _state(request)
    store = _open(request, world_id)
    job = state.jobs.active_for(world_id)
    plan = continents.plan(store)
    llm = state.settings.get().llm
    return {
        "model": "stand-in" if llm.fake else "lmstudio",
        "two_machines": two_machines(state.llm),
        "art_model": llm.art_model,
        "job": job.to_dict() if job else None,
        "continents": [continents.progress(store, c) for c in plan] if len(plan) > 1 else [],
        "art_queued": len(gallery.queued(store)),
        # Where world creation's time went, longest first.
        "step_seconds": sorted(
            ({"step": k, "label": labels.get(k, k), "seconds": v} for k, v in (store.get_meta("step_seconds") or {}).items()),
            key=lambda x: -x["seconds"],
        ),
        "generation_seconds": store.get_meta("generation_seconds"),
        **TRACKER.snapshot(world_id),
    }
