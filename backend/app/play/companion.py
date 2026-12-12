"""AI companions: who they are, how much they like you, and when they walk away.

The DM model writes a companion (name, people, calling, personality, a goal of their own,
what they approve of and what they can't stand). The code builds their sheet exactly as
it does for the player, keeps their approval as a number, and decides when they warn
you or leave. In play the DM voices them and says how each scene sits with them, as a
small number. Since rework stage 14 that number is ignored: approval moves by deeds the
game records (``play/approval.py``).

Companions are stored as characters with ``owner = "ai"``. Up to two travel at once.
With two, each also has a view of the other (a "bond", -100 to 100) that the DM nudges
the same way: two who can't stand each other clash, and one will eventually walk.

Each companion arrives with a personal quest, written with them in the same call. It
stays hidden until a camp scene at a long rest brings it up; finishing it earns their
devotion and an heirloom.
"""

from __future__ import annotations

import random
from typing import Any

from pydantic import BaseModel, Field

from app.characters.homebrew import world_classes
from app.domain import Alignment
from app.llm.structured import LLMService
from app.play.dm import CompanionReaction, FoundItem, system_prompt
from app.rules.character import (
    ABILITIES,
    SKILLS,
    STANDARD_ARRAY,
    CharacterChoices,
    build_sheet,
)
from app.characters.powers import setup_powers
from app.rules.items import starting_kit
from app.characters.subclass import companion_pick
from app.rules.leveling import XP_TABLE, auto_level
from app.storage.world_store import WorldStore
from app.worldgen import names as nm
from app.worldgen.pipeline import NameMatcher
from app.worldgen.schemas import AlignmentField, Short, Text

MAX_COMPANIONS = 2
APPROVAL_STEP = 3  # each point the DM gives moves approval this much
WARN_AT = -40
LEAVE_AT = -75
BOND_STEP = 5  # each point of toward_other moves a bond this much
CLASH_AT = -50  # one of them says it's them or me
SPLIT_AT = -80  # and then one of them goes
QUEST_APPROVAL = 25  # finishing their personal quest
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
    quest_title: Short = Field(description="A name for the task their goal needs")
    quest_steps: list[Short] = Field(
        min_length=1, max_length=3, description="1-3 concrete steps toward their goal"
    )
    keepsake: FoundItem = Field(
        description="An heirloom they will give the player once their goal is done"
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
    known: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write a would-be companion who lives here and build their sheet. Saved as a candidate.
    ``known``: someone the player already knows ({name, people, story}), such as a squire
    who asks to join; the DM writes them up under that name."""
    races = [
        r for r in store.list_entities("race") if r["data"].get("playable", True)
    ] or store.list_entities("race")
    classes = world_classes(store)  # never a class the player made for their own hero
    local_races = {r for r in settlement["data"].get("race_ids", [])}
    pool = nm.names_by_race(store, random.Random(), [r for r in races if r["id"] in local_races] or races[:3], 2)
    names = "; ".join(f"{race}: {', '.join(ns)}" for race, ns in pool.items() if ns)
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
                + (
                    f" This is {known['name']}, a {known.get('people', '')} who has served the player as a "
                    f"squire: {known.get('story', '')} Keep that name and people; they now ask to fight beside "
                    "the player as an equal."
                    if known
                    else (f" Name them from this list, matching their people: {names}." if names else "")
                )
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
    if known:
        race = next((r for r in races if r["name"].lower() == str(known.get("people", "")).lower()), race)
    choices = CharacterChoices(
        name=(known or {}).get("name") or draft.name.strip()[:60] or "Wanderer",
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
    from app.play.cards import style

    style.fit(store, sheet)  # card-fight worlds count HP on the card scale
    level = min(int(player.get("level", 1)), len(XP_TABLE))
    if level > 1:  # catch up to the player with average hit points and sensible increases
        sheet["xp"] = XP_TABLE[level - 1]
        auto_level(sheet, klass, level)
    companion_pick(store, sheet, [player])  # at level 3+ they follow a path (or get one at the next rest)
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
            "quest": {
                "title": draft.quest_title,
                "steps": draft.quest_steps,
                "keepsake": draft.keepsake.model_dump(mode="json"),
            },
            "bonds": {},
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


def bond_word(value: int) -> str:
    for floor, label in ((50, "close to"), (15, "fond of"), (-14, "neutral toward"), (-49, "wary of")):
        if value >= floor:
            return label
    return "at odds with"


def companion_brief(c: dict[str, Any], others: list[dict[str, Any]] | None = None) -> str:
    comp = c["companion"]
    bonds = "".join(
        f" They are {bond_word(comp.get('bonds', {}).get(o['id'], 0))} {o['name']}." for o in others or []
    )
    return (
        f"COMPANION: {c['name']} ({c.get('pronouns') or 'they/them'}), {c['race']['name']} {c['class']['name']}, "
        f"{c.get('alignment', '')}. HP {c['hp']}/{c['max_hp']}. Voice: {comp['voice']}. "
        f"Personality: {(c.get('personality') or '')[:240]}\n"
        f"Their goal: {comp['goal']}\nApproves of: {'; '.join(comp['likes'])}. Can't stand: {'; '.join(comp['dislikes'])}.\n"
        f"Feeling toward the player: {mood(comp['approval'])} ({comp['approval']} of 100)."
        + (" They have warned the player they may leave." if comp.get("warned") else "")
        + bonds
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


def initial_bond(a: dict[str, Any], b: dict[str, Any]) -> int:
    """Where two companions start: kindred alignments get on, opposed ones bristle."""
    ga, gb = _axis(a.get("alignment", "")), _axis(b.get("alignment", ""))
    score = 10 if ga == gb else -25 if {ga, gb} == {"good", "evil"} else 0
    la, lb = _law(a.get("alignment", "")), _law(b.get("alignment", ""))
    if {la, lb} == {"lawful", "chaotic"}:
        score -= 10
    return score


def _axis(alignment: str) -> str:
    return "good" if "good" in alignment else "evil" if "evil" in alignment else "neutral"


def _law(alignment: str) -> str:
    return "lawful" if "lawful" in alignment else "chaotic" if "chaotic" in alignment else "neutral"


def apply_bond(c: dict[str, Any], other: dict[str, Any], points: int) -> dict[str, bool]:
    """Move how c sees the other companion. Returns whether they clash or split now."""
    bonds = c["companion"].setdefault("bonds", {})
    before = bonds.get(other["id"], initial_bond(c, other))
    after = max(-100, min(100, before + points * BOND_STEP))
    bonds[other["id"]] = after
    clashed = c["companion"].setdefault("clashed", [])
    out = {"clash": False, "split": False}
    if after <= SPLIT_AT:
        out["split"] = True
    elif after <= CLASH_AT and other["id"] not in clashed:
        clashed.append(other["id"])
        out["clash"] = True
    elif after > CLASH_AT + 15 and other["id"] in clashed:
        clashed.remove(other["id"])
    return out


def personal_quest(c: dict[str, Any]) -> dict[str, Any]:
    """Their personal quest as drafted, or one made from their goal for older companions."""
    q = c["companion"].get("quest") or {}
    return {
        "title": q.get("title") or f"{c['name']}'s goal",
        "steps": [s for s in q.get("steps") or [] if s][:3] or [c["companion"]["goal"][:80]],
        "keepsake": q.get("keepsake"),
    }
