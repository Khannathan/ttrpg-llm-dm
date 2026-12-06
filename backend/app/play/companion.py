"""AI companions: who they are, how much they like you, and when they walk away.

The DM model writes a companion (name, people, calling, personality, a goal of their own,
what they approve of and what they can't stand). The code builds their sheet exactly as
it does for the player, keeps their approval as a number, and decides when they warn
you or leave. In play the DM voices them and says how each scene sits with them, as a
small number; the code clamps it and keeps the score.

Companions are stored as characters with ``owner = "ai"``. The party keeps a list of
them, so a full party of three (version 2) needs no new storage.
"""

from __future__ import annotations

import random
from typing import Any

from pydantic import BaseModel, Field

from app.domain import Alignment
from app.llm.structured import LLMService
from app.play.dm import CompanionReaction, system_prompt
from app.rules.character import (
    ABILITIES,
    SKILLS,
    STANDARD_ARRAY,
    CharacterChoices,
    build_sheet,
)
from app.characters.powers import setup_powers
from app.rules.items import starting_kit
from app.rules.leveling import XP_TABLE, auto_level
from app.storage.world_store import WorldStore
from app.worldgen.pipeline import NameMatcher
from app.worldgen.schemas import AlignmentField, Short, Text

MAX_COMPANIONS = 1  # version 1; the party list already allows more
APPROVAL_STEP = 3  # each point the DM gives moves approval this much
WARN_AT = -40
LEAVE_AT = -75
MOODS = [
    (60, "devoted"),
    (20, "friendly"),
    (-19, "neutral"),
    (-39, "uneasy"),
    (LEAVE_AT + 1, "unhappy"),
]


class CompanionDraft(BaseModel):
    name: Short
    pronouns: Short = Field(description="e.g. she/her, he/him, they/them")
    race: Short = Field(description="Name of one of the world's peoples")
    character_class: Short = Field(description="Name of one of the world's classes")
    alignment: AlignmentField
    appearance: Text(400)
    personality: Text(500)
    voice: Short = Field(
        description="How they talk, e.g. 'dry, clipped, swears by the sea'"
    )
    backstory: Text(1200)
    goal: Text(300) = Field(
        description="Something they want to achieve that adventuring could help with"
    )
    likes: list[Short] = Field(
        min_length=2, max_length=3, description="Kinds of deeds they approve of"
    )
    dislikes: list[Short] = Field(
        min_length=2, max_length=3, description="Kinds of deeds they can't stand"
    )
    pitch: Text(400) = Field(
        description="What they say when they offer to join the player, in their own voice"
    )


def mood(approval: int) -> str:
    for floor, label in MOODS:
        if approval >= floor:
            return label
    return "leaving"


def _assign_scores(primary: list[str]) -> dict[str, int]:
    order = list(dict.fromkeys([*primary, "CON", "DEX", "WIS", "STR", "CHA", "INT"]))
    return {a: STANDARD_ARRAY[order.index(a)] for a in ABILITIES}


def _pick_skills(primary: list[str], rng: random.Random) -> list[str]:
    fitting = [s for s, ab in SKILLS.items() if ab in primary]
    rng.shuffle(fitting)
    rest = [s for s in SKILLS if s not in fitting]
    rng.shuffle(rest)
    return (fitting + rest)[:3]


