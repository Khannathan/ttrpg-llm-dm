"""Making: the recipes of the five making skills, all in code.

A recipe turns materials from your pack into something: bars from ore, gear from bars,
logs or hides, food from fish, potions from herbs. The material's tier sets the level a
recipe needs, the XP it gives, and the quality of what comes out: crafted gear is common
at tiers 0-1, uncommon (+1) at 2-3 and rare (+2) at 4-5, so it matches shop and loot gear
of the same tier and never beats the best loot. Food and potions heal more at higher tiers.

Where: Cooking needs a fire, which you can make anywhere. Smithing (an anvil and furnace),
Crafting, Alchemy and Woodworking (a workbench) need a settlement.
"""

from __future__ import annotations

from typing import Any

from app.rules import items as itm
from app.skills import catalog as cat

RARITY_BY_TIER = ["common", "common", "uncommon", "uncommon", "rare", "rare"]
FOOD_HEAL = ["1d4+2", "1d6+3", "2d4+4", "2d6+5", "3d6+6", "4d6+8"]
POTION_HEAL = ["2d4+2", "2d4+4", "3d4+5", "4d4+6", "5d4+8", "6d4+10"]
STATION = {"smithing": "anvil", "cooking": "fire", "crafting": "workbench", "alchemy": "workbench", "woodworking": "workbench"}
STATION_NAME = {"anvil": "a smithy's anvil", "fire": "a fire", "workbench": "a workbench"}

# (base item, how many of the main material, level offset within the tier, also needs bars)
SMITHING = [
    ("dagger", 1, 0), ("mace", 1, 2), ("shortsword", 1, 4), ("longsword", 2, 6),
    ("warhammer", 2, 7), ("rapier", 2, 8), ("shield", 2, 9), ("chain_shirt", 3, 10),
    ("greataxe", 3, 11), ("greatsword", 3, 12), ("scale_mail", 4, 12), ("chain_mail", 5, 13),
    ("plate", 8, 14),
]  # fmt: skip
WOODWORKING = [("quarterstaff", 1, 0), ("spear", 1, 2), ("shortbow", 2, 4), ("shield", 3, 6), ("crossbow", 3, 8), ("longbow", 3, 10)]
CRAFTING = [("leather", 2, 0), ("hide", 3, 4), ("studded_leather", 3, 8)]  # studded also takes a bar
PLATE_FROM_TIER = 2  # nobody forges plate from copper


def _xp(tier: int, qty: int) -> float:
    return cat.TIER_XP[tier] * (0.6 + 0.4 * qty)


def _gear(skill: str, base: str, kind: str, qty: int, offset: int, tier: int, extra: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "id": f"{skill}:{base}:{tier}",
        "skill": skill,
        "tier": tier,
        "need": min(cat.MAX_LEVEL, cat.TIER_LEVEL[tier] + offset),
        "inputs": [{"kind": kind, "tier": tier, "qty": qty}, *(extra or [])],
        "out": {"type": "gear", "base": base},
        "xp": _xp(tier, qty + sum(e["qty"] for e in extra or [])),
    }


def _all() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for t in range(cat.TIERS):
        out.append({"id": f"smithing:bar:{t}", "skill": "smithing", "tier": t, "need": cat.TIER_LEVEL[t],
                    "inputs": [{"kind": "metals", "tier": t, "qty": 2}], "out": {"type": "bar"}, "xp": _xp(t, 1)})  # fmt: skip
        for base, qty, off in SMITHING:
            if base == "plate" and t < PLATE_FROM_TIER:
                continue
            out.append(_gear("smithing", base, "bars", qty, off, t))
        for base, qty, off in WOODWORKING:
            out.append(_gear("woodworking", base, "woods", qty, off, t))
        for base, qty, off in CRAFTING:
            bar = [{"kind": "bars", "tier": t, "qty": 1}] if base == "studded_leather" else None
            out.append(_gear("crafting", base, "beasts", qty, off, t, bar))
        out.append({"id": f"crafting:ring:{t}", "skill": "crafting", "tier": t, "need": min(cat.MAX_LEVEL, cat.TIER_LEVEL[t] + 5),
                    "inputs": [{"kind": "bars", "tier": t, "qty": 1}], "out": {"type": "ring"}, "xp": _xp(t, 1)})  # fmt: skip
        out.append({"id": f"cooking:fish:{t}", "skill": "cooking", "tier": t, "need": cat.TIER_LEVEL[t],
                    "inputs": [{"kind": "fish", "tier": t, "qty": 1}], "out": {"type": "food"}, "xp": _xp(t, 1)})  # fmt: skip
        out.append({"id": f"alchemy:potion:{t}", "skill": "alchemy", "tier": t, "need": cat.TIER_LEVEL[t],
                    "inputs": [{"kind": "herbs", "tier": t, "qty": 2}], "out": {"type": "potion"}, "xp": _xp(t, 2)})  # fmt: skip
    return out


