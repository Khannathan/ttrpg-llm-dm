"""Generating a class's spells and abilities, once per world, with the DM model.

They're made the first time a character of that class needs them (creating a hero,
meeting a companion, starting play with a hero made before version 2), so building a
world stays as fast as before and play never has to load the world-building model.
"""

from __future__ import annotations

from app.llm.structured import job as llm_job

import logging
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from app.domain import ClampedInt
from app.llm.client import LLMError
from app.llm.structured import LLMService
from app.rules import abilities as abl
from app.storage.world_store import WorldStore
from app.worldgen.schemas import LooseEnum, Short, Text

log = logging.getLogger(__name__)


class EffectKind(str, Enum):
    attack = "attack"
    blast = "blast"
    heal = "heal"
    shield = "shield"
    strike = "strike"
    utility = "utility"


class ConditionKind(str, Enum):
    none = "none"
    poisoned = "poisoned"
    frightened = "frightened"
    blinded = "blinded"
    restrained = "restrained"
    prone = "prone"
    stunned = "stunned"
    burning = "burning"


class AbilityDraft(BaseModel):
    name: Short
    level: ClampedInt(1, 10, "Character level when it's learned")
    effect: LooseEnum(EffectKind) = Field(
        description="attack: spell attack roll; blast: foes save for damage; heal; shield: ward of temporary HP; "
        "strike: a weapon blow with extra damage; utility: no damage, the story decides"
    )
    tier: ClampedInt(0, 5, "Power: 0 at will, 1 minor, 3 major, 5 legendary")
    area: bool = Field(description="True if it affects several foes or the whole party")
    condition: LooseEnum(ConditionKind) = Field(
        description="A condition it can inflict on foes it hits, or none"
    )
    description: Text(240) = Field(description="One sentence of flavour: what it looks and feels like")


class ClassAbilities(BaseModel):
    abilities: list[AbilityDraft] = Field(min_length=6, max_length=10)


ROLE_HINT = {
    "caster": "mostly spells that damage, with one or two shields and utilities",
    "support": "healing, shields and a few damaging prayers or songs",
    "hybrid": "weapon strikes empowered by magic, a heal or shield, one blast",
    "martial": "weapon techniques (strike), a second-wind style heal, a defensive stance, one sweeping attack",
    "skirmisher": "precise strikes, evasive shields, a utility trick, one area attack",
}


def _messages(store: WorldStore, klass: dict[str, Any]) -> list[dict[str, str]]:
    ov = store.get_meta("overview") or {}
    d = klass.get("data", {})
    role = d.get("role", "martial")
    feats = "; ".join(f"{f['name']}: {f['description']}" for f in d.get("features", []))
    return [
        {
            "role": "system",
            "content": "You design class abilities for a tabletop roleplaying game. Names and flavour must fit the "
            "world. The game's code sets all numbers from the effect and tier you pick. Reply with one JSON object.",
        },
        {
            "role": "user",
            "content": f"WORLD: {ov.get('name', '')} - {ov.get('tagline', '')}\n"
            f"CLASS: {klass['name']} ({role}). {(d.get('description') or '')[:500]}\n"
            f"Power source: {d.get('magic_source') or 'training and grit'}. Features: {feats[:500]}\n\n"
            f"List 8 abilities for this class from level 1 to 10: {ROLE_HINT.get(role, '')}. "
            "Give one tier 0 ability at level 1 that can be used at will. Tiers rise with level: "
            "at most tier 1 by level 2, 2 by level 4, 3 by level 6, 4 by level 8, 5 by level 10. "
            "Two or three damaging abilities may leave foes with a condition that fits their flavour; "
            "the rest use none.",
        },
    ]


async def ensure_class_powers(llm: LLMService, store: WorldStore, class_id: str) -> list[dict[str, Any]]:
    """The class's progression, generating and saving it the first time."""
    klass = store.get_entity(class_id)
    if not klass:
        return []
    data = klass["data"]
    if data.get("abilities"):
        return data["abilities"]
    role = data.get("role", "martial")
    try:
        with llm_job("drafts"):
            drafts = await llm.generate_json("dm", ClassAbilities, _messages(store, klass))
        progression = abl.build_progression(role, [a.model_dump(mode="json") for a in drafts.abilities])
    except LLMError as exc:
        log.warning("Couldn't generate abilities for %s, using defaults: %s", klass["name"], exc)
        progression = abl.default_progression(role)
    if "free_rein" in ((store.get_meta("settings") or {}).get("addons") or []):
        from app.characters import fr_cards

        with llm_job("drafts"):
            progression = await fr_cards.design_cards(llm, store, klass, progression)
    store.put_entity("class", klass["name"], {**data, "abilities": progression}, entity_id=class_id)
    store.log_event("class_abilities", {"class_id": class_id, "count": len(progression)})
    return progression


def progression_of(store: WorldStore, sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """The hero's whole list: their class's abilities plus their subclass's, if they have one."""
    from app.characters.subclass import merged

    klass = store.get_entity(sheet["class"]["id"]) or {"data": {}}
    # Keep the pool's name in step with the class (a player may rename it in the editor).
    sheet["pool_name"] = klass["data"].get("resource_name") or sheet.get("pool_name") or ""
    base = klass["data"].get("abilities") or abl.default_progression(sheet.get("class_role") or "martial")
    return merged(base, store, sheet)


def ruleset_of(store: WorldStore, sheet: dict[str, Any]) -> str:
    return sheet.get("ruleset") or (store.get_meta("settings") or {}).get("ruleset", "5e_like")


async def setup_powers(llm: LLMService, store: WorldStore, sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """Give a sheet its known abilities and resources (generating the class's list if needed)."""
    await ensure_class_powers(llm, store, sheet["class"]["id"])
    from app.characters import card_names

    await card_names.ensure(llm, store, sheet["class"]["id"])  # the class's own names for its gimmick cards
    if "free_rein" in ((store.get_meta("settings") or {}).get("addons") or []):
        from app.characters import fr_pool

        with llm_job("drafts"):
            await fr_pool.ensure(llm, store, sheet["class"]["id"])  # free rein: the class's own cards
    card_names.sync(store, sheet)
    progression = progression_of(store, sheet)  # the class's list (or the defaults) plus any subclass
    return abl.refresh_powers(sheet, progression, ruleset_of(store, sheet), rest="resources" not in sheet)


def upgrade_pool(store: WorldStore, sheet: dict[str, Any]) -> bool:
    """Saves from before technique pools: give the class's pool now (full). True if changed."""
    if "powers" not in sheet or not abl.has_pool(sheet) or (sheet.get("resources") or {}).get("pool"):
        return False
    abl.refresh_powers(sheet, progression_of(store, sheet), ruleset_of(store, sheet))
    return True
