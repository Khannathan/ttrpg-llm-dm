"""A class's ability book: see every spell and ability, and tweak them within the balance curve.

The DM model drafts a class's abilities (app/characters/powers.py). Here the player can
read all of them, locked ones included, with the numbers the game would use, and change
them: rename, rewrite, move to another level, pick another effect, tier, area or
condition, add or remove. The limits are the same ones the generator is held to:

- a tier can't be higher than the class can reach at that level (tier 1 at levels 1-2,
  2 at 3-4 ... for full casters; half casters and weapon classes climb half as fast),
- every class keeps an at-will damaging ability at level 1, and full casters a level 1
  spell to spend their slots on,
- stunning needs tier 2 or more, and conditions ride only on damaging abilities,
- at most 12 abilities.

Dice, DCs and costs are never typed in: the code works them out from effect and tier,
so a tweak can change what an ability is but not make it stronger than its tier.
"""

from __future__ import annotations

from app.llm.structured import job as llm_job

from typing import Any

from app.characters.powers import ClassAbilities, _messages
from app.llm.structured import LLMService
from app.rules import abilities as abl
from app.rules.leveling import proficiency_for
from app.rules.levels import first_level
from app.storage.world_store import WorldStore

MAX_ABILITIES = 12
DAMAGING = ("attack", "blast", "strike")
AREA_EFFECTS = ("blast", "heal", "shield")


class BookError(ValueError):
    pass


def tier_cap(role: str) -> dict[int, int]:
    kind = abl.caster_kind(role) or "full"
    return {lvl: abl.max_tier(lvl, kind) for lvl in range(1, 11)}


def limits(role: str) -> dict[str, Any]:
    return {
        "max_tier": tier_cap(role),
        "effects": list(abl.EFFECTS),
        "area_effects": list(AREA_EFFECTS),
        "conditions": list(abl.RIDER_CONDITIONS),
        "condition_effects": list(DAMAGING),
        "max_abilities": MAX_ABILITIES,
        "full_caster": abl.caster_kind(role) == "full",
    }


def reference_sheet(klass: dict[str, Any], level: int) -> dict[str, Any]:
    """A stand-in hero of this class at the first hero level of rank ``level`` (class data counts in
    ranks 1-10, five hero levels each) with 16 in the key ability, for showing numbers."""
    level = first_level(level)
    d = klass["data"]
    primary = d.get("primary_abilities") or [d.get("key_ability") or "STR"]
    scores = {a: {"score": 10} for a in ("STR", "DEX", "CON", "INT", "WIS", "CHA")}
    scores[primary[0]] = {"score": 16}
    return {
        "level": level,
        "proficiency_bonus": proficiency_for(level),
        "primary_abilities": primary,
        "abilities": scores,
        "class_role": d.get("role", "martial"),
        "pool_name": d.get("resource_name") or "",
    }


def described(
    klass: dict[str, Any], progression: list[dict[str, Any]], ruleset: str, sheet: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Each ability with its numbers: for ``sheet`` if given (at its level), else a reference hero."""
    out = []
    for a in progression:
        hero = sheet if sheet else reference_sheet(klass, int(a["level"]))
        out.append({**a, "summary": abl.summary(a, hero, ruleset)})
    return out


def check(role: str, drafts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate a tweaked list strictly (with a message the player can act on), then build it."""
    if not drafts:
        raise BookError("A class needs at least one ability")
    if len(drafts) > MAX_ABILITIES:
        raise BookError(f"A class can have at most {MAX_ABILITIES} abilities")
    caps = tier_cap(role)
    seen: set[str] = set()
    for d in drafts:
        name = " ".join(str(d.get("name") or "").split())
        if not name:
            raise BookError("Every ability needs a name")
        if name.lower() in seen:
            raise BookError(f"Two abilities are called {name}")
        seen.add(name.lower())
        try:
            level, tier = int(d.get("level", 1)), int(d.get("tier", 0))
        except (TypeError, ValueError) as exc:
            raise BookError(f"{name}: level and tier must be numbers") from exc
        if not 1 <= level <= 10:
            raise BookError(f"{name}: level must be 1 to 10 (hero levels 1 to {first_level(10)})")
        if not 0 <= tier <= caps[level]:
            raise BookError(
                f"{name}: at hero level {first_level(level)} this class can reach tier {caps[level]} at most"
            )
        effect = d.get("effect")
        if effect not in abl.EFFECTS:
            raise BookError(f"{name}: unknown effect {effect}")
        cond = d.get("condition") or None
        if cond and cond != "none":
            if effect not in DAMAGING:
                raise BookError(f"{name}: only damaging abilities can leave a condition")
            if cond == "stunned" and tier < 2:
                raise BookError(f"{name}: stunning needs tier 2 or more")
    if not any(int(d["level"]) == 1 and int(d["tier"]) == 0 and d["effect"] in DAMAGING for d in drafts):
        raise BookError("Keep one at-will (tier 0) attack, blast or strike at level 1")
    if abl.caster_kind(role) == "full" and not any(int(d["level"]) == 1 and int(d["tier"]) >= 1 for d in drafts):
        raise BookError("This class spends spell slots from level 1, so it needs a tier 1 ability at level 1")
    return abl.build_progression(role, drafts)


def sync_characters(store: WorldStore, class_id: str) -> int:
    """Give every hero and companion of the class the class's current list. Returns how many changed."""
    from app.play.session import _save_character
    from app.characters.powers import progression_of, ruleset_of

    n = 0
    for c in store.list_characters():
        if (c.get("class") or {}).get("id") != class_id or "powers" not in c:
            continue
        abl.refresh_powers(c, progression_of(store, c), ruleset_of(store, c))
        _save_character(store, c)
        n += 1
    return n


def save(store: WorldStore, class_id: str, drafts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    klass = store.get_entity(class_id)
    if not klass or klass["kind"] != "class":
        raise BookError("No such class")
    progression = check(klass["data"].get("role", "martial"), drafts)
    before = {"id": klass["id"], "kind": "class", "name": klass["name"], "data": klass["data"]}
    data = {**klass["data"], "abilities": progression}
    store.put_entity("class", klass["name"], data, entity_id=class_id)
    store.log_edit(
        "update", class_id, f"Changed {klass['name']}'s abilities", before,
        {**before, "data": data},
    )  # fmt: skip
    sync_characters(store, class_id)
    return progression


async def redraft(llm: LLMService, store: WorldStore, class_id: str, guidance: str) -> list[dict[str, Any]]:
    """A fresh list from the DM model, steered by the player. Not saved."""
    klass = store.get_entity(class_id)
    if not klass or klass["kind"] != "class":
        raise BookError("No such class")
    messages = _messages(store, klass)
    if guidance.strip():
        messages[-1]["content"] += f"\n\nThe player asks: {guidance.strip()[:600]}"
    with llm_job("drafts"):
        drafts = await llm.generate_json("dm", ClassAbilities, messages)
    return abl.build_progression(klass["data"].get("role", "martial"), [a.model_dump(mode="json") for a in drafts.abilities])