RECIPES = {r["id"]: r for r in _all()}


def get(recipe_id: str, store: Any = None) -> dict[str, Any]:
    if recipe_id in RECIPES:
        return RECIPES[recipe_id]
    if store is not None:
        from app.skills import local

        mine = next((r for r in local.recipes(store, only_landed=False) if r["id"] == recipe_id), None)
        if mine:
            return mine
    raise ValueError("No such recipe")


def all_recipes(store: Any) -> list[dict[str, Any]]:
    """The game's recipes and the local ones of every continent a hero has landed on."""
    from app.skills import local

    return [*RECIPES.values(), *local.recipes(store)]


# ---- names ------------------------------------------------------------------------------


def input_name(store: Any, kind: str, tier: int, local_: int | None = None) -> str:
    """What an input is called in this world: "Iron ore", "Iron bar", "Oak logs"."""
    names = cat.materials(store)
    if local_:
        from app.skills import local

        own = local.names(store, local_).get(kind) or []
        if tier < len(own):
            names = {**names, kind: own}
    if kind == "bars":
        return f"{names['metals'][tier]} bar"
    source = next(s for s in cat.SKILLS if s.get("material") == kind and s["group"] == "gathering")
    return source["item"].format(m=names[kind][tier])


def output_name(store: Any, r: dict[str, Any]) -> str:
    if r.get("name"):
        return r["name"]  # a continent's own recipe
    names = cat.materials(store)
    t, out = r["tier"], r["out"]
    if out["type"] == "bar":
        return f"{names['metals'][t]} bar"
    if out["type"] == "food":
        return f"Cooked {names['fish'][t].lower()}"
    if out["type"] == "potion":
        return f"{names['herbs'][t]} {'draught' if t < 3 else 'elixir'}"
    if out["type"] == "ring":
        return f"{names['metals'][t]} ring"
    main = r["inputs"][0]["kind"]
    main = "metals" if main == "bars" else main
    label = itm.BASES[out["base"]]["label"]
    return f"{names[main][t]} {label[0].lower() + label[1:]}"


def make_output(store: Any, r: dict[str, Any], maker: str) -> dict[str, Any]:
    """The item one success makes."""
    t, out, name = r["tier"], r["out"], output_name(store, r)
    if out["type"] == "bar":
        item = itm.make_item("material", name, source="smithing")
        item["price"] = cat.TIER_PRICE[t] * 3
        item["material"] = {"skill": "smithing", "kind": "bars", "tier": t}
        return item
    if out["type"] in ("food", "potion"):
        item = itm.make_item("healing_potion" if out["type"] == "potion" else "rations", name, source=r["skill"])
        item["kind"] = "consumable"
        item["heal"] = (FOOD_HEAL if out["type"] == "food" else POTION_HEAL)[t]
        item["food"] = out["type"] == "food"
        item["price"] = cat.TIER_PRICE[t] * (2 if out["type"] == "food" else 6)
        item["type_label"] = "Food" if out["type"] == "food" else "Potion"
        return item
    if out["type"] == "ring":
        item = itm.make_item("treasure", name, source="crafting")
        item["price"] = cat.TIER_PRICE[t] * 6
        item["type_label"] = "Jewellery"
        return item
    # Gear made from better materials needs a higher level: tier 0 at 1 up to tier 5 at 46.
    if r.get("local"):  # a continent's own: a rarity step up, and its gift in a fight
        rarity = itm.RARITIES[min(itm.RARITIES.index(RARITY_BY_TIER[t]) + 1, itm.RARITIES.index("epic"))]
        item = itm.make_item(out["base"], name, rarity=rarity, description=r.get("description", ""), source="crafted", level=1 + 9 * t)
        item["passive"] = r["passive"]
        item["crafted_by"] = maker
        return item
    item = itm.make_item(out["base"], name, rarity=RARITY_BY_TIER[t], source="crafted", level=1 + 9 * t)
    item["crafted_by"] = maker
    return item


