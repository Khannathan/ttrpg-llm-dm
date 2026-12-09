"""Spells and abilities: the model names them, the code sets every number.

A class's abilities are drafted once per world by the DM model (name, flavour, the level
it arrives at, an effect template, a power tier and whether it hits an area). This module
turns that draft into a tested progression and works out dice, save DCs and costs, so a
model can never hand out a 20d6 cantrip.

Effect templates
    attack  a spell attack roll against AC
    blast   foes make a saving throw, half damage on a success
    heal    restore hit points to an ally
    shield  a ward of temporary hit points
    strike  a weapon attack with extra damage (martial techniques)
    utility no numbers: the DM narrates what happens

Spell costs follow the world's ruleset: 5e-like spends spell slots, homebrew spends
points from one pool, narrative gives each spell a few uses per rest. Techniques spend
from the class's own pool (Grit, Ki, Fury, whatever the class calls it) in all three:
one point per tier, sized by level, refilled by a short or long rest. Tier 0 abilities
cost nothing.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from app.rules.character import modifier

Effect = Literal["attack", "blast", "heal", "shield", "strike", "utility"]
EFFECTS: tuple[str, ...] = ("attack", "blast", "heal", "shield", "strike", "utility")
MAX_TIER = 5

# Damage and healing by tier. Single-target spells hit harder than area ones.
ATTACK = {0: "1d10", 1: "3d8", 2: "4d8", 3: "6d8", 4: "7d8", 5: "9d8"}
BLAST_ONE = {0: "1d8", 1: "3d8", 2: "4d8", 3: "6d8", 4: "7d8", 5: "9d8"}
BLAST_AREA = {0: "1d6", 1: "3d6", 2: "4d6", 3: "8d6", 4: "8d6", 5: "10d6"}
HEAL = {0: "1d4", 1: "1d8", 2: "2d8", 3: "3d8", 4: "4d8", 5: "6d8"}
HEAL_AREA = {0: "1d4", 1: "1d4", 2: "1d8", 3: "2d8", 4: "3d8", 5: "4d8"}
SHIELD = {0: "1d4", 1: "2d6", 2: "3d6", 3: "4d6", 4: "5d6", 5: "6d6"}
STRIKE = {0: "1d4", 1: "1d8", 2: "2d8", 3: "3d8", 4: "4d8", 5: "5d8"}
AREA_TARGETS = 3  # an area ability hits up to this many foes (or every ally)

# Spell slots for a full caster (5e table) by character level, slot tiers 1..5.
FULL_SLOTS = {
    1: [2], 2: [3], 3: [4, 2], 4: [4, 3], 5: [4, 3, 2], 6: [4, 3, 3],
    7: [4, 3, 3, 1], 8: [4, 3, 3, 2], 9: [4, 3, 3, 3, 1], 10: [4, 3, 3, 3, 2],
}  # fmt: skip
CASTER_ROLES = {"caster": "full", "support": "full", "hybrid": "half"}
TIER_NAMES = {0: "at will", 1: "1st", 2: "2nd", 3: "3rd", 4: "4th", 5: "5th"}

# The technique pool: weapon roles get a full one, hybrids (who also cast) a smaller one.
POOL_ROLES = {"martial": "full", "skirmisher": "full", "hybrid": "half"}
POOL_NAMES = {"martial": "Grit", "skirmisher": "Edge", "hybrid": "Focus"}


def pool_max(level: int, kind: str | None) -> int:
    """Points in a technique pool at this level: level + 1 (full), about half that (half)."""
    level = max(1, min(10, level))
    if kind == "full":
        return level + 1
    if kind == "half":
        return (level + 3) // 2
    return 0


def pool_info(role: str, name: str = "") -> dict[str, Any] | None:
    """A class's pool for the ability book: its name and size at levels 1, 5 and 10."""
    kind = POOL_ROLES.get(role)
    if not kind:
        return None
    return {
        "name": name.strip() or POOL_NAMES[role],
        "by_level": {str(lv): pool_max(lv, kind) for lv in (1, 5, 10)},
    }


def has_pool(sheet: dict[str, Any]) -> bool:
    return bool(POOL_ROLES.get(sheet.get("class_role") or "martial"))


def pool_name(sheet: dict[str, Any]) -> str:
    """What this character's class calls its pool."""
    role = sheet.get("class_role") or "martial"
    return (sheet.get("pool_name") or "").strip() or POOL_NAMES.get(role, "Focus")


