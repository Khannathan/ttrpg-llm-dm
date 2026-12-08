"""Subclasses: a path within a class, chosen at level 3 and written when it's needed.

At level 3 a hero picks a subclass of their class. They can take one that already exists
in the world (made by an earlier hero) or describe an idea and have the DM model draft a
new one: a name, a short description, two features and three abilities. The player can
change the words; the abilities go through the same balance curve as every class ability
(app/characters/book.py), arrive between levels 3 and 10, and add to the class's list
rather than replace it, so a subclass widens what a hero can do without raising the
numbers of any one ability. Spell slots and points are unchanged.

A subclass is an entity of kind "subclass" with ``class_id``. A hero keeps
``subclass: {id, name}`` on their sheet, and ``progression_of`` merges its abilities in.
Companions take one too when they reach level 3: a path that already exists for their
class if there is one (preferring one nobody in the party follows), otherwise the DM
drafts one from the companion's own character at the next long rest.
"""

from __future__ import annotations

from app.llm.structured import job as llm_job

import logging
import random
from typing import Any

from pydantic import BaseModel, Field

from app.characters.powers import AbilityDraft
from app.editor import edit
from app.editor.fields import EditError
from app.llm.client import LLMError
from app.llm.structured import LLMService
from app.rules import abilities as abl
from app.rules import levels as lv
from app.storage.world_store import WorldStore
from app.worldgen.schemas import Para, Short, Trait

log = logging.getLogger(__name__)

SUBCLASS_LEVEL = 3  # the rank (see rules.levels): abilities in the data use ranks 3-10
SUBCLASS_HERO_LEVEL = lv.first_level(SUBCLASS_LEVEL)  # the hero level it opens at: 11
ABILITY_COUNT = 3
MAX_FEATURES = 3


class SubclassError(ValueError):
    pass


class SubclassIdea(BaseModel):
    concept: str = Field("", max_length=400, description="The player's idea; empty lets the DM choose")


class SubclassDraft(BaseModel):
    name: Short
    description: Para = Field(description="2-3 sentences: what sets this path apart within the class")
    features: list[Trait] = Field(min_length=2, max_length=2, description="Two signature features")
    abilities: list[AbilityDraft] = Field(
        min_length=3, max_length=3, description="Three abilities learned at levels 3 to 10"
    )


def subclasses_of(store: WorldStore, class_id: str) -> list[dict[str, Any]]:
    return [s for s in store.list_entities("subclass") if s["data"].get("class_id") == class_id]


def due(sheet: dict[str, Any]) -> bool:
    """Whether this hero has reached the level for a subclass and hasn't chosen one."""
    return int(sheet.get("level", 1)) >= SUBCLASS_HERO_LEVEL and not sheet.get("subclass")


def build(role: str, drafts: list[dict[str, Any]], strict: bool = False) -> list[dict[str, Any]]:
    """Subclass abilities on the class's balance curve, from level 3 up, with their own ids.

    With ``strict`` (the player's own edits) a value past a limit is refused with a message;
    otherwise (the model's draft) it is pulled back inside the limit.
    """
    kind = abl.caster_kind(role) or "full"
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for d in drafts[:ABILITY_COUNT]:
        name = " ".join(str(d.get("name") or "").split())[:60]
        try:
            level, tier = int(d.get("level") or SUBCLASS_LEVEL), int(d.get("tier") or 0)
        except (TypeError, ValueError) as exc:
            raise SubclassError(f"{name or 'An ability'}: level and tier must be numbers") from exc
        effect = d.get("effect") if d.get("effect") in abl.EFFECTS else "utility"
        cond = getattr(d.get("condition"), "value", d.get("condition"))
        if strict:
            if not name:
                raise SubclassError("Every ability needs a name")
            if name.lower() in seen:
                raise SubclassError(f"Two abilities are called {name}")
            if not SUBCLASS_LEVEL <= level <= 10:
                raise SubclassError(
                    f"{name}: subclass abilities arrive between levels {SUBCLASS_HERO_LEVEL} and {lv.first_level(10)}"
                )
            cap = abl.max_tier(level, kind)
            if not 0 <= tier <= cap:
                raise SubclassError(f"{name}: at level {lv.first_level(level)} this class can reach tier {cap} at most")
            if cond == "stunned" and tier < 2:
                raise SubclassError(f"{name}: stunning needs tier 2 or more")
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        level = max(SUBCLASS_LEVEL, min(10, level))
        tier = max(0, min(tier, abl.max_tier(level, kind)))
        out.append(
            {
                "id": f"sub-{abl._slug(name)}",
                "name": name,
                "level": level,
                "kind": abl._kind_for(role, effect),
                "effect": effect,
                "tier": tier,
                "area": bool(d.get("area")) and effect in ("blast", "heal", "shield"),
                "condition": abl._condition(cond, effect, tier),
                "description": " ".join(str(d.get("description") or "").split())[:300],
                "source": "subclass",
            }
        )
    return sorted(out, key=lambda a: a["level"])


