"""Items: what gear exists, what it does, and what it costs.

The model invents an item's name and story; the code decides its numbers. Every item is
built from a base type below (a longsword, chain mail, a healing potion...) plus a
rarity, so a model can't hand out a +5 sword or a 2 gp suit of plate. Prices are in
gold pieces.
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Literal

Rarity = Literal["common", "uncommon", "rare", "epic", "legendary", "unique"]
# How hard an item is to come by. Rarer gear gives stronger cards (about 10% a step), from
# rare up an extra keyword or effect, and unique items a signature passive (see cards).
RARITIES: list[str] = ["common", "uncommon", "rare", "epic", "legendary", "unique"]
MAGIC_BONUS = {"common": 0, "uncommon": 1, "rare": 2, "epic": 2, "legendary": 3, "unique": 3}
RARITY_PRICE = {"common": 0, "uncommon": 150, "rare": 900, "epic": 3000, "legendary": 8000, "unique": 15000}
SELL_RATE = 0.5
# Gear slots: weapon, off-hand (a shield or a light second weapon), armor, cape, two rings,
# two earrings, an amulet and a belt.
WEARABLE = ("weapon", "armor", "shield", "cape", "ring", "earring", "amulet", "belt")
TRINKETS = ("cape",)  # gives a card or two and one passive
ACCESSORIES = ("ring", "earring", "amulet", "belt")  # give feats (play/cards/feats.py)
PAIRED = {"ring": 2, "earring": 2}  # kinds worn two at a time
SLOTS = ("weapon", "offhand", "armor", "cape", "ring1", "ring2", "earring1", "earring2", "amulet", "belt")
# The lowest level that can use gear of each rarity, wherever it came from.
RARITY_LEVEL = {"common": 1, "uncommon": 3, "rare": 6, "epic": 16, "legendary": 26, "unique": 26}


def rarity_rank(rarity: str | None) -> int:
    """0 for common up to 5 for unique."""
    return RARITIES.index(rarity) if rarity in RARITIES else 0
ARMOR_TRAINING = ["none", "light", "medium", "heavy"]

# kind: weapon | armor | shield | consumable | gear
BASES: dict[str, dict[str, Any]] = {
    # weapons: damage die, properties
    "dagger": {"kind": "weapon", "label": "Dagger", "damage": "1d4", "props": ["finesse", "light", "thrown"], "price": 2},
    "shortsword": {"kind": "weapon", "label": "Shortsword", "damage": "1d6", "props": ["finesse", "light"], "price": 10},
    "longsword": {"kind": "weapon", "label": "Longsword", "damage": "1d8", "props": [], "price": 15},
    "rapier": {"kind": "weapon", "label": "Rapier", "damage": "1d8", "props": ["finesse"], "price": 25},
    "mace": {"kind": "weapon", "label": "Mace", "damage": "1d6", "props": [], "price": 5},
    "warhammer": {"kind": "weapon", "label": "Warhammer", "damage": "1d8", "props": [], "price": 15},
    "spear": {"kind": "weapon", "label": "Spear", "damage": "1d6", "props": ["thrown"], "price": 1},
    "quarterstaff": {"kind": "weapon", "label": "Quarterstaff", "damage": "1d6", "props": [], "price": 2},
    "greataxe": {"kind": "weapon", "label": "Greataxe", "damage": "1d12", "props": ["two_handed", "heavy"], "price": 30},
    "greatsword": {"kind": "weapon", "label": "Greatsword", "damage": "2d6", "props": ["two_handed", "heavy"], "price": 50},
    "shortbow": {"kind": "weapon", "label": "Shortbow", "damage": "1d6", "props": ["ranged", "two_handed"], "price": 25},
    "longbow": {"kind": "weapon", "label": "Longbow", "damage": "1d8", "props": ["ranged", "two_handed", "heavy"], "price": 50},
    "crossbow": {"kind": "weapon", "label": "Light crossbow", "damage": "1d8", "props": ["ranged", "two_handed"], "price": 25},
    # armor: base AC, DEX cap (None = no cap), training needed
    "padded": {"kind": "armor", "label": "Padded armor", "ac": 11, "dex_cap": None, "training": "light", "price": 5},
    "leather": {"kind": "armor", "label": "Leather armor", "ac": 11, "dex_cap": None, "training": "light", "price": 10},
    "studded_leather": {"kind": "armor", "label": "Studded leather", "ac": 12, "dex_cap": None, "training": "light", "price": 45},
    "hide": {"kind": "armor", "label": "Hide armor", "ac": 12, "dex_cap": 2, "training": "medium", "price": 10},
    "chain_shirt": {"kind": "armor", "label": "Chain shirt", "ac": 13, "dex_cap": 2, "training": "medium", "price": 50},
    "scale_mail": {"kind": "armor", "label": "Scale mail", "ac": 14, "dex_cap": 2, "training": "medium", "price": 50},
    "chain_mail": {"kind": "armor", "label": "Chain mail", "ac": 16, "dex_cap": 0, "training": "heavy", "price": 75},
    "plate": {"kind": "armor", "label": "Plate armor", "ac": 18, "dex_cap": 0, "training": "heavy", "price": 1500},
    "shield": {"kind": "shield", "label": "Shield", "ac": 2, "training": "medium", "price": 10},
    # capes, rings and amulets: a card or two and one passive each (cards only)
    "cloak": {"kind": "cape", "label": "Cloak", "price": 20},
    "mantle": {"kind": "cape", "label": "Mantle", "price": 40},
    "ring": {"kind": "ring", "label": "Ring", "price": 30},
    "earring": {"kind": "earring", "label": "Earring", "price": 30},
    "amulet": {"kind": "amulet", "label": "Amulet", "price": 30},
    "belt": {"kind": "belt", "label": "Belt", "price": 25},
    # consumables: heal dice
    "healing_potion": {"kind": "consumable", "label": "Potion of healing", "heal": "2d4+2", "price": 50},
    "greater_healing_potion": {"kind": "consumable", "label": "Potion of greater healing", "heal": "4d4+4", "price": 150},
    # everyday gear: no numbers, just useful in the story
    "rations": {"kind": "gear", "label": "Rations (1 day)", "price": 1},
    # mounts (play/mounts.py): ridden, stabled, bought, traded
    "mount": {"kind": "mount", "label": "Mount", "price": 80},
    "mount_horn": {"kind": "horn", "label": "Mount Horn", "price": 40},
    "rope": {"kind": "gear", "label": "Rope, 50 feet", "price": 1},
    "torch": {"kind": "gear", "label": "Torch", "price": 1},
    "tools": {"kind": "gear", "label": "Tools or kit", "price": 15},
    "trinket": {"kind": "gear", "label": "Trinket or keepsake", "price": 1},
    "treasure": {"kind": "gear", "label": "Valuable (gem, art, jewellery)", "price": 25},
    # a technique scroll: teaches the card it holds (``item["card"]``) for good; made by code
    "scroll": {"kind": "scroll", "label": "Technique scroll", "price": 20},
    # what skills gather (ore, logs, fish, herbs, hides); the skill sets its name and price
    "material": {"kind": "material", "label": "Material", "price": 1},
}  # fmt: skip


def base_names() -> list[str]:
    return list(BASES)


def make_item(
    base: str,
    name: str | None = None,
    rarity: str = "common",
    description: str = "",
    qty: int = 1,
    source: str = "",
    level: int = 1,
) -> dict[str, Any]:
    """A concrete item: the base type's numbers plus a name, rarity and story.

    ``level`` is the level of whoever earned it (the fight, quest or hero it came from):
    gear needs that level, or its rarity's floor, to equip."""
    if base not in BASES:
        raise ValueError(f"Unknown item type {base!r}")
    b = BASES[base]
    if rarity not in RARITIES or b["kind"] in ("gear", "consumable", "material"):
        rarity = "common"
    bonus = MAGIC_BONUS[rarity] if b["kind"] in ("weapon", "armor", "shield") else 0
    label = b["label"]
    item: dict[str, Any] = {
        "id": uuid.uuid4().hex[:10],
        "base": base,
        "kind": b["kind"],
        "name": (name or "").strip() or (f"{label} +{bonus}" if bonus else label),
        "type_label": label,
        "rarity": rarity,
        "description": description.strip(),
        "qty": max(1, int(qty)),
        "equipped": False,
        "bonus": bonus,
        "price": item_price(base, rarity),
        "source": source,
    }
    if b["kind"] in WEARABLE:
        item["level"] = required_level(rarity, min(int(level or 1), 100))
        if int(level or 1) > 100:  # Endgame gear (app/play/tiers.py): stronger, still worn at 100
            item["power"] = int(level)
    for k in ("damage", "props", "ac", "dex_cap", "training", "heal"):
        if k in b:
            item[k] = b[k]
    return item


