"""Classes the player makes for their own hero.

The player describes an idea in a sentence; the DM model drafts a class in the same shape
the world builder uses (name, story, role, key ability, magic, features). The player can
change anything, then saving runs the form through the editor's checks, so the role picks
a tested template for hit die, saves and armor exactly as for the world's own classes.
Spells and abilities are written from the balance templates the first time the class is
played (see app/characters/powers.py), so a player class is no stronger than any other.

A player class is marked ``created_by: "player"``: it shows in the creator for later
heroes, but companions never pick it, so it stays the player's own.
"""

from __future__ import annotations

from app.llm.structured import job as llm_job

from typing import Any

from pydantic import BaseModel, Field

from app.editor import edit
from app.editor.fields import EditError
from app.llm.structured import LLMService
from app.storage.world_store import WorldStore
from app.worldgen import schemas as sc

PLAYER = "player"


class ClassIdea(BaseModel):
    concept: str = Field(min_length=3, max_length=400, description="The player's idea in a sentence or two")


def is_player_class(klass: dict[str, Any]) -> bool:
    return (klass.get("data") or {}).get("created_by") == PLAYER


def world_classes(store: WorldStore) -> list[dict[str, Any]]:
    """The world's own classes, without any the player made. Companions pick from these."""
    return [c for c in store.list_entities("class") if not is_player_class(c)] or store.list_entities("class")


def _world_context(store: WorldStore) -> str:
    ov = store.get_meta("overview") or {}
    settings = store.get_meta("settings") or {}
    lines = [
        f"WORLD: {ov.get('name', '')} - {ov.get('tagline', '')}",
        (ov.get("premise") or "")[:700],
    ]
    lines.append(
        f"Genre: {settings.get('genre', 'fantasy')}; tone: {settings.get('tone', '')}; "
        f"magic: {settings.get('magic_level', 'medium')}; technology: {settings.get('tech_level', '')}"
    )
    classes = [c["name"] for c in store.list_entities("class")]
    if classes:
        lines.append(f"Existing classes (make something different): {', '.join(classes[:16])}")
    return "\n".join(x for x in lines if x)


async def draft_class(llm: LLMService, store: WorldStore, idea: ClassIdea) -> dict[str, Any]:
    """A draft class for the creator's form. Nothing is saved."""
    settings = store.get_meta("settings") or {}
    messages = [
        {
            "role": "system",
            "content": (
                "You design character classes for a tabletop roleplaying game. Turn the player's idea into a class "
                "that fits the world below: give it a fitting name, a short description rooted in the world, a role, "
                "the ability it relies on most, a one- or two-word name for the reserve its combat techniques draw on (like Grit, Ki or Fury; empty for a pure spellcaster), and 2-3 signature features. Features describe what the character can "
                "do in the story; keep them grounded, not world-breaking. Also pick the deck gimmick that fits it best "
                "from this list (its id), and one word the class uses for that gimmick's resource:\n" + _gimmicks() + "\n"
                f"Content rating: {settings.get('content_rating', 'teen')}. "
                "Reply with a single JSON object matching the schema."
            ),
        },
        {
            "role": "user",
            "content": f"{_world_context(store)}\n\nTHE PLAYER'S IDEA: {idea.concept.strip()}",
        },
    ]
    with llm_job("drafts"):
        result = await llm.generate_json("dm", sc.CharClass, messages)
    out = result.model_dump(mode="json")
    if not out.get("uses_magic"):
        out["magic_source"] = ""
    out = _with_gimmick(out)
    keys = ("name", "description", "role", "key_ability", "uses_magic", "magic_source", "resource_name", "features",
            "gimmick", "gimmick_word", "gimmick_lanes")  # fmt: skip
    return {k: out.get(k) for k in keys}


def _gimmicks() -> str:
    from app.play.cards import gimmicks as gm

    return gm.menu()


def _with_gimmick(form: dict[str, Any]) -> dict[str, Any]:
    """The class's deck gimmick checked: the model's (or player's) pick when it's a real one,
    else one that fits its role. A player's class may share a gimmick with a world class."""
    from app.play.cards import gimmicks as gm

    return gm.assign([form])[0]


def save_class(store: WorldStore, form: dict[str, Any]) -> dict[str, Any]:
    """Check and save the player's class. Raises EditError with a message for the player."""
    taken = {c["name"].strip().lower() for c in store.list_entities("class")}
    if str(form.get("name") or "").strip().lower() in taken:
        raise EditError("A class with that name already exists in this world")
    features = [f for f in (form.get("features") or []) if isinstance(f, dict) and str(f.get("name") or "").strip()]
    if not features:
        raise EditError("Give your class at least one feature")
    picked = _with_gimmick(form)
    gimmick = {k: picked[k] for k in ("gimmick", "gimmick_word", "gimmick_lanes")}
    return edit.create(store, "class", {**form, "features": features}, {"created_by": PLAYER, **gimmick})