def _messages(store: WorldStore, klass: dict[str, Any], idea: str) -> list[dict[str, str]]:
    ov = store.get_meta("overview") or {}
    d = klass["data"]
    role = d.get("role", "martial")
    have = [a["name"] for a in d.get("abilities") or []]
    others = [s["name"] for s in subclasses_of(store, klass["id"])]
    return [
        {
            "role": "system",
            "content": "You design subclasses for a tabletop roleplaying game: a specialised path within a class, "
            "chosen at level 3. Names and flavour must fit the world. The game's code sets all numbers from the "
            "effect and tier you pick. Reply with one JSON object.",
        },
        {
            "role": "user",
            "content": f"WORLD: {ov.get('name', '')} - {ov.get('tagline', '')}\n"
            f"CLASS: {klass['name']} ({role}). {(d.get('description') or '')[:500]}\n"
            f"Power source: {d.get('magic_source') or 'training and grit'}.\n"
            f"The class already has: {', '.join(have[:12]) or 'nothing yet'}.\n"
            + (f"Existing subclasses (make something different): {', '.join(others)}.\n" if others else "")
            + (f"THE PLAYER'S IDEA: {idea.strip()[:400]}\n" if idea.strip() else "")
            + "\nWrite one subclass with two features and three new abilities (not copies of the class's), "
            "learned at levels 3, 6 and 9. Tiers rise with level: at most 2 at level 3-4, 3 at 5-6, 4 at 7-8, "
            "5 at 9-10 for spellcasters; weapon classes climb half as fast.",
        },
    ]


async def draft(llm: LLMService, store: WorldStore, class_id: str, idea: str) -> dict[str, Any]:
    """A subclass draft for the player to change. Nothing is saved."""
    klass = store.get_entity(class_id)
    if not klass or klass["kind"] != "class":
        raise SubclassError("No such class")
    with llm_job("drafts"):
        out = await llm.generate_json("dm", SubclassDraft, _messages(store, klass, idea))
    role = klass["data"].get("role", "martial")
    data = out.model_dump(mode="json")
    return {
        "name": data["name"],
        "description": data["description"],
        "features": data["features"],
        "abilities": build(role, data["abilities"]),
    }


def save(store: WorldStore, class_id: str, form: dict[str, Any], made_by: str = "player") -> dict[str, Any]:
    """Check and save a subclass. Raises SubclassError with a message for the player."""
    klass = store.get_entity(class_id)
    if not klass or klass["kind"] != "class":
        raise SubclassError("No such class")
    name = " ".join(str(form.get("name") or "").split())[:80]
    if not name:
        raise SubclassError("Name your subclass")
    if any(s["name"].lower() == name.lower() for s in subclasses_of(store, class_id)):
        raise SubclassError(f"{klass['name']} already has a subclass called {name}")
    features = [
        {"name": str(f.get("name", "")).strip()[:80], "description": str(f.get("description", "")).strip()[:400]}
        for f in form.get("features") or []
        if isinstance(f, dict) and str(f.get("name") or "").strip()
    ][:MAX_FEATURES]
    if not features:
        raise SubclassError("Give your subclass at least one feature")
    drafts = form.get("abilities") or []
    if not drafts:
        raise SubclassError("A subclass needs at least one ability")
    if len(drafts) > ABILITY_COUNT:
        raise SubclassError(f"A subclass has at most {ABILITY_COUNT} abilities")
    abilities = build(klass["data"].get("role", "martial"), drafts, strict=True)
    try:
        return edit.create(
            store,
            "subclass",
            {"name": name, "class_id": class_id, "description": str(form.get("description") or "")[:1500], "features": features},
            {"abilities": abilities, "created_by": made_by},
        )
    except EditError as exc:
        raise SubclassError(str(exc)) from exc


