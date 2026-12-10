"""Drops: what fallen foes leave, salvage and binding. Code only, no model call.

Every foe may drop something for **each** hero who fought (personal loot): a piece of gear
or, about one time in five, a technique scroll that teaches a card for good. The chance
depends on the foe's tier, the rarity on the odds below (tougher foes roll more than once
and keep the best). Gear needs the level of the hero it dropped for. Legendary and unique
items bind to that hero: they can't be traded.

Salvage turns an unwanted item into a quarter of its price in gold, or 1-3 crafting
materials of its kind (metal gear gives bars, wooden gives wood, leather and cloth give
hides). A learned card nobody wants goes for gold by rarity.
"""

from __future__ import annotations

from app.rules import rulebook as rb

import random
import re
import uuid
from typing import Any

from app.play.cards import catalog as cat
from app.rules import abilities as abl
from app.rules import items as itm

# Chance a fallen foe drops something, per hero.
DROP_CHANCE = {"minion": 0.05, "standard": 0.10, "elite": 0.40, "boss": 1.0}
# Rarity odds for one roll (unique items come from elsewhere: grind spots, later bosses).
RARITY_ODDS = [("common", 60), ("uncommon", 25), ("rare", 10), ("epic", 4), ("legendary", 1)]
ROLLS = {"minion": 1, "standard": 1, "elite": 2, "boss": 3}  # keep the best of this many
SCROLL_SHARE = 0.2  # about one drop in five is a scroll
MAX_DROPS = 3  # per hero per fight
BIND_ON_PICKUP = ("legendary", "unique")
SALVAGE_GOLD = 0.25
CARD_GOLD = {"common": 5, "uncommon": 15, "rare": 50, "epic": 150, "legendary": 400, "unique": 800}

GEAR_BASES = [b for b, v in itm.BASES.items() if v["kind"] in itm.WEARABLE]
WEAPON_WORDS = {
    "dagger": "dagger", "knife": "dagger", "shiv": "dagger", "shortsword": "shortsword",
    "sabre": "shortsword", "saber": "shortsword", "cutlass": "shortsword", "longsword": "longsword",
    "sword": "longsword", "blade": "longsword", "rapier": "rapier", "mace": "mace", "club": "mace",
    "cudgel": "mace", "hammer": "warhammer", "spear": "spear", "pike": "spear", "trident": "spear",
    "staff": "quarterstaff", "axe": "greataxe", "greatsword": "greatsword", "shortbow": "shortbow",
    "longbow": "longbow", "bow": "shortbow", "crossbow": "crossbow",
}  # fmt: skip
# Names for rarer finds: "Ashen Longsword".
EPITHETS = {
    "uncommon": ["Fine", "Sturdy", "Well-made", "Keen"],
    "rare": ["Ashen", "Runed", "Sable", "Moonlit", "Thornbound"],
    "epic": ["Stormwrought", "Gloamforged", "Duskbound", "Emberheart"],
    "legendary": ["Kingsbane", "Worldsong", "Dawnbreaker", "Starfallen"],
}
WOODEN = ("quarterstaff", "spear", "shortbow", "longbow", "crossbow")
SOFT = ("padded", "leather", "studded_leather", "hide", "cloak", "mantle")


def _rarity(rng: random.Random, threat: str) -> str:
    best = 0
    odds = [(r, rb.num(f"loot.{r}")) for r, _ in RARITY_ODDS]  # the world's own (free rein) or the standard
    total = sum(w for _, w in odds)
    for _ in range(ROLLS.get(threat, 1)):
        n = rng.uniform(0, total)
        for i, (_, w) in enumerate(odds):
            n -= w
            if n <= 0:
                best = max(best, i)
                break
    if threat == "boss":
        best = max(best, 1)  # a boss never drops plain gear
    return RARITY_ODDS[best][0]


def gear_name(rng: random.Random, base: str, rarity: str, foe: str = "") -> str:
    label = itm.BASES[base]["label"]
    words = EPITHETS.get(rarity)
    if rarity in ("common", "uncommon") and foe:
        return f"{foe}'s {label[0].lower() + label[1:]}"
    return f"{rng.choice(words)} {label[0].lower() + label[1:]}" if words else label


def _scroll_pool() -> list[dict[str, Any]]:
    seen, out = set(), []
    for role in ("martial", "skirmisher", "caster", "support", "hybrid"):
        for p in abl.default_progression(role):
            if p.get("effect") != "utility" and p["name"] not in seen:
                seen.add(p["name"])
                out.append(p)
    return out