async def draft_companion(
    llm: LLMService,
    store: WorldStore,
    player: dict[str, Any],
    settlement: dict[str, Any],
) -> dict[str, Any]:
    """Write a would-be companion who lives here and build their sheet. Saved as a candidate."""
    races = [
        r for r in store.list_entities("race") if r["data"].get("playable", True)
    ] or store.list_entities("race")
    classes = store.list_entities("class")
    local_races = {r for r in settlement["data"].get("race_ids", [])}
    messages = [
        {"role": "system", "content": system_prompt(store)},
        {
            "role": "user",
            "content": (
                f"PLACE: {settlement['name']}. {settlement['data'].get('description', '')[:600]}\n"
                f"PEOPLES: {', '.join(r['name'] + (' (common here)' if r['id'] in local_races else '') for r in races)}\n"
                f"CLASSES: {', '.join(c['name'] + ' (' + c['data'].get('role', '') + ')' for c in classes)}\n"
                f"THE PLAYER: {player['name']}, a {player['race']['name']} {player['class']['name']}, "
                f"{player.get('alignment', '')}.\n\n"
                "TASK: Create an adventurer in this place who would join the player: someone with their own goal "
                "that travelling could serve, firm opinions, and a clear voice. Pick a class that complements the "
                "player's. Their alignment should show in what they like and dislike. They are not a pushover."
            ),
        },
    ]
    draft = await llm.generate_json("dm", CompanionDraft, messages)
    rng = random.Random()
    race = store.get_entity(
        NameMatcher({r["name"]: r["id"] for r in races}).match(draft.race) or ""
    ) or rng.choice(races)
    klass = store.get_entity(
        NameMatcher({c["name"]: c["id"] for c in classes}).match(draft.character_class)
        or ""
    )
    if not klass:
        others = [c for c in classes if c["id"] != player["class"]["id"]] or classes
        klass = rng.choice(others)
    primary = list(klass["data"].get("primary_abilities", [])) or ["STR"]
    alignment = (
        draft.alignment if draft.alignment != Alignment.UNALIGNED else Alignment.N
    )
    choices = CharacterChoices(
        name=draft.name.strip()[:60] or "Wanderer",
        pronouns=draft.pronouns[:30],
        race_id=race["id"],
        class_id=klass["id"],
        alignment=alignment,
        method="standard_array",
        base_scores=_assign_scores(primary),
        skills=_pick_skills(primary, rng),
        appearance=draft.appearance,
        personality=draft.personality,
        backstory=draft.backstory,
    )
    settings = store.get_meta("settings") or {}
    sheet = build_sheet(choices, race, klass, settings.get("ruleset", "5e_like"))
    level = min(int(player.get("level", 1)), len(XP_TABLE))
    if level > 1:  # catch up to the player with average hit points and sensible increases
        sheet["xp"] = XP_TABLE[level - 1]
        auto_level(sheet, klass, level)
    data: dict[str, Any] = {
        "pronouns": choices.pronouns,
        "alignment": alignment.value,
        "ability_method": "standard_array",
        "appearance": draft.appearance,
        "personality": draft.personality,
        "backstory": draft.backstory,
        "location": {
            "settlement_id": settlement["id"],
            "hex": settlement["data"].get("hex"),
        },
        "inventory": [],
        "image_path": None,
        **sheet,
        "companion": {
            "status": "candidate",
            "voice": draft.voice,
            "goal": draft.goal,
            "likes": draft.likes,
            "dislikes": draft.dislikes,
            "pitch": draft.pitch,
            "approval": 10,
            "warned": False,
            "home_id": settlement["id"],
        },
        "kit_given": True,
    }
    starting_kit(data)
    await setup_powers(llm, store, data)
    data["gold"] = 0  # they bring their gear; the purse is the player's
    character_id = store.put_character(choices.name, data, owner="ai")
    return store.get_character(character_id)


def companion_brief(c: dict[str, Any]) -> str:
    comp = c["companion"]
    return (
        f"COMPANION: {c['name']} ({c.get('pronouns') or 'they/them'}), {c['race']['name']} {c['class']['name']}, "
        f"{c.get('alignment', '')}. HP {c['hp']}/{c['max_hp']}. Voice: {comp['voice']}. "
        f"Personality: {(c.get('personality') or '')[:240]}\n"
        f"Their goal: {comp['goal']}\nApproves of: {'; '.join(comp['likes'])}. Can't stand: {'; '.join(comp['dislikes'])}.\n"
        f"Feeling toward the player: {mood(comp['approval'])} ({comp['approval']} of 100)."
        + (" They have warned the player they may leave." if comp.get("warned") else "")
    )


def apply_reaction(c: dict[str, Any], reaction: CompanionReaction) -> dict[str, Any]:
    """Move approval by the DM's verdict. Returns what changed: delta, warned now, left now."""
    comp = c["companion"]
    before = comp["approval"]
    comp["approval"] = max(-100, min(100, before + reaction.approval * APPROVAL_STEP))
    out = {"delta": comp["approval"] - before, "warn": False, "leave": False}
    if comp["approval"] <= LEAVE_AT:
        comp["status"] = "left"
        out["leave"] = True
    elif comp["approval"] <= WARN_AT and not comp.get("warned"):
        comp["warned"] = True
        out["warn"] = True
    elif comp["approval"] > WARN_AT + 15:
        comp["warned"] = False
    return out
