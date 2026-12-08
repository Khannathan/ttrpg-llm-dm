"""AI backstory drafts rooted in the world's lore. A draft is never saved by itself."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.llm.structured import LLMService
from app.storage.world_store import WorldStore
from app.worldgen.schemas import Text


class BackstoryDraft(BaseModel):
    backstory: Text(3000) = Field(description="2-3 short paragraphs in third person, under 250 words in all")
    appearance: Text(1000) = Field(description="One or two sentences, under 60 words")
    personality: Text(1000) = Field(description="Traits, an ideal, a bond and a flaw, under 80 words")


class BackstoryRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    pronouns: str = Field("", max_length=30)
    race_id: str
    class_id: str
    alignment: str = ""
    notes: str = Field("", max_length=1000, description="Anything the player wants included")


def _lore_for(store: WorldStore, entity_id: str) -> str:
    for e in store.list_lore(include_undiscovered=True):
        if e["entity_id"] == entity_id:
            return e["body"][:900]
    return ""


async def draft_backstory(llm: LLMService, store: WorldStore, req: BackstoryRequest) -> BackstoryDraft:
    race = store.get_entity(req.race_id)
    klass = store.get_entity(req.class_id)
    if not race or not klass:
        raise KeyError("race or class")
    ov = store.get_meta("overview") or {}
    start = store.get_meta("start") or {}
    town = store.get_entity(start.get("settlement_id", "")) if start else None
    town_txt = f"## {town['name']} (where the adventure begins)\n{_lore_for(store, town['id'])}" if town else ""
    settings: dict[str, Any] = store.get_meta("settings") or {}
    messages = [
        {
            "role": "system",
            "content": (
                "You write backstories for player characters in a tabletop roleplaying game. Root every detail in "
                "the world's established lore below, leave room for the player to grow, and avoid making the "
                f"character the chosen one. Content rating: {settings.get('content_rating', 'teen')}. "
                "Reply with a single JSON object matching the schema."
            ),
        },
        {
            "role": "user",
            "content": (
                f"WORLD: {ov.get('name', '')} - {ov.get('tagline', '')}\n{(ov.get('premise') or '')[:700]}\n\n"
                f"## {race['name']} (people)\n{_lore_for(store, race['id'])}\n\n"
                f"## {klass['name']} (class)\n{_lore_for(store, klass['id'])}\n\n{town_txt}\n\n"
                f"CHARACTER: {req.name}"
                f"{f' ({req.pronouns})' if req.pronouns else ''}, a {race['name']} {klass['name']}"
                f"{f', {req.alignment}' if req.alignment else ''}.\n"
                f"{f'The player wants: {req.notes}' if req.notes else ''}\n\n"
                "Write their backstory, appearance and personality, and explain why they have just arrived in the "
                "starting town."
            ),
        },
    ]
    return await llm.generate_json("dm", BackstoryDraft, messages)