def scroll_card(rng: random.Random, rarity: str, level: int) -> dict[str, Any]:
    """A card a scroll teaches: an ability at its at-will strength, grown by rarity."""
    p = rng.choice(_scroll_pool())
    c = cat.ability_card(p, level, spends=False)
    assert c is not None
    f = cat.rarity_factor({"rarity": rarity})
    for e in c["effects"]:
        if "amount" in e:
            e["amount"] = max(1, round(e["amount"] * f))
    c["key"] = f"scroll:{p['name'].lower().replace(' ', '-')}"
    c["source"] = "scroll"
    c["spend"] = None
    c["fallback"] = None
    c["tier"] = 0
    return cat.with_affixes(c, {"id": f"{p['name']}{rarity}", "rarity": rarity})


def make_scroll(rng: random.Random, rarity: str, level: int) -> dict[str, Any]:
    c = scroll_card(rng, rarity, level)
    item = itm.make_item("scroll", f"Scroll of {c['name']}", rarity, c.get("flavour", ""), source="loot")
    item["card"] = c
    item["card_text"] = cat.card_text(c)
    return item


def bind(item: dict[str, Any], hero_id: str) -> dict[str, Any]:
    if item.get("rarity") in BIND_ON_PICKUP:
        item["bound"] = hero_id
    return item


def roll_drops(
    rng: random.Random, foes: list[dict[str, Any]], level: int, hero_id: str = "", chance: float = 1.0
) -> list[dict[str, Any]]:
    """What one hero finds on the fallen. ``foes``: [{name, threat, attack_name}].
    ``chance`` scales every drop chance (offline grinding finds half as much)."""
    out: list[dict[str, Any]] = []
    for f in foes:
        threat = f.get("threat") or "standard"
        if rng.random() >= DROP_CHANCE.get(threat, 0.1) * chance:
            continue
        rarity = _rarity(rng, threat)
        if rng.random() < SCROLL_SHARE:
            item = make_scroll(rng, rarity, level)
        else:
            words = re.findall(r"[a-z]+", (f.get("attack_name") or "").lower())
            base = next((WEAPON_WORDS[w] for w in words if w in WEAPON_WORDS), None)
            foe = f.get("name", "") if base and rng.random() < 0.5 else ""
            if not foe:
                base = rng.choice(GEAR_BASES)
            item = itm.make_item(base, gear_name(rng, base, rarity, foe), rarity, source="loot", level=level)
        out.append(bind(item, hero_id))
        if len(out) >= MAX_DROPS:
            break
    return out


def trophy(
    rng: random.Random, level: int, hero_id: str, floor: str, foe: dict[str, Any], unique: float = 0.0
) -> dict[str, Any]:
    """A great foe's trophy for one hero: gear of at least ``floor`` rarity (a boss's own
    roll, raised to it), now and then (``unique``) a unique."""
    if unique and rng.random() < unique:
        return bind(unique_drop(rng, level), hero_id)
    names = [r for r, _ in RARITY_ODDS]
    rarity = names[max(names.index(_rarity(rng, "boss")), names.index(floor))]
    words = re.findall(r"[a-z]+", (foe.get("attack_name") or "").lower())
    base = next((WEAPON_WORDS[w] for w in words if w in WEAPON_WORDS), None) or rng.choice(GEAR_BASES)
    item = itm.make_item(base, gear_name(rng, base, rarity, foe.get("name", "")), rarity, source="loot", level=level)
    return bind(item, hero_id)


def unique_drop(rng: random.Random, level: int) -> dict[str, Any]:
    """One of the hand-made unique items (until world bosses bring more)."""
    from app.play.cards import gear

    return gear.make_unique_cape(rng.choice(sorted(gear.UNIQUE_CAPES)), level=level)


# ---- learning, salvage --------------------------------------------------------------


class LootError(ValueError):
    pass


def learn(sheet: dict[str, Any], item_id: str) -> dict[str, Any]:
    """Read a scroll: its card joins the hero's collection for good."""
    item = next((i for i in sheet.get("inventory") or [] if i["id"] == item_id), None)
    if not item or item.get("kind") != "scroll" or not item.get("card"):
        raise LootError("That isn't a scroll you can learn from")
    card = {**item["card"], "id": f"earned:{uuid.uuid4().hex[:8]}", "learned_from": item["name"]}
    rec = sheet.setdefault("deck", {})
    rec.setdefault("earned", []).append(card)
    itm.remove_item(sheet, item_id, 1)
    return card


