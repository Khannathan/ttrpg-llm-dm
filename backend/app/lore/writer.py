"""AI help for the codex: expand an entry, or write a new one from the player's request.

Both return a *draft*. Nothing is saved until the player accepts it, so the model can't
quietly rewrite the world. Drafts use the DM model, which is the one loaded during play,
so asking for lore mid-session doesn't force a model swap.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from app.llm.structured import LLMService
from app.storage.world_store import WorldStore
from app.worldgen.schemas import Short, Text

# Categories a player can file entries under (the generated ones plus their own notes).
CATEGORIES = [
    "world", "history", "legend", "deity", "race", "class", "region", "faction",
    "settlement", "location", "npc", "rumor", "item", "status", "flora", "fauna", "boss", "player",
]  # fmt: skip

CONTEXT_CHARS = 5000


class LoreDraft(BaseModel):
    title: Short = Field(description="Title of the codex entry")
    body: Text(5000) = Field(
        description="The entry in simple markdown: paragraphs, **bold** labels, '- ' bullet lists"
    )


def _world_brief(store: WorldStore) -> str:
    ov = store.get_meta("overview") or {}
    settings = store.get_meta("settings") or {}
    return (
        f"World: {ov.get('name', 'Unnamed')} - {ov.get('tagline', '')}\n"
        f"Genre: {settings.get('genre', 'fantasy')}; tone: {settings.get('tone', '')}; "
        f"magic: {settings.get('magic_level', '')}; technology: {settings.get('tech_level', '')}.\n"
        f"{(ov.get('premise') or '')[:900]}"
    )


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower())


def related_entries(store: WorldStore, text: str, exclude: str | None = None, limit: int = 6) -> list[dict[str, Any]]:
    """Codex entries whose titles appear in ``text``: the facts the model must stay consistent with."""
    haystack = _norm(text)
    hits = []
    for entry in store.list_lore(include_undiscovered=True):
        if entry["id"] == exclude or entry["category"] == "world":
            continue
        title = _norm(entry["title"])
        if len(title) >= 3 and re.search(rf"\b{re.escape(title)}\b", haystack):
            hits.append(entry)
    return hits[:limit]


def _context(store: WorldStore, text: str, exclude: str | None = None) -> str:
    parts = []
    used = 0
    for e in related_entries(store, text, exclude):
        chunk = f"## {e['title']} ({e['category']})\n{e['body'][:900]}"
        if used + len(chunk) > CONTEXT_CHARS:
            break
        parts.append(chunk)
        used += len(chunk)
    return "\n\n".join(parts) or "(no related entries)"


def _system(store: WorldStore) -> str:
    settings = store.get_meta("settings") or {}
    rating = settings.get("content_rating", "teen")
    return (
        "You are the lore keeper of a tabletop roleplaying world. You write codex entries that are vivid, "
        "concrete and consistent with everything already established. Never contradict the existing facts "
        "you are given; build on them. Invent new names only when needed, and make them fit the world. "
        f"Content rating: {rating}. Reply with a single JSON object matching the schema.\n\n"
        + _world_brief(store)
    )


async def expand_entry(llm: LLMService, store: WorldStore, lore_id: str, instruction: str = "") -> LoreDraft:
    entry = store.get_lore(lore_id)
    if entry is None:
        raise KeyError(lore_id)
    ask = instruction.strip() or "Add more depth: history, notable details, and hooks an adventurer could follow."
    messages = [
        {"role": "system", "content": _system(store)},
        {
            "role": "user",
            "content": (
                f"RELATED ENTRIES:\n{_context(store, entry['title'] + ' ' + entry['body'], exclude=lore_id)}\n\n"
                f"ENTRY TO EXPAND ({entry['category']}):\n# {entry['title']}\n{entry['body']}\n\n"
                f"TASK: Rewrite this entry, keeping every existing fact and its formatting, and expand it. {ask} "
                "Keep the same title unless asked to change it. About 150-400 words."
            ),
        },
    ]
    draft = await llm.generate_json("dm", LoreDraft, messages)
    if not draft.title.strip():
        draft.title = entry["title"]
    return draft


async def write_entry(llm: LLMService, store: WorldStore, request: str, category: str = "player") -> LoreDraft:
    messages = [
        {"role": "system", "content": _system(store)},
        {
            "role": "user",
            "content": (
                f"RELATED ENTRIES:\n{_context(store, request)}\n\n"
                f"TASK: The player asks for a new codex entry ({category}): \"{request.strip()}\". "
                "Write it as a new part of this world that fits what already exists. About 150-350 words."
            ),
        },
    ]
    return await llm.generate_json("dm", LoreDraft, messages)
