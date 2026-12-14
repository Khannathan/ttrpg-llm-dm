"""Townsfolk written when the party first gets there, not when the world is made.

A third of a world's generated words used to be NPCs for towns the player may never see.
Now world creation writes only the starting town's people and marks every other town
``npcs_pending``; the first time a hero arrives (or acts there), one call to the DM
model writes that town's people, named from the name generator so they sound like their
people and don't repeat. A failed call leaves the town pending, to try again next time.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any

from app.llm.structured import LLMService
from app.storage.world_store import WorldStore
from app.worldgen import names as nm
from app.worldgen import prompts, scale, schemas
from app.worldgen.codex import render
from app.worldgen.pipeline import PENDING, NameMatcher
from app.worldgen.settings import WorldSettings

log = logging.getLogger(__name__)

_locks: dict[tuple[str, str], asyncio.Lock] = {}


def pending(town: dict[str, Any] | None) -> bool:
    return bool(town and (town.get("data") or {}).get(PENDING))


def _brief(store: WorldStore, town: dict[str, Any]) -> str:
    ov = store.get_meta("overview") or {}
    factions = "\n".join(
        f"- {f['name']} ({f['data'].get('kind', '')}): {str(f['data'].get('description', ''))[:160]}"
        for f in store.list_entities("faction")
    )
    region = store.get_entity(town["data"].get("region_id") or "")
    ruler = store.get_entity(town["data"].get("ruling_faction_id") or "")
    here = [n for n in store.list_entities("npc") if n["data"].get("settlement_id") == town["id"]]
    known = "; ".join(f"{n['name']} ({n['data'].get('occupation', '')})" for n in here)
    return (
        f"WORLD: {ov.get('name', '')} - {ov.get('tagline', '')}\n{str(ov.get('premise') or '')[:600]}\n\n"
        f"FACTIONS:\n{factions}\n\n"
        f"THE TOWN: {town['name']}, a {town['data'].get('kind', 'settlement')} in "
        f"{region['name'] if region else 'the wilds'}"
        + (f", ruled by {ruler['name']}" if ruler else "")
        + f". {town['data'].get('description', '')}"
        + (f"\nAlready living there: {known}. Don't repeat them." if known else "")
    )


async def populate(llm: LLMService, store: WorldStore, town_id: str) -> list[str]:
    """Write a pending town's people. Returns the new names (empty if none were needed)."""
    key = (str(store.path), town_id)
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        town = store.get_entity(town_id)
        if not pending(town):
            return []  # someone else's request got there first
        settings = WorldSettings.model_validate(store.get_meta("settings") or {})
        races = store.list_entities("race")
        local = [r for r in races if r["id"] in (town["data"].get("race_ids") or [])] or races
        rng = random.Random(f"{store.get_world_meta('seed')}:{town_id}:people")
        pool = nm.names_by_race(store, rng, local, 4)
        kind = town["data"].get("kind", "")
        ruler = store.get_entity(town["data"].get("ruling_faction_id") or "")
        capital = bool(kind == "city" and ruler and ruler["data"].get("home_region_id") == town["data"].get("region_id"))
        task = prompts.npcs_task(
            [{"name": town["name"], "kind": "capital city" if capital else kind, "description": town["data"].get("description", ""),
              "ruler": ruler["name"] if ruler and kind == "city" else None}],  # fmt: skip
            scale.townsfolk(kind, capital, settings.npcs_per_settlement),
            [r["name"] for r in races],
            [f["name"] for f in store.list_entities("faction")],
            pool,
        )
        task += _stub_task(stubs_in(store, town_id))
        messages = [
            {"role": "system", "content": prompts.system_prompt(settings)},
            {"role": "user", "content": f"ESTABLISHED SO FAR:\n{_brief(store, town)}\n\nTASK:\n{task}"},
        ]
        data = await llm.generate_json("dm", schemas.NPCList, messages)
        made = add_people(store, town, [n.model_dump(mode="json") for n in data.npcs], rng)
        town = store.get_entity(town_id)
        store.put_entity("settlement", town["name"], {k: v for k, v in town["data"].items() if k != PENDING}, town_id)
        store.log_event("town_populated", {"settlement_id": town_id, "npcs": made})
        return made