def salvage_materials(item: dict[str, Any]) -> tuple[str, str, int, int]:
    """(skill, kind, tier, qty) of what salvaging gear gives."""
    rank = cat.rarity_rank(item)
    tier = min(5, max(rank, (int(item.get("level") or 1) - 1) // 10))
    qty = 1 + (rank >= 2) + (rank >= 4)
    base = item.get("base", "")
    if base in WOODEN:
        return "woodcutting", "woods", tier, qty
    if base in SOFT:
        return "hunting", "beasts", tier, qty
    return "smithing", "bars", tier, qty


def salvage(store: Any, sheet: dict[str, Any], item_id: str, into: str = "gold") -> str:
    """Break down an item for gold (a quarter of its price) or crafting materials."""
    item = next((i for i in sheet.get("inventory") or [] if i["id"] == item_id), None)
    if not item:
        raise LootError("You don't have that")
    if item.get("equipped"):
        raise LootError(f"Take off {item['name']} first")
    wearable = item["kind"] in itm.WEARABLE
    if item["kind"] not in (*itm.WEARABLE, "scroll"):
        raise LootError("Only gear and scrolls can be salvaged")
    if into == "materials":
        if not wearable:
            raise LootError("A scroll gives only gold")
        from app.skills import catalog as scat
        from app.skills import training as tr

        skill, kind, tier, qty = salvage_materials(item)
        if kind == "bars":
            names = scat.materials(store)["metals"]
            got = itm.make_item("material", f"{names[tier]} bar", qty=qty, source="salvage")
            got["price"] = scat.TIER_PRICE[tier] * 3
            got["material"] = {"skill": "smithing", "kind": "bars", "tier": tier}
        else:
            got = tr.material_item(store, scat.skill(store, skill), tier, qty)
            got["source"] = "salvage"
        itm.remove_item(sheet, item_id, 1)
        itm.add_item(sheet, got)
        return f"You break down {item['name']} into {qty} × {got['name']}."
    gold = max(1, round(int(item.get("price", 0)) * SALVAGE_GOLD))
    itm.remove_item(sheet, item_id, 1)
    sheet["gold"] = int(sheet.get("gold", 0)) + gold
    return f"You salvage {item['name']} for {gold} gold."


def salvage_card(sheet: dict[str, Any], card_id: str) -> str:
    """Let go of a learned card for gold by its rarity. Only learned cards: the ones your
    gear, role and class give come and go with them."""
    rec = sheet.get("deck") or {}
    earned = rec.get("earned") or []
    card = next((c for c in earned if c.get("id") == card_id), None)
    if not card:
        raise LootError("Only cards you learned from scrolls can be salvaged")
    rec["earned"] = [c for c in earned if c is not card]
    rec["left_out"] = [x for x in rec.get("left_out") or [] if x != card_id]
    gold = CARD_GOLD.get(card.get("rarity") or "common", 5)
    sheet["gold"] = int(sheet.get("gold", 0)) + gold
    return f"You let {card['name']} go for {gold} gold."


# Small things in pockets and pouches (potions, valuables), apart from gear drops.
POUCH_CHANCE = {"minion": 0.05, "standard": 0.15, "elite": 0.35, "boss": 1.0}
POUCH = {"minion": ["trinket", "rations", "torch"], "standard": ["trinket", "healing_potion", "rations"],
         "elite": ["healing_potion", "treasure", "trinket"], "boss": ["treasure", "greater_healing_potion"]}  # fmt: skip


def pouch_finds(rng: random.Random, foes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for f in foes:
        threat = f.get("threat") or "standard"
        if rng.random() < POUCH_CHANCE.get(threat, 0.1):
            base = rng.choice(POUCH.get(threat, POUCH["standard"]))
            out.append(itm.make_item(base, f"{itm.BASES[base]['label']} from {f.get('name', 'a foe')}", source="loot"))
        if len(out) == 2:
            break
    return out


def fallen(fight: Any) -> list[dict[str, Any]]:
    """The defeated foes of a finished fight (classic or cards), as drop tables need them."""
    return [
        {"name": c.name, "threat": c.threat, "attack_name": getattr(c, "attack_name", "") or ""}
        for c in fight.combatants
        if c.side == "enemy" and c.threat
    ]