# ---- what a hero can make -----------------------------------------------------------------


def _held(sheet: dict[str, Any], kind: str, tier: int, local_: int | None = None) -> list[dict[str, Any]]:
    """Materials of this kind and tier (``local_``: only that continent's own)."""
    return [
        i for i in sheet.get("inventory", [])
        if i.get("kind") == "material" and (i.get("material") or {}).get("kind") == kind
        and int((i.get("material") or {}).get("tier", -1)) == tier and not i.get("equipped")
        and (not local_ or (i.get("material") or {}).get("local") == local_)
    ]  # fmt: skip


def have(sheet: dict[str, Any], kind: str, tier: int, local_: int | None = None) -> int:
    return sum(int(i["qty"]) for i in _held(sheet, kind, tier, local_))


def batches(sheet: dict[str, Any], r: dict[str, Any]) -> int:
    """How many times the pack's materials allow this recipe."""
    return min(have(sheet, i["kind"], i["tier"], i.get("local")) // i["qty"] for i in r["inputs"])


def take_inputs(sheet: dict[str, Any], r: dict[str, Any]) -> None:
    for need in r["inputs"]:
        left = need["qty"]
        for item in _held(sheet, need["kind"], need["tier"], need.get("local")):
            n = min(left, int(item["qty"]))
            itm.remove_item(sheet, item["id"], n)
            left -= n
            if not left:
                break


def stations(in_town: bool) -> set[str]:
    return {"fire", "anvil", "workbench"} if in_town else {"fire"}


def chance(level: int, r: dict[str, Any]) -> float:
    """Making succeeds more often than gathering: 75% at the recipe's level, +2% a level."""
    return max(0.6, min(0.98, 0.75 + 0.02 * (level - r["need"])))


def options(store: Any, sheet: dict[str, Any], in_town: bool, levels: dict[str, int]) -> list[dict[str, Any]]:
    """Every recipe worth showing: what you can make now, and the next few you're working
    toward (by level or materials)."""
    here = stations(in_town)
    out = []
    for r in all_recipes(store):
        level = levels.get(r["skill"], 1)
        if r["need"] > level + 10:
            continue  # far off: don't clutter the list
        n = batches(sheet, r)
        station = STATION[r["skill"]]
        why = ""
        if level < r["need"]:
            why = f"Needs {cat.skill(store, r['skill'])['name']} {r['need']}"
        elif station not in here:
            why = f"Needs {STATION_NAME[station]} (in a settlement)"
        elif n < 1:
            why = "Not enough materials"
        out.append({
            "recipe": r["id"],
            "skill": r["skill"],
            "skill_name": cat.skill(store, r["skill"])["name"],
            "tier": r["tier"],
            "product": output_name(store, r),
            "label": f"{cat.skill(store, r['skill'])['verb']} {output_name(store, r)}",
            "inputs": [{"name": input_name(store, i["kind"], i["tier"], i.get("local")), "qty": i["qty"],
                        "have": have(sheet, i["kind"], i["tier"], i.get("local"))} for i in r["inputs"]],  # fmt: skip
            "need": r["need"],
            "ok": not why,
            "why": why,
            "can_make": n,
            "station": station,
            "seconds": cat.interval(r["tier"]),
            "xp": round(r["xp"] * cat.pace(store)),
            "chance": round(chance(level, r), 2),
            "stats": _stats(store, r),
        })  # fmt: skip
    return out


def _stats(store: Any, r: dict[str, Any]) -> str:
    out = r["out"]
    if out["type"] == "food":
        return f"heals {FOOD_HEAL[r['tier']]}"
    if out["type"] == "potion":
        return f"heals {POTION_HEAL[r['tier']]}"
    if out["type"] == "gear":
        sample = itm.make_item(out["base"], rarity=RARITY_BY_TIER[r["tier"]])
        if r.get("passive"):
            from app.play.cards import gear

            return f"{itm.describe_stats(sample)}; {gear.PASSIVES[r['passive']].format(n='some', s='s')}"
        return itm.describe_stats(sample)
    return ""