def choose(store: WorldStore, sheet: dict[str, Any], subclass_id: str) -> dict[str, Any]:
    """Give a hero their subclass: features now, abilities as they reach each level."""
    if not due(sheet):
        if sheet.get("subclass"):
            raise SubclassError(f"{sheet['name']} already follows the {sheet['subclass']['name']}")
        raise SubclassError(f"Subclasses open at level {SUBCLASS_HERO_LEVEL}")
    sub = store.get_entity(subclass_id)
    if not sub or sub["kind"] != "subclass" or sub["data"].get("class_id") != sheet["class"]["id"]:
        raise SubclassError("That isn't a subclass of your class")
    sheet["subclass"] = {"id": sub["id"], "name": sub["name"]}
    sheet.setdefault("features", []).extend(
        {"name": f["name"], "description": f["description"], "source": sub["name"]} for f in sub["data"].get("features", [])
    )
    return sub


def merged(class_progression: list[dict[str, Any]], store: WorldStore, sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """The class's abilities plus the hero's subclass abilities, by level."""
    sub_id = (sheet.get("subclass") or {}).get("id")
    sub = store.get_entity(sub_id) if sub_id else None
    extra = (sub or {}).get("data", {}).get("abilities") or []
    return sorted([*class_progression, *extra], key=lambda a: int(a["level"]))


# ---- companions -------------------------------------------------------------------------


def companion_pick(
    store: WorldStore, sheet: dict[str, Any], party: list[dict[str, Any]], rng: random.Random | None = None
) -> dict[str, Any] | None:
    """A companion who has reached level 3 takes an existing path of their class, if any.

    Paths nobody else in the party follows come first. With none to take, the companion is
    marked ``subclass_pending`` and the DM writes them one at the next long rest.
    """
    if not due(sheet):
        return None
    options = subclasses_of(store, sheet["class"]["id"])
    if not options:
        sheet["subclass_pending"] = True
        return None
    taken = {(p.get("subclass") or {}).get("id") for p in party if p.get("id") != sheet.get("id")}
    free = [s for s in options if s["id"] not in taken] or options
    chosen = (rng or random.Random()).choice(free)
    choose(store, sheet, chosen["id"])
    sheet.pop("subclass_pending", None)
    return chosen


async def companion_path(llm: LLMService, store: WorldStore, sheet: dict[str, Any]) -> dict[str, Any] | None:
    """Have the DM write a path for a companion who needs one, from who they are. None on failure."""
    if not sheet.get("subclass_pending") or not due(sheet):
        sheet.pop("subclass_pending", None)
        return None
    c = sheet.get("companion") or {}
    idea = (
        f"A path that suits {sheet['name']}: {(sheet.get('personality') or '')[:200]} "
        f"Their goal: {(c.get('goal') or '')[:150]}"
    )
    try:
        form = await draft(llm, store, sheet["class"]["id"], idea)
        if any(s["name"].lower() == form["name"].lower() for s in subclasses_of(store, sheet["class"]["id"])):
            form["name"] = f"{form['name']} ({sheet['name']})"
        made = save(store, sheet["class"]["id"], form, made_by="companion")
    except (LLMError, SubclassError) as exc:
        log.warning("Couldn't write a subclass for %s, will try at the next rest: %s", sheet.get("name"), exc)
        return None
    choose(store, sheet, made["id"])
    sheet.pop("subclass_pending", None)
    return made