def required_level(rarity: str, level: int = 1) -> int:
    return max(RARITY_LEVEL.get(rarity, 1), max(1, int(level or 1)))


def level_of(item: dict[str, Any]) -> int:
    """The level an item needs (items from before level requirements need none)."""
    return max(1, int(item.get("level") or 1))


def item_price(base: str, rarity: str) -> int:
    b = BASES[base]
    extra = (
        RARITY_PRICE.get(rarity, 0) if b["kind"] in WEARABLE else 0
    )
    if b["kind"] in ("consumable", "scroll") and rarity != "common":
        extra = RARITY_PRICE.get(rarity, 0) // 3
    from app.rules import rulebook

    return max(1, round((b["price"] + extra) * rulebook.num("economy.prices")))


def sell_price(item: dict[str, Any]) -> int:
    return max(0, int(item["price"] * SELL_RATE))


def describe_stats(item: dict[str, Any]) -> str:
    """'1d8 slashing +1', 'AC 14 (+DEX up to 2)', 'heals 2d4+2'."""
    if item["kind"] == "weapon":
        props = [p.replace("_", "-") for p in item.get("props", [])]
        bonus = f", +{item['bonus']} to hit and damage" if item["bonus"] else ""
        return f"{item['damage']} damage{bonus}" + (
            f" ({', '.join(props)})" if props else ""
        )
    if item["kind"] == "armor":
        cap = item.get("dex_cap")
        dex = " + DEX" if cap is None else (f" + DEX (max {cap})" if cap else "")
        return f"AC {item['ac'] + item['bonus']}{dex}, {item['training']} armor"
    if item["kind"] == "shield":
        return f"+{item['ac'] + item['bonus']} AC"
    if item["kind"] == "consumable":
        return f"heals {item['heal']} HP"
    return ""