def max_tier(level: int, kind: str = "full") -> int:
    """The highest tier a character of this level can use (full casters gain one every 2 levels)."""
    level = max(1, min(10, level))
    if kind == "half":
        level = max(1, level // 2)
    return min(MAX_TIER, (level + 1) // 2)


def caster_kind(role: str) -> str | None:
    return CASTER_ROLES.get(role)


# ---- building a class progression -----------------------------------------------------


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "ability"


def _kind_for(role: str, effect: str) -> str:
    """Spells for magic-using roles, techniques for the rest; hybrids can have both."""
    if role in ("martial", "skirmisher"):
        return "technique"
    if role == "hybrid" and effect == "strike":
        return "technique"
    return "spell"


DEFAULTS: dict[str, list[dict[str, Any]]] = {
    "caster": [
        {"name": "Spark", "level": 1, "effect": "attack", "tier": 0, "area": False, "description": "A bolt of raw power."},
        {"name": "Searing Burst", "level": 1, "effect": "blast", "tier": 1, "area": True, "condition": "burning", "description": "Fire blooms around your foes."},
        {"name": "Warding Sigil", "level": 2, "effect": "shield", "tier": 1, "area": False, "description": "A glowing sign takes the blows."},
        {"name": "Piercing Ray", "level": 3, "effect": "attack", "tier": 2, "area": False, "description": "A narrow beam that burns through."},
        {"name": "Second Sight", "level": 4, "effect": "utility", "tier": 1, "area": False, "description": "See what is hidden."},
        {"name": "Firestorm", "level": 5, "effect": "blast", "tier": 3, "area": True, "description": "Flames sweep the field."},
        {"name": "Lance of Night", "level": 7, "effect": "attack", "tier": 4, "area": False, "condition": "blinded", "description": "Darkness made sharp."},
        {"name": "Cataclysm", "level": 9, "effect": "blast", "tier": 5, "area": True, "description": "The ground itself breaks."},
    ],
    "support": [
        {"name": "Sacred Flame", "level": 1, "effect": "blast", "tier": 0, "area": False, "description": "Light scours a foe."},
        {"name": "Mending Touch", "level": 1, "effect": "heal", "tier": 1, "area": False, "description": "Close a wound."},
        {"name": "Shield of Faith", "level": 2, "effect": "shield", "tier": 1, "area": False, "description": "A ward of conviction."},
        {"name": "Healing Word", "level": 3, "effect": "heal", "tier": 2, "area": False, "description": "A spoken blessing that knits flesh."},
        {"name": "Divine Insight", "level": 4, "effect": "utility", "tier": 1, "area": False, "description": "Ask a question of the powers."},
        {"name": "Mass Mending", "level": 5, "effect": "heal", "tier": 3, "area": True, "description": "Everyone near you recovers."},
        {"name": "Judgement", "level": 7, "effect": "blast", "tier": 4, "area": True, "description": "Radiance falls on the wicked."},
        {"name": "Restoration", "level": 9, "effect": "heal", "tier": 5, "area": False, "description": "Bring someone back from the brink."},
    ],
    "hybrid": [
        {"name": "Charged Blade", "level": 1, "effect": "strike", "tier": 0, "area": False, "description": "Your weapon crackles with power."},
        {"name": "Smite", "level": 2, "effect": "strike", "tier": 1, "area": False, "condition": "frightened", "description": "Pour power into a blow."},
        {"name": "Ward", "level": 3, "effect": "shield", "tier": 1, "area": False, "description": "Turn aside the next blows."},
        {"name": "Lay on Hands", "level": 4, "effect": "heal", "tier": 1, "area": False, "description": "Heal with a touch."},
        {"name": "Thunder Wave", "level": 6, "effect": "blast", "tier": 2, "area": True, "description": "A shockwave throws foes back."},
        {"name": "Greater Smite", "level": 9, "effect": "strike", "tier": 3, "area": False, "description": "A blow that shakes the earth."},
    ],
    "martial": [
        {"name": "Power Attack", "level": 1, "effect": "strike", "tier": 0, "area": False, "description": "Put your weight behind it."},
        {"name": "Second Wind", "level": 2, "effect": "heal", "tier": 1, "area": False, "description": "Catch your breath and fight on."},
        {"name": "Crushing Blow", "level": 3, "effect": "strike", "tier": 1, "area": False, "condition": "prone", "description": "A blow that staggers."},
        {"name": "Hold the Line", "level": 5, "effect": "shield", "tier": 2, "area": False, "description": "Brace for what's coming."},
        {"name": "Sweeping Cut", "level": 6, "effect": "blast", "tier": 2, "area": True, "description": "One swing, many foes."},
        {"name": "Devastating Strike", "level": 9, "effect": "strike", "tier": 4, "area": False, "description": "Everything into one blow."},
    ],
    "skirmisher": [
        {"name": "Quick Shot", "level": 1, "effect": "strike", "tier": 0, "area": False, "description": "Strike before they see you."},
        {"name": "Sneak Attack", "level": 2, "effect": "strike", "tier": 1, "area": False, "condition": "poisoned", "description": "Find the gap in their guard."},
        {"name": "Slip Away", "level": 3, "effect": "shield", "tier": 1, "area": False, "description": "Hard to pin down."},
        {"name": "Fan of Knives", "level": 5, "effect": "blast", "tier": 2, "area": True, "description": "Blades for everyone."},
        {"name": "Vanish", "level": 6, "effect": "utility", "tier": 1, "area": False, "description": "Disappear from sight."},
        {"name": "Killing Blow", "level": 9, "effect": "strike", "tier": 4, "area": False, "description": "Strike the heart."},
    ],
}


RIDER_CONDITIONS = ("poisoned", "frightened", "blinded", "restrained", "prone", "stunned", "burning")


def _condition(value: Any, effect: str, tier: int) -> str | None:
    """Damaging abilities may carry a condition; stunning is too strong below tier 2."""
    value = getattr(value, "value", value)
    if value not in RIDER_CONDITIONS or effect not in ("attack", "blast", "strike"):
        return None
    if value == "stunned" and tier < 2:
        return "frightened"
    return value


def build_progression(role: str, drafts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn the model's drafts into a legal progression for the class's role."""
    kind = caster_kind(role) or "full"
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for d in sorted(drafts, key=lambda d: int(d.get("level", 1))):
        name = " ".join(str(d.get("name", "")).split())[:60]
        if not name or name.lower() in seen:
            continue
        effect = d.get("effect") if d.get("effect") in EFFECTS else "utility"
        level = max(1, min(10, int(d.get("level", 1))))
        tier = max(0, min(int(d.get("tier", 1)), max_tier(level, kind)))
        out.append(
            {
                "id": _slug(name),
                "name": name,
                "level": level,
                "kind": _kind_for(role, effect),
                "effect": effect,
                "tier": tier,
                "area": bool(d.get("area")) and effect in ("blast", "heal", "shield"),
                "condition": _condition(d.get("condition"), effect, tier),
                "description": " ".join(str(d.get("description", "")).split())[:300],
            }
        )
        seen.add(name.lower())
    # Every class needs something useful at level 1 that costs nothing.
    if not any(a["level"] == 1 and a["tier"] == 0 and a["effect"] in ("attack", "blast", "strike") for a in out):
        base = next(d for d in DEFAULTS.get(role, DEFAULTS["martial"]) if d["tier"] == 0)
        if base["name"].lower() not in seen:
            out.insert(0, {**base, "id": _slug(base["name"]), "kind": _kind_for(role, base["effect"])})
    # Full casters start with slots, so they need a spell to spend them on.
    if kind == "full" and caster_kind(role) and not any(a["level"] == 1 and a["tier"] >= 1 for a in out):
        early = next((a for a in out if a["tier"] == 1 and a["level"] <= 3), None)
        if early:
            early["level"] = 1
        else:
            base = next(d for d in DEFAULTS[role] if d["tier"] == 1)
            if base["name"].lower() not in {a["name"].lower() for a in out}:
                out.insert(1, {**base, "id": _slug(base["name"]), "kind": _kind_for(role, base["effect"])})
        out.sort(key=lambda a: a["level"])
    ids: set[str] = set()
    for a in out:
        while a["id"] in ids:
            a["id"] += "-2"
        ids.add(a["id"])
    return out[:12]


def default_progression(role: str) -> list[dict[str, Any]]:
    return build_progression(role, DEFAULTS.get(role, DEFAULTS["martial"]))


# ---- numbers ------------------------------------------------------------------------------


def cast_ability(sheet: dict[str, Any]) -> str:
    """The ability score behind a character's spells and techniques."""
    primary = sheet.get("primary_abilities") or []
    return primary[0] if primary else "INT"


def _rank(sheet: dict[str, Any]) -> int:
    """The rank (1-10) a character's class progression is written for (see rules.levels)."""
    from app.rules.levels import class_rank

    return class_rank(int(sheet.get("level", 1)))


def numbers(power: dict[str, Any], sheet: dict[str, Any]) -> dict[str, Any]:
    """Dice, bonus and DC for one ability as this character uses it."""
    level = _rank(sheet)
    prof = int(sheet.get("proficiency_bonus", 2))
    ab = cast_ability(sheet)
    mod = modifier(int(sheet["abilities"][ab]["score"]))
    tier, effect, area = int(power["tier"]), power["effect"], bool(power.get("area"))
    out: dict[str, Any] = {"ability": ab, "mod": mod, "dc": 8 + prof + mod}
    if effect == "attack":
        dice = ATTACK[tier]
        if tier == 0 and level >= 5:
            dice = "2d10"
        out.update(dice=dice + (f"{mod:+d}" if tier == 0 and mod else ""), bonus=prof + mod)
    elif effect == "blast":
        dice = (BLAST_AREA if area else BLAST_ONE)[tier]
        if tier == 0 and level >= 5:
            dice = "2d8" if not area else "2d6"
        out.update(dice=dice, save="DEX" if area else "CON")
    elif effect in ("heal", "shield"):
        dice = (HEAL_AREA if area and effect == "heal" else HEAL if effect == "heal" else SHIELD)[tier]
        bonus = max(0, mod) + (level if effect == "heal" and power.get("kind") == "technique" else 0)
        out.update(dice=dice + (f"+{bonus}" if bonus else ""))
    elif effect == "strike":
        extra = STRIKE[tier]
        if tier == 0 and level >= 5:
            extra = "1d8"
        out.update(extra=extra)
    return out


def summary(power: dict[str, Any], sheet: dict[str, Any], ruleset: str) -> str:
    """One line for the sheet, e.g. 'Spell attack +5, 3d8 damage. 1st-tier slot.'"""
    n = numbers(power, sheet)
    effect = power["effect"]
    who = "up to 3 foes" if power.get("area") else "one foe"
    if effect == "attack":
        what = f"Spell attack {n['bonus']:+d} against one foe, {n['dice']} damage."
    elif effect == "blast":
        what = f"{who.capitalize()} make a DC {n['dc']} {n['save']} save, {n['dice']} damage (half on a save)."
    elif effect == "heal":
        what = f"Heals {'every ally' if power.get('area') else 'one ally'} for {n['dice']} HP."
    elif effect == "shield":
        what = f"A ward of {n['dice']} temporary HP on {'every ally' if power.get('area') else 'one ally'}."
    elif effect == "strike":
        what = f"A weapon attack that deals {n['extra']} extra damage on a hit."
    else:
        what = "The DM narrates what it does."
    if power.get("condition"):
        how = "on a failed save" if effect == "blast" else f"on a hit (DC {n['dc']} CON save)"
        what += f" Leaves the target {power['condition']} {how}."
    return f"{what} {cost_text(power, ruleset, pool_name(sheet) if has_pool(sheet) else '')}"


# ---- resources ------------------------------------------------------------------------------


def resources_for(sheet: dict[str, Any], ruleset: str) -> dict[str, Any]:
    """Full resources for this character's level (what a long rest restores)."""
    level = _rank(sheet)
    kind = caster_kind(sheet.get("class_role") or "martial")
    res: dict[str, Any] = {"ruleset": ruleset}
    scale = float(sheet.get("pool_scale") or 1.0)
    pool = pool_max(level, POOL_ROLES.get(sheet.get("class_role") or "martial"))
    if pool:
        pool = max(1, round(pool * scale))
        res["pool"] = {"name": pool_name(sheet), "points": pool, "max": pool}
    if not kind:
        return res
    table_level = level if kind == "full" else max(1, level // 2)
    if ruleset == "homebrew":
        # As many points as the slots would hold, counting each slot at its tier.
        pts = max(1, round(sum((i + 1) * n for i, n in enumerate(FULL_SLOTS[table_level])) * scale))
        res.update(points=pts, points_max=pts)
    elif ruleset == "narrative":
        res["uses"] = {}  # filled per ability below
    else:
        slots = {str(i + 1): (max(1, round(n * scale)) if n else 0) for i, n in enumerate(FULL_SLOTS[table_level])}
        res.update(slots=dict(slots), slots_max=dict(slots))
    return res


def narrative_uses(power: dict[str, Any]) -> int:
    return 2 if int(power["tier"]) <= 2 else 1


def cost_text(power: dict[str, Any], ruleset: str, pool: str = "") -> str:
    tier = int(power["tier"])
    if tier == 0:
        return "At will."
    if power.get("kind") == "technique":
        if not pool:
            return "Once per fight."
        return f"Costs {tier} {pool}."
    if ruleset == "homebrew":
        return f"Costs {tier} point{'s' if tier > 1 else ''}."
    if ruleset == "narrative":
        n = narrative_uses(power)
        return f"{n} use{'s' if n > 1 else ''} per long rest."
    return f"Uses a {TIER_NAMES[tier]}-tier slot or higher."


def known(sheet: dict[str, Any], progression: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Abilities the character has reached: a progression's levels are ranks (rank 3 = level 11)."""
    level = _rank(sheet)
    return [dict(p) for p in progression if int(p["level"]) <= level]


def refresh_powers(sheet: dict[str, Any], progression: list[dict[str, Any]], ruleset: str, rest: bool = False) -> list[dict[str, Any]]:
    """Update the sheet's known abilities and resources. Returns abilities newly learned.

    On a level-up, new maximums are granted and the gain added to what's left; on a long
    rest (``rest``), everything comes back.
    """
    had = {p["id"] for p in sheet.get("powers", [])}
    powers = known(sheet, progression)
    for p in powers:
        p["summary"] = summary(p, sheet, ruleset)
    sheet["powers"] = powers
    full = resources_for(sheet, ruleset)
    old = sheet.get("resources") or {}
    if ruleset == "narrative":
        full["uses"] = {
            p["id"]: narrative_uses(p) for p in powers if p["kind"] == "spell" and int(p["tier"]) > 0
        }
    if not rest and old.get("ruleset") == ruleset:
        if "slots" in full:
            for t, n in full["slots_max"].items():
                gain = n - int((old.get("slots_max") or {}).get(t, 0))
                full["slots"][t] = max(0, min(n, int((old.get("slots") or {}).get(t, 0)) + gain))
        if "points" in full:
            gain = full["points_max"] - int(old.get("points_max", 0))
            full["points"] = max(0, min(full["points_max"], int(old.get("points", 0)) + gain))
        if "uses" in full:
            for pid, n in full["uses"].items():
                full["uses"][pid] = min(n, int((old.get("uses") or {}).get(pid, n)))
    if not rest and "pool" in full and old.get("pool"):
        was = old["pool"]
        gain = full["pool"]["max"] - int(was.get("max", 0))
        full["pool"]["points"] = max(0, min(full["pool"]["max"], int(was.get("points", 0)) + gain))
    full["fight_used"] = [] if rest else list(old.get("fight_used", []))
    sheet["resources"] = full
    return [p for p in powers if p["id"] not in had]


def can_use(power: dict[str, Any], res: dict[str, Any], in_fight: bool = True) -> tuple[bool, str]:
    """Whether the resources allow this ability now, and if not, why."""
    tier = int(power["tier"])
    if tier == 0:
        return True, ""
    if power.get("kind") == "technique":
        pool = res.get("pool")
        if pool:
            return pool["points"] >= tier, f"Needs {tier} {pool['name']}; rest to refill"
        # A class without a pool (an old save, or a caster's stray technique): once per fight.
        if in_fight and power["id"] in res.get("fight_used", []):
            return False, "Already used this fight"
        return True, ""
    if "points" in res:
        return (res["points"] >= tier, f"Needs {tier} points")
    if "uses" in res:
        return (res["uses"].get(power["id"], 0) > 0, "No uses left until you rest")
    if "slots" in res:
        ok = any(int(t) >= tier and n > 0 for t, n in res["slots"].items())
        return ok, f"No {TIER_NAMES[tier]}-tier slots left"
    return False, "You have no way to power this"


def spend(power: dict[str, Any], res: dict[str, Any], in_fight: bool = True) -> str:
    """Pay for the ability. Returns a short note of what was spent ('' if free)."""
    ok, why = can_use(power, res, in_fight)
    if not ok:
        raise ValueError(why)
    tier = int(power["tier"])
    if tier == 0:
        return ""
    if power.get("kind") == "technique":
        if res.get("pool"):
            res["pool"]["points"] -= tier
            return f"{tier} {res['pool']['name']}"
        if in_fight:
            res.setdefault("fight_used", []).append(power["id"])
        return ""
    if "points" in res:
        res["points"] -= tier
        return f"{tier} point{'s' if tier > 1 else ''}"
    if "uses" in res:
        res["uses"][power["id"]] -= 1
        return "a use"
    slot = min(int(t) for t, n in res["slots"].items() if int(t) >= tier and n > 0)
    res["slots"][str(slot)] -= 1
    return f"a {TIER_NAMES[slot]}-tier slot"


def short_rest(res: dict[str, Any]) -> int:
    """Refill the technique pool (spells wait for a long rest). Returns points regained."""
    pool = res.get("pool")
    if not pool:
        return 0
    gained = pool["max"] - pool["points"]
    pool["points"] = pool["max"]
    return gained
