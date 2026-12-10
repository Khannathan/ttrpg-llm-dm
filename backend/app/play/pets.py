"""Pets: animals that travel with a hero.

A hero tames one of the animals of the region they stand in (world meta "nature") with a
ration and an Animal Handling check, buys one from a pet seller in a town, or now and then
finds one on the fallen. They keep up to ``MAX_OWNED`` and choose one to be active, in the
pet slot. The active pet:

* fights beside the party as a small ally with its own few cards, played by the game with
  its intent shown like a companion's, without taking a party spot;
* adds to one kind of check (its *knack*: a bird's sharp eyes help Perception, a hound's
  nose Survival...);
* now and then finds something after a won fight;
* earns a share of the fight's XP and levels up (1-``MAX_LEVEL``), growing stronger.

Rarity follows the animal's tier (1 common ... 6 legendary/unique) and sets how strong the
pet is and how hard it is to tame.
"""

from __future__ import annotations

import random
import re
import uuid
import zlib
from typing import Any

from app.play.cards import catalog as cat
from app.play.cards import engine as eng
from app.play.cards import foes as foe_
from app.rules import items as itm

MAX_OWNED = 6
MAX_LEVEL = 20
XP_SHARE = 0.25  # of each fight's XP
XP_PER_LEVEL = 400  # XP to reach pet level L: XP_PER_LEVEL * (L-1)^1.5
TAME_FOOD = 1  # rations
TAME_DC = (11, 13, 15, 17, 19, 21)  # by tier 1-6
FIND_CHANCE = 0.12  # after a won fight, a pet with the "fetch" knack
DROP_CHANCE = {"elite": 0.004, "boss": 0.02}
RARITY = ("common", "uncommon", "rare", "epic", "legendary", "unique")
PRICE = (60, 180, 600)  # pet sellers' prices for tiers 1-3
KNACKS: dict[str, dict[str, Any]] = {
    "eyes": {"skill": "Perception", "text": "sharp eyes"},
    "nose": {"skill": "Survival", "text": "a keen nose"},
    "stealth": {"skill": "Stealth", "text": "a quiet way"},
    "charm": {"skill": "Persuasion", "text": "a winning way with people"},
    "fetch": {"skill": "Investigation", "text": "a habit of bringing things back"},
}
_WORDS = (
    ("eyes", ("hawk", "owl", "eagle", "falcon", "crow", "raven", "bird", "kestrel", "kite")),
    ("nose", ("hound", "dog", "wolf", "jackal", "fox", "boar", "hog", "bear")),
    ("stealth", ("cat", "lynx", "snake", "serpent", "lizard", "spider", "panther", "weasel")),
    ("fetch", ("rat", "monkey", "magpie", "otter", "ferret", "squirrel", "mouse")),
)


def knack_of(name: str, text: str = "") -> str:
    words = set(re.findall(r"[a-z]+", f"{name} {text}".lower()))
    for k, keys in _WORDS:
        if words & set(keys):
            return k
    return list(KNACKS)[zlib.crc32(name.lower().encode()) % len(KNACKS)]


def make(animal: dict[str, Any], source: str, level: int = 1) -> dict[str, Any]:
    tier = max(1, min(6, int(animal.get("tier", 1))))
    return {
        "id": f"pet:{uuid.uuid4().hex[:8]}",
        "name": animal.get("pet_name") or animal["name"],
        "species": animal["name"],
        "description": animal.get("description", ""),
        "tier": tier,
        "rarity": RARITY[tier - 1],
        "knack": knack_of(animal["name"], animal.get("description", "")),
        "attack_name": animal.get("attack_name") or "teeth and claws",
        "level": max(1, min(MAX_LEVEL, int(level))),
        "xp": 0,
        "source": source,
    }


def of(sheet: dict[str, Any]) -> dict[str, Any]:
    p = sheet.setdefault("pets", {})
    p.setdefault("owned", [])
    p.setdefault("active", None)
    return p


def active(sheet: dict[str, Any]) -> dict[str, Any] | None:
    p = sheet.get("pets") or {}
    return next((x for x in p.get("owned") or [] if x["id"] == p.get("active")), None)


def adopt(sheet: dict[str, Any], pet: dict[str, Any]) -> None:
    p = of(sheet)
    if len(p["owned"]) >= MAX_OWNED:
        raise ValueError(f"You can keep {MAX_OWNED} pets. Let one go first.")
    p["owned"].append(pet)
    if not p["active"]:
        p["active"] = pet["id"]


def set_active(sheet: dict[str, Any], pet_id: str | None) -> None:
    p = of(sheet)
    if pet_id and not any(x["id"] == pet_id for x in p["owned"]):
        raise ValueError("You don't have that pet")
    p["active"] = pet_id


def release(sheet: dict[str, Any], pet_id: str) -> dict[str, Any]:
    p = of(sheet)
    pet = next((x for x in p["owned"] if x["id"] == pet_id), None)
    if not pet:
        raise ValueError("You don't have that pet")
    p["owned"].remove(pet)
    if p["active"] == pet_id:
        p["active"] = None
    return pet


def rename(sheet: dict[str, Any], pet_id: str, name: str) -> None:
    name = " ".join(name.split())[:30]
    pet = next((x for x in of(sheet)["owned"] if x["id"] == pet_id), None)
    if not pet or not name:
        raise ValueError("Give your pet a name")
    pet["name"] = name