def add_people(store: WorldStore, town: dict[str, Any], npcs: list[dict[str, Any]], rng: random.Random) -> list[str]:
    races = store.list_entities("race")
    race_ids = NameMatcher({r["name"]: r["id"] for r in races})
    factions = NameMatcher({f["name"]: f["id"] for f in store.list_entities("faction")})
    taken = {n["name"].lower() for n in store.list_entities("npc")}
    stubs = {n["name"].lower(): n for n in stubs_in(store, town["id"])}
    local = town["data"].get("race_ids") or [r["id"] for r in races]
    made = []
    for npc in npcs:
        name = str(npc.get("name") or "").strip()
        stub = stubs.pop(name.lower(), None)
        if stub:
            flesh_out(store, stub, npc, race_ids)
            continue
        if not name or name.lower() in taken:
            continue
        taken.add(name.lower())
        data = {**npc, "race_id": race_ids.match(npc.get("race", "")) or rng.choice(local),
                "settlement_id": town["id"], "faction_id": factions.match(npc.get("faction", ""))}  # fmt: skip
        entity_id = store.put_entity("npc", name, data)
        entity = store.get_entity(entity_id)
        rendered = render(store, entity)
        if rendered:
            title, category, body = rendered
            store.add_lore(title, category, body, entity_id=entity_id, discovered=False)
        made.append(name)
    return made


def stubs_in(store: WorldStore, town_id: str) -> list[dict[str, Any]]:
    """Faction leaders placed in this town with only a name and title so far."""
    return [n for n in store.list_entities("npc") if n["data"].get("settlement_id") == town_id and n["data"].get("stub")]


def _stub_task(stubs: list[dict[str, Any]]) -> str:
    if not stubs:
        return ""
    who = "; ".join(
        f"{n['name']} ({n['data'].get('occupation') or 'leader'}"
        + (f" of {n['data']['faction']}" if n["data"].get("faction") else "") + ")"
        for n in stubs
    )
    return (
        f"\nThese leaders also live here and so far are only a name: {who}. Add a full entry for each, "
        "with exactly that name, as well as the people asked for above."
    )


def flesh_out(store: WorldStore, stub: dict[str, Any], npc: dict[str, Any], race_ids: NameMatcher) -> None:
    """Fill a leader's empty fields from the model's entry; their name, title and faction stay."""
    data = dict(stub["data"])
    for k in ("race", "personality", "appearance", "wants", "secret"):
        if not str(data.get(k) or "").strip() and str(npc.get(k) or "").strip():
            data[k] = npc[k]
    data["race_id"] = race_ids.match(npc.get("race", "")) or data.get("race_id")
    data.pop("stub", None)
    store.put_entity("npc", stub["name"], data, stub["id"])
    rendered = render(store, store.get_entity(stub["id"]))
    if rendered:
        title, category, body = rendered
        lore = next((x for x in store.list_lore(include_undiscovered=True) if x.get("entity_id") == stub["id"]), None)
        if lore:
            store.update_lore(lore["id"], body=body)
        else:
            store.add_lore(title, category, body, entity_id=stub["id"], discovered=False)


async def flesh_out_leaders(llm: LLMService, store: WorldStore, town_id: str) -> None:
    """Leaders in a town whose people are already written: one call fills them in."""
    stubs = stubs_in(store, town_id)
    town = store.get_entity(town_id)
    if not stubs or not town:
        return
    from app.llm.structured import side_role

    settings = WorldSettings.model_validate(store.get_meta("settings") or {})
    races = store.list_entities("race")
    task = (
        f"Write full entries for these people of {town['name']}, keeping each name exactly."
        f"{_stub_task(stubs)}\nRace must be one of: {', '.join(r['name'] for r in races)}."
    )
    messages = [
        {"role": "system", "content": prompts.system_prompt(settings)},
        {"role": "user", "content": f"ESTABLISHED SO FAR:\n{_brief(store, town)}\n\nTASK:\n{task}"},
    ]
    data = await llm.generate_json(side_role(llm), schemas.NPCList, messages)
    matcher = NameMatcher({r["name"]: r["id"] for r in races})
    by_name = {n.name.strip().lower(): n.model_dump(mode="json") for n in data.npcs}
    for stub in stubs:
        npc = by_name.get(stub["name"].lower())
        if npc:
            flesh_out(store, stub, npc, matcher)


async def ensure(llm: LLMService, store: WorldStore, town_id: str | None) -> list[str]:
    """Make sure the town has its people, its leaders included; never lets a failed call
    stop play."""
    if not town_id:
        return []
    try:
        if pending(store.get_entity(town_id)):
            return await populate(llm, store, town_id)
        if stubs_in(store, town_id):
            await flesh_out_leaders(llm, store, town_id)
    except Exception:  # noqa: BLE001 - the town stays pending and is tried again later
        log.warning("Couldn't write the people of %s", town_id, exc_info=True)
    return []
