"""The skills, their curve, and the world's materials.

Twelve skills on three templates. Gathering skills take materials from the land, making
skills turn them into things (stage 7), and the two others (Agility, Thieving) are
activities of their own. No skill level ever enters an attack, AC, save, damage or spell
number: skills meet combat only through what they make.

The curve is RuneScape's (the same doubling every ~7 levels, 13 million XP at 99). XP per
action grows with the material's tier, tuned so one skill takes about an hour of play to
reach 30, eight to reach 60 and sixty to reach 99 (see tests/test_skills.py); a world's
``skill_pace`` setting scales it.
"""

from __future__ import annotations

import math
from typing import Any

MAX_LEVEL = 99
TIERS = 6
TIER_LEVEL = [1, 15, 30, 45, 60, 75]  # the level each tier of material needs
TIER_XP = [round(12 * 2.15**t) for t in range(TIERS)]  # XP per success: 12, 26, 56, 119, 256, 551
TIER_PRICE = [1, 3, 8, 20, 50, 120]  # a trader's price for one, in gold
PACK_SLOTS = 28  # stacks a hero can carry (worn gear doesn't count)


def _table() -> list[int]:
    xp, points = [0, 0], 0
    for level in range(1, MAX_LEVEL):
        points += math.floor(level + 300 * 2 ** (level / 7))
        xp.append(points // 4)
    return xp


XP_AT = _table()  # XP_AT[level] = the XP that level starts at


def level_for(xp: float) -> int:
    lo, hi = 1, MAX_LEVEL
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if XP_AT[mid] <= xp:
            lo = mid
        else:
            hi = mid - 1
    return lo


def progress(xp: float) -> dict[str, Any]:
    level = level_for(xp)
    nxt = XP_AT[level + 1] if level < MAX_LEVEL else XP_AT[MAX_LEVEL]
    span = max(1, nxt - XP_AT[level])
    return {
        "level": level,
        "xp": int(xp),
        "next_xp": nxt,
        "pct": 100 if level >= MAX_LEVEL else round(100 * (xp - XP_AT[level]) / span),
    }


def success_chance(level: int, tier: int) -> float:
    """Better than the material asks, the more often each try pays off."""
    return max(0.25, min(0.95, 0.45 + 0.02 * (level - TIER_LEVEL[tier])))


def interval(tier: int) -> float:
    """Seconds per try: harder materials take a little longer."""
    return 3.0 + 0.5 * (tier + 1)


# ---- the twelve -------------------------------------------------------------------------

# terrains: where gathering spots are. "coast": next to the sea. "settlement": in a town.
SKILLS: list[dict[str, Any]] = [
    {"id": "mining", "name": "Mining", "group": "gathering", "material": "metals", "verb": "Mine",
     "item": "{m} ore", "terrains": ["hills", "mountains", "badlands", "desert"], "spot": "vein",
     "text": "Working ore veins in hills and mountains."},
    {"id": "woodcutting", "name": "Woodcutting", "group": "gathering", "material": "woods", "verb": "Cut",
     "item": "{m} logs", "terrains": ["forest", "jungle", "swamp"], "spot": "stand of trees",
     "text": "Felling trees in forests."},
    {"id": "fishing", "name": "Fishing", "group": "gathering", "material": "fish", "verb": "Fish for",
     "item": "Raw {m}", "terrains": ["coast", "swamp"], "spot": "fishing spot",
     "text": "Casting from coasts, rivers and marshes."},
    {"id": "herbalism", "name": "Herbalism", "group": "gathering", "material": "herbs", "verb": "Gather",
     "item": "{m}", "terrains": ["plains", "forest", "jungle", "swamp", "tundra"], "spot": "patch",
     "text": "Foraging plants; what grows depends on the land."},
    {"id": "hunting", "name": "Hunting", "group": "gathering", "material": "beasts", "verb": "Hunt",
     "item": "{m} hide", "terrains": ["forest", "plains", "hills", "tundra", "jungle"], "spot": "game trail",
     "text": "Tracking and trapping game for hides."},
    {"id": "smithing", "name": "Smithing", "group": "making", "material": "metals", "verb": "Smith",
     "text": "Smelting bars and forging at a settlement's anvil."},
    {"id": "cooking", "name": "Cooking", "group": "making", "material": "fish", "verb": "Cook",
     "text": "Cooking at a fire or inn: food that heals."},
    {"id": "crafting", "name": "Crafting", "group": "making", "material": "beasts", "verb": "Craft",
     "text": "Leather, cloth and jewellery."},
    {"id": "alchemy", "name": "Alchemy", "group": "making", "material": "herbs", "verb": "Brew",
     "text": "Brewing potions and oils at a workbench."},
    {"id": "woodworking", "name": "Woodworking", "group": "making", "material": "woods", "verb": "Carve",
     "text": "Carving bows, staves, shields and arrows."},
    {"id": "agility", "name": "Agility", "group": "other", "verb": "Run",
     "terrains": ["settlement", "hills", "mountains"], "spot": "course",
     "text": "Running courses over rooftops and crags. Makes rough country quicker to cross."},
    {"id": "thieving", "name": "Thieving", "group": "other", "verb": "Pick pockets in",
     "terrains": ["settlement"], "spot": "crowd",
     "text": "Lifting purses in towns. Getting caught costs you with the town."},
]  # fmt: skip
SKILL_IDS = [s["id"] for s in SKILLS]

# A world without named materials uses these (the materials step names them for the world).
DEFAULT_MATERIALS: dict[str, list[str]] = {
    "metals": ["Copper", "Iron", "Silver", "Gold", "Mithril", "Adamant"],
    "woods": ["Pine", "Oak", "Ash", "Yew", "Ironwood", "Elderwood"],
    "fish": ["Minnow", "Trout", "Pike", "Salmon", "Eel", "Sturgeon"],
    "herbs": ["Mint", "Sage", "Nightshade", "Silverleaf", "Bloodmoss", "Starbloom"],
    "beasts": ["Rabbit", "Fox", "Deer", "Boar", "Bear", "Wyvern"],
}
COURSES = ["Rope walk", "Rooftop run", "Crag climb", "Cliff traverse", "Spire leap", "Sky ledges"]
MARKS = ["Market crowd", "Merchant row", "Guild hall", "Noble quarter", "Counting house", "Palace court"]


def materials(store: Any) -> dict[str, list[str]]:
    """The world's materials, six tiers each, weakest first."""
    named = store.get_world_meta("materials") or {}
    out = {}
    for key, default in DEFAULT_MATERIALS.items():
        names = [n.strip().rstrip(".") for n in (named.get(key) or []) if isinstance(n, str) and n.strip()]
        names = [n if 0 < len(n) <= 28 else d for n, d in zip(names, default)]  # a sentence isn't a name
        out[key] = (names + default[len(names):])[:TIERS]
    return out


def skills(store: Any) -> list[dict[str, Any]]:
    """The world's twelve skills: the templates, renamed if the world has its own."""
    own = {s.get("id"): s for s in (store.get_world_meta("skill_names") or []) if isinstance(s, dict)}
    out = []
    for s in SKILLS:
        mine = own.get(s["id"]) or {}
        out.append({**s, "name": (mine.get("name") or s["name"]).strip()[:40], "text": (mine.get("text") or s["text"]).strip()[:240]})
    return out


def skill(store: Any, skill_id: str) -> dict[str, Any]:
    found = next((s for s in skills(store) if s["id"] == skill_id), None)
    if not found:
        raise ValueError(f"No skill {skill_id!r}")
    return found


def pace(store: Any) -> float:
    settings = store.get_meta("settings") or {}
    try:
        return max(0.25, min(10.0, float(settings.get("skill_pace", 1.0))))
    except (TypeError, ValueError):
        return 1.0


def product(store: Any, s: dict[str, Any], tier: int, hex_: Any = None) -> str:
    """What one success gives, by name ("Iron ore", "Raw Trout"). Herbs and game are the
    region's own plant or animal of that tier where it has one (app/worldgen/nature.py)."""
    if s.get("material"):
        from app.worldgen import nature

        from app.skills import local

        own = nature.local(store, s["material"], tier, hex_) if hex_ else None
        here = local.name_at(store, s["material"], tier, hex_)  # the continent's own metal, wood, fish
        return s["item"].format(m=own["name"] if own else here or materials(store)[s["material"]][tier])
    return COURSES[tier] if s["id"] == "agility" else MARKS[tier]