# ---- growing ------------------------------------------------------------------------


def xp_for(level: int) -> int:
    return round(XP_PER_LEVEL * max(0, level - 1) ** 1.5)


def gain(pet: dict[str, Any], xp: int) -> bool:
    """Add XP; True if the pet levelled up."""
    pet["xp"] = int(pet.get("xp", 0)) + max(0, int(xp))
    before = pet["level"]
    while pet["level"] < MAX_LEVEL and pet["xp"] >= xp_for(pet["level"] + 1):
        pet["level"] += 1
    return pet["level"] > before


def strength(pet: dict[str, Any]) -> float:
    """How strong a pet is, as a share of a minion: rarity and level both count."""
    return (0.5 + 0.1 * (pet["tier"] - 1)) * (0.6 + 0.4 * pet["level"] / MAX_LEVEL)


def check_bonus(sheet: dict[str, Any], skill: str) -> int:
    pet = active(sheet)
    if not pet or KNACKS[pet["knack"]]["skill"].lower() != (skill or "").lower():
        return 0
    return 1 + pet["level"] // 8 + (1 if pet["tier"] >= 4 else 0)


# ---- in fights -------------------------------------------------------------------------


def fighter(pet: dict[str, Any], hero_level: int, uid: str = "pet1") -> dict[str, Any]:
    """The pet as a small ally: a few bites and a dodge, played by the game."""
    share = strength(pet)
    level = max(1, int(hero_level))
    hp = max(4, round(foe_.FOE_STATS["minion"]["hp"] * cat.power(level) * share * 2))
    bite = cat._amount(cat.budget(1, level) * share)
    deck = [
        cat.card("pet:bite", f"{pet['name']}: {pet['attack_name'].capitalize()}", "attack", 1, "foe",
                 [{"do": "damage", "amount": max(1, bite)}], source=pet["name"])  # fmt: skip
        for _ in range(4)
    ]
    deck += [
        cat.card("pet:dodge", f"{pet['name']}: Dodge", "guard", 1, "self",
                 [{"do": "guard", "amount": max(1, cat._amount(cat.budget(1, level) * share, cat.PRICE["guard"]))}],
                 source=pet["name"])  # fmt: skip
        for _ in range(2)
    ]
    h = eng.hero(pet["name"], hp, hp, deck, uid=uid, row="front", controlled="ai", role="skirmisher", level=level)
    h["helper"] = True
    h["pet"] = pet["id"]
    return h


def find(rng: random.Random, pet: dict[str, Any] | None, level: int) -> dict[str, Any] | None:
    """Something a fetching pet brings back after a won fight."""
    if not pet or pet["knack"] != "fetch" or rng.random() >= FIND_CHANCE:
        return None
    base = rng.choice(["healing_potion", "rations", "trinket", "torch"])
    return itm.make_item(base, source=pet["name"], level=level)


# ---- where pets come from --------------------------------------------------------------


def animals_here(store: Any, hex_: Any) -> list[dict[str, Any]]:
    from app.worldgen import nature

    region = nature.region_at(store, hex_)
    if not region:
        return []
    mine = (store.get_world_meta(nature.META) or {}).get(region["name"].strip().lower()) or {}
    return [a for a in mine.get("animals") or [] if a.get("name")]


def tame_dc(animal: dict[str, Any]) -> int:
    tier = max(1, min(6, int(animal.get("tier", 1))))
    return TAME_DC[tier - 1] + (2 if animal.get("temperament") == "hostile" else 0)


def seller(store: Any, town: dict[str, Any], day: int) -> list[dict[str, Any]]:
    """A town's pet seller: two or three of the region's gentler animals, the same all day."""
    animals = [a for a in animals_here(store, town["data"].get("hex")) if int(a.get("tier", 1)) <= len(PRICE)]
    if not animals:
        return []
    rng = random.Random(f"{town['id']}:{day}:pets")
    picks = rng.sample(animals, min(len(animals), 2 + rng.randint(0, 1)))
    return [
        {"id": f"sale:{town['id']}:{day}:{i}", "animal": a, "price": PRICE[max(1, int(a.get("tier", 1))) - 1],
         "knack": KNACKS[knack_of(a["name"], a.get("description", ""))]["text"]}  # fmt: skip
        for i, a in enumerate(picks)
    ]


def roll_drop(rng: random.Random, foes: list[dict[str, Any]], animals: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Now and then a creature among the fallen leaves a young one behind."""
    if not animals:
        return None
    chance = sum(DROP_CHANCE.get(f.get("threat") or "", 0.0) for f in foes)
    if not chance or rng.random() >= chance:
        return None
    return make(rng.choice(animals), "found")


def view(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    act = (sheet.get("pets") or {}).get("active")
    out = []
    for pet in (sheet.get("pets") or {}).get("owned") or []:
        out.append({
            **pet,
            "active": pet["id"] == act,
            "knack_text": KNACKS[pet["knack"]]["text"],
            "skill": KNACKS[pet["knack"]]["skill"],
            "check_bonus": 1 + pet["level"] // 8 + (1 if pet["tier"] >= 4 else 0),
            "xp_next": xp_for(pet["level"] + 1) if pet["level"] < MAX_LEVEL else None,
        })
    return out