# ---- what a character carries ---------------------------------------------------------


def can_wear(training: str, item: dict[str, Any]) -> bool:
    need = item.get("training")
    if not need:
        return True
    return ARMOR_TRAINING.index(training or "none") >= ARMOR_TRAINING.index(need)


def equipped(inv: list[dict[str, Any]], kind: str) -> dict[str, Any] | None:
    """What's worn of a kind. For "weapon", the main-hand weapon (see ``offhand``)."""
    return next((i for i in inv if i["equipped"] and i["kind"] == kind and not i.get("offhand")), None)


def worn_all(inv: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    """Every worn item of a kind (two rings, two earrings), first slot first."""
    out = [i for i in inv if i["equipped"] and i["kind"] == kind and not i.get("offhand")]
    return sorted(out, key=lambda i: i.get("slot", ""))


def slot_of(item: dict[str, Any]) -> str:
    """Which slot a worn item is in (for the gear screen)."""
    if item.get("offhand"):
        return "offhand"
    if item["kind"] in PAIRED:
        return item.get("slot") or f"{item['kind']}1"
    return "offhand" if item["kind"] == "shield" else item["kind"]


def offhand(inv: list[dict[str, Any]]) -> dict[str, Any] | None:
    """A light weapon carried in the off hand, if any."""
    return next((i for i in inv if i["equipped"] and i.get("offhand")), None)


def can_offhand(item: dict[str, Any]) -> bool:
    return item["kind"] == "weapon" and "light" in item.get("props", [])


def equip(sheet: dict[str, Any], item_id: str, on: bool = True, slot: str | None = None) -> str:
    """Equip or unequip an item in place. Returns a one-line note. Raises ValueError.

    One item per slot. ``slot="offhand"`` puts a light weapon in the off hand, beside a
    one-handed main weapon and instead of a shield."""
    inv = sheet.setdefault("inventory", [])
    item = next((i for i in inv if i["id"] == item_id), None)
    if item is None:
        raise ValueError("You don't have that")
    if item["kind"] not in WEARABLE:
        raise ValueError("That isn't something you wear or wield")
    if not on:
        if item.get("artifact_slot") and len([i for i in inv if i.get("equipped") and i.get("artifact")]) > 1:
            raise ValueError("Take off one of your artifacts first: this cape is what lets you wear two")
        item["equipped"] = False
        item.pop("offhand", None)
        item.pop("slot", None)
        recompute(sheet)
        return f"You put away {item['name']}."
    if item.get("artifact") and not item.get("equipped"):  # Artifacts of Power (play/artifacts.py)
        two = any(i.get("equipped") and i.get("artifact_slot") for i in inv) or bool(item.get("artifact_slot"))
        where = "offhand" if slot == "offhand" else item["kind"]
        others = [i for i in inv if i.get("equipped") and i.get("artifact") and i is not item and slot_of(i) != where]
        if len(others) + 1 > (2 if two else 1):
            raise ValueError("You can wear one artifact" + (", or two" if two else " (two with a rare cape that allows it)"))
    need = level_of(item)
    if int(sheet.get("level", 1)) < need:
        raise ValueError(f"{item['name']} needs level {need}")
    if not can_wear(sheet.get("armor_training", "none"), item):
        raise ValueError(
            f"You aren't trained to use {item['training']} armor or shields"
        )
    to_offhand = slot == "offhand"
    if to_offhand and not can_offhand(item):
        raise ValueError("Only a light weapon fits in your off hand")
    notes = []

    def put_away(other: dict[str, Any] | None) -> None:
        if other and other is not item:
            other["equipped"] = False
            other.pop("offhand", None)
            other.pop("slot", None)
            notes.append(other["name"])

    main = equipped(inv, "weapon")
    if to_offhand:
        if main is item:
            raise ValueError("That's already in your main hand")
        if main and "two_handed" in main.get("props", []):
            put_away(main)
        put_away(offhand(inv))
        put_away(equipped(inv, "shield"))
    elif item["kind"] in PAIRED:
        kind = item["kind"]
        worn = [i for i in worn_all(inv, kind) if i is not item]
        names = [f"{kind}{n + 1}" for n in range(PAIRED[kind])]
        want = slot if slot in names else None
        taken = {i.get("slot") or names[0]: i for i in worn}
        if want is None:  # the first free slot, else the first
            want = next((n for n in names if n not in taken), names[0])
        put_away(taken.get(want))
        item["slot"] = want
    else:
        put_away(equipped(inv, item["kind"]))
        if offhand(inv) is item:
            item.pop("offhand", None)
        if item["kind"] == "weapon" and "two_handed" in item.get("props", []):
            put_away(equipped(inv, "shield"))
            put_away(offhand(inv))
        if item["kind"] == "shield":
            put_away(offhand(inv))
            if main and "two_handed" in main.get("props", []):
                put_away(main)
    item["equipped"] = True
    if to_offhand:
        item["offhand"] = True
    recompute(sheet)
    away = f" (put away {', '.join(notes)})" if notes else ""
    where = " in your off hand" if to_offhand else ""
    return f"You equip {item['name']}{where}{away}."


def recompute(sheet: dict[str, Any]) -> None:
    """Armor class from what's worn."""
    inv = sheet.get("inventory", [])
    dex = sheet["abilities"]["DEX"]["mod"]
    armor = equipped(inv, "armor")
    if armor:
        cap = armor.get("dex_cap")
        ac = armor["ac"] + armor["bonus"] + (dex if cap is None else min(dex, cap))
    else:
        ac = 10 + dex
    shield = equipped(inv, "shield")
    if shield:
        ac += shield["ac"] + shield["bonus"]
    sheet["armor_class"] = ac


def add_item(sheet: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    """Put an item in the pack; identical plain items stack."""
    inv = sheet.setdefault("inventory", [])
    if item["kind"] in ("consumable", "gear", "material") and not item["description"]:
        same = next(
            (
                i
                for i in inv
                if i["base"] == item["base"]
                and i["name"] == item["name"]
                and i["rarity"] == item["rarity"]
            ),
            None,
        )
        if same:
            same["qty"] += item["qty"]
            return same
    inv.append(item)
    return item


def remove_item(sheet: dict[str, Any], item_id: str, qty: int = 1) -> dict[str, Any]:
    inv = sheet.get("inventory", [])
    item = next((i for i in inv if i["id"] == item_id), None)
    if item is None:
        raise ValueError("You don't have that")
    qty = max(1, min(qty, item["qty"]))
    if qty >= item["qty"]:
        inv.remove(item)
        if item["equipped"]:
            item["equipped"] = False
            recompute(sheet)
        return {**item, "qty": qty}
    item["qty"] -= qty
    return {**item, "qty": qty, "id": uuid.uuid4().hex[:10]}


def weapon_profile(sheet: dict[str, Any], weapon: dict[str, Any]) -> dict[str, Any]:
    abil = sheet["abilities"]
    props = weapon.get("props", [])
    if "ranged" in props:
        ability = "DEX"
    elif "finesse" in props:
        ability = "DEX" if abil["DEX"]["mod"] > abil["STR"]["mod"] else "STR"
    else:
        ability = "STR"
    m = abil[ability]["mod"] + weapon["bonus"]
    return {
        "attack_bonus": abil[ability]["mod"]
        + sheet["proficiency_bonus"]
        + weapon["bonus"],
        "damage": f"{weapon['damage']}{m:+d}" if m else weapon["damage"],
        "attack_name": weapon["name"],
        "ability": ability,
        "ranged": "ranged" in props,
    }


def average(expr: str) -> float:
    """Average of a dice expression like 1d8+2 or 2d6."""
    head, _, tail = expr.replace("-", "+-").partition("+")
    n, _, s = head.partition("d")
    avg = int(n or 1) * (int(s) + 1) / 2
    return avg + (int(tail) if tail else 0)


# ---- starting kits ----------------------------------------------------------------------

KITS: dict[str, list[str]] = {
    "martial": ["longsword", "shield", "healing_potion", "rations", "rope"],
    "skirmisher": ["shortsword", "shortbow", "healing_potion", "rations", "rope"],
    "caster": ["quarterstaff", "dagger", "healing_potion", "rations", "torch"],
    "support": ["mace", "shield", "healing_potion", "healing_potion", "rations"],
    "hybrid": ["spear", "dagger", "healing_potion", "rations", "torch"],
}
STARTING_RATIONS = 10  # a ration a day on the road (play/rations.py)
KIT_ARMOR = {
    "heavy": "chain_mail",
    "medium": "chain_shirt",
    "light": "leather",
    "none": None,
}


def starting_kit(sheet: dict[str, Any]) -> None:
    """Give a new hero the gear of their calling and equip the best of it."""
    role = sheet.get("class_role") or "martial"
    training = sheet.get("armor_training", "none")
    bases = list(KITS.get(role, KITS["martial"]))
    if role == "skirmisher" and training in ("medium", "heavy"):
        training = "light"  # skirmishers travel light
    armor = KIT_ARMOR.get(training)
    if armor:
        bases.insert(0, armor)
    for base in bases:
        item = make_item(base, source="starting kit", qty=STARTING_RATIONS if base == "rations" else 1)
        if item["kind"] == "shield" and not can_wear(training, item):
            continue
        add_item(sheet, item)
    inv = sheet["inventory"]
    for kind in ("armor", "shield", "weapon"):
        first = next((i for i in inv if i["kind"] == kind), None)
        if first:
            try:
                equip(sheet, first["id"])
            except ValueError:
                pass
    recompute(sheet)


# ---- naming a found item's kind ------------------------------------------------------------

# Words that give away what kind of item something is, most telling first. Phrases are
# checked before single words, so "greater healing draught" isn't read as a plain potion
# and "chain shirt" isn't read as chain mail.
KIND_PHRASES: list[tuple[str, str]] = [
    ("greater healing", "greater_healing_potion"), ("chain shirt", "chain_shirt"),
    ("chain mail", "chain_mail"), ("studded leather", "studded_leather"), ("scale mail", "scale_mail"),
    ("thieves' tools", "tools"), ("thieves tools", "tools"), ("light crossbow", "crossbow"),
]  # fmt: skip
KIND_WORDS: dict[str, str] = {
    # weapons
    "dagger": "dagger", "knife": "dagger", "dirk": "dagger", "stiletto": "dagger", "shiv": "dagger",
    "shortsword": "shortsword", "sabre": "shortsword", "saber": "shortsword", "cutlass": "shortsword",
    "scimitar": "shortsword", "falchion": "shortsword", "longsword": "longsword", "sword": "longsword",
    "blade": "longsword", "broadsword": "longsword", "rapier": "rapier", "foil": "rapier",
    "mace": "mace", "club": "mace", "cudgel": "mace", "flail": "mace", "morningstar": "mace",
    "hammer": "warhammer", "warhammer": "warhammer", "maul": "warhammer", "spear": "spear",
    "pike": "spear", "trident": "spear", "javelin": "spear", "lance": "spear", "halberd": "spear",
    "glaive": "spear", "staff": "quarterstaff", "quarterstaff": "quarterstaff", "stave": "quarterstaff",
    "axe": "greataxe", "greataxe": "greataxe", "hatchet": "greataxe", "greatsword": "greatsword",
    "claymore": "greatsword", "zweihander": "greatsword", "shortbow": "shortbow", "longbow": "longbow",
    "bow": "shortbow", "crossbow": "crossbow",
    # armour and shields
    "plate": "plate", "breastplate": "plate", "chainmail": "chain_mail", "hauberk": "chain_mail",
    "mail": "chain_mail", "scale": "scale_mail", "brigandine": "studded_leather", "studded": "studded_leather",
    "hide": "hide", "furs": "hide", "pelt": "hide", "leather": "leather", "jerkin": "leather",
    "armor": "leather", "armour": "leather", "padded": "padded", "gambeson": "padded",
    "quilted": "padded", "shield": "shield", "buckler": "shield",
    # potions
    "potion": "healing_potion", "elixir": "healing_potion", "tonic": "healing_potion",
    "draught": "healing_potion", "philter": "healing_potion", "salve": "healing_potion",
    "poultice": "healing_potion",
    # gear
    "rations": "rations", "bread": "rations", "provisions": "rations", "jerky": "rations",
    "cheese": "rations", "food": "rations", "rope": "rope", "cord": "rope", "torch": "torch",
    "lantern": "torch", "candle": "torch", "tools": "tools", "kit": "tools", "lockpick": "tools",
    "lockpicks": "tools", "gem": "treasure", "jewel": "treasure", "ruby": "treasure",
    "emerald": "treasure", "sapphire": "treasure", "diamond": "treasure", "pearl": "treasure",
    "necklace": "treasure", "crown": "treasure", "chalice": "treasure", "goblet": "treasure",
    "idol": "treasure", "statuette": "treasure", "jewellery": "treasure", "jewelry": "treasure",
}  # fmt: skip


def guess_base(name: str, description: str = "") -> str:
    """The item kind a DM-written find most likely is, from its name, then its description.

    The DM only names and describes what the player finds; this picks the kind whose
    numbers the game uses. Anything unrecognised is a trinket.
    """
    for text in (name, description):
        low = " " + re.sub(r"[^a-z' ]+", " ", (text or "").lower()) + " "
        for phrase, base in KIND_PHRASES:
            if f" {phrase} " in low:
                return base
        for word in low.split():
            if word in KIND_WORDS:
                return KIND_WORDS[word]
    return "trinket"
