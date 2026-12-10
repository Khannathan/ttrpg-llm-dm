"""Naval combat: ship against ship, as a card fight.

At sea, each player's ship is their fighter: its hull is its HP and its deck comes from
the ship (``deck``): broadsides from its guns, bracing and patching from its crew, and
the captain's level sets how hard every card hits. With several players the fleet fights
together, each player playing their own ship. The foes are ships and things of the deep:
pirates, a navy hunting someone wanted by its faction, and sea monsters (``SEA_BEASTS`` and
any of the world's own animals that live in water).

The hero's side may **board** an enemy ship that is down to half its hull or less: the
naval fight ends there and a normal card fight begins on its deck, the party against the
crew. A won boarding takes a prize, and sometimes the ship itself.

Hull is counted so a sloop (60 hull) is as tough as a hero of the captain's level
(``hp_of``); foes hit like they would against such a hero, so a galleon's thick hull
really does last longer.
"""

from __future__ import annotations

import random
from typing import Any

from app.play import ships as shp
from app.play.cards import catalog as cat
from app.play.cards import engine as eng

REF_HULL = 60  # a ship with this hull is as tough as a hero of the captain's level
PIRATE_ODDS = 0.07  # a day at sea
NAVY_ODDS = 0.25  # of the sea's trouble, while a faction wants the player
BOARD_AT = 0.5  # an enemy ship at or below this share of its hull can be boarded
PRIZE_GOLD = 40  # per captain level, for a won boarding
CAPTURE_ODDS = 0.3
PIRATES = (
    {"name": "Pirate sloop", "threat": "standard", "count": 1, "attack_name": "a ragged broadside", "ship": "sloop"},
    {"name": "Pirate brig", "threat": "elite", "count": 1, "attack_name": "a roaring broadside", "ship": "brig"},
    {"name": "Corsair galley", "threat": "standard", "count": 2, "attack_name": "fire arrows", "ship": "sloop"},
)
WATER_WORDS = ("shark", "whale", "serpent", "crab", "eel", "squid", "kraken", "octopus", "leviathan", "ray", "fish", "sea")


def hp_of(hull: int, level: int) -> int:
    from app.play import grind as grd

    return max(1, round(hull / REF_HULL * grd.reference_hp(level)))


def hull_of(hp: int, level: int) -> int:
    from app.play import grind as grd

    return max(0, round(hp * REF_HULL / grd.reference_hp(level)))


def deck(ship: dict[str, Any], level: int) -> list[dict[str, Any]]:
    t = shp.TYPES[ship["type"]]
    guns, crew = int(t["guns"]), int(t["crew"])
    hit = cat.budget(1, level)
    out = []
    if guns:
        out += [
            cat.card("ship:broadside", "Broadside", "attack", 1, "foe", [{"do": "damage", "amount": cat._amount(hit * 1.1)}], source=ship["name"])
            for _ in range(min(6, guns + 2))
        ]
        if guns >= 3:
            out.append(cat.card("ship:chain", "Chain shot", "attack", 2, "all_foes",
                                [{"do": "damage", "amount": cat._amount(cat.budget(2, level) / cat.AREA_FACTOR)}], source=ship["name"]))  # fmt: skip
    else:
        out += [
            cat.card("ship:hooks", "Oars and boathooks", "attack", 1, "foe", [{"do": "damage", "amount": cat._amount(hit * 0.8)}], source=ship["name"])
            for _ in range(4)
        ]
    out += [
        cat.card("ship:brace", "Brace for impact", "guard", 1, "self",
                 [{"do": "guard", "amount": cat._amount(hit, cat.PRICE["guard"])}], source=ship["name"])  # fmt: skip
        for _ in range(3)
    ]
    out += [
        cat.card("ship:patch", "Bail and patch", "technique", 1, "self",
                 [{"do": "heal", "amount": cat._amount(hit, cat.PRICE["heal"])}], source=ship["name"])  # fmt: skip
        for _ in range(1 + (crew >= 4) + (crew >= 12))
    ]
    if crew >= 12:
        out.append(cat.card("ship:volley", "Marines' volley", "attack", 1, "all_foes",
                            [{"do": "damage", "amount": cat._amount(hit / cat.AREA_FACTOR)}], source=ship["name"]))  # fmt: skip
    return out


def fighter(sheet: dict[str, Any], uid: str, controlled: str = "player") -> dict[str, Any]:
    ship = shp.active(sheet)
    level = int(sheet.get("level", 1))
    hp = hp_of(int(ship["hull"]), level)
    f = eng.hero(ship["name"], hp, hp_of(int(ship["max_hull"]), level), deck(ship, level), uid=uid, row="front",
                 controlled=controlled, character_id=sheet["id"], role="martial", level=level)  # fmt: skip
    f["ship"] = ship["id"]
    return f


def sea_beasts(store: Any, hex_: Any) -> list[dict[str, Any]]:
    """The sea's monsters: the game's own, and the region's animals that live in water."""
    from app.play import pets

    out = [dict(b) for b in shp.SEA_BEASTS]
    for a in pets.animals_here(store, hex_):
        words = f"{a['name']} {a.get('description', '')}".lower()
        if any(w in words for w in WATER_WORDS) and a.get("temperament") != "docile":
            tier = int(a.get("tier", 2))
            out.append({"name": a["name"], "threat": "elite" if tier >= 4 else "standard", "count": 1 if tier >= 4 else 2,
                        "attack_name": a.get("attack_name") or "its jaws", "description": a.get("description", "")})  # fmt: skip
    return out


def roll(rng: random.Random, days: int, wanted: list[dict[str, Any]]) -> dict[str, Any] | None:
    """A ship-to-ship fight on one of the days at sea (or None). Monsters come with the
    sea's other trouble (``ships.roll_sea``) and are fought here too (``beast_event``)."""
    for d in range(1, max(0, days) + 1):
        r = rng.random()
        if r < PIRATE_ODDS:
            if wanted and rng.random() < NAVY_ODDS:
                by = wanted[0]["name"]
                return {"kind": "navy", "day": d, "by": by,
                        "specs": [{"name": f"Warship of {by}", "threat": "elite", "count": 1 + (rng.random() < 0.4),
                                   "attack_name": "a disciplined broadside", "ship": "brig"}]}  # fmt: skip
            spec = dict(rng.choice(PIRATES))
            return {"kind": "pirates", "day": d, "specs": [spec]}
    return None


def beast_event(rng: random.Random, store: Any, hex_: Any, day: int) -> dict[str, Any]:
    return {"kind": "beast", "day": day, "specs": [dict(rng.choice(sea_beasts(store, hex_)))]}


def foe_specs(event: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for s in event["specs"]:
        spec = {k: v for k, v in s.items() if k != "ship"}
        spec.setdefault("ranged", True)
        spec.setdefault("description", "A ship bearing down on yours." if s.get("ship") else "Something from the deep.")
        out.append(spec)
    return out


def boardable(battle: dict[str, Any]) -> list[dict[str, Any]]:
    """Enemy ships low enough to board (monsters can't be boarded)."""
    if (battle.get("naval") or {}).get("kind") == "beast":
        return []
    return [f for f in eng.foes(battle) if f["hp"] <= f["max_hp"] * BOARD_AT]


def crew_specs(target: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    who = "Sailor" if kind == "navy" else "Pirate"
    return [
        {"name": f"{who}", "threat": "standard", "count": 2, "attack_name": "a cutlass", "ranged": False,
         "description": f"Crew of {target['name']}, fighting for their deck."},
        {"name": f"{'Bosun' if kind == 'navy' else 'Pirate captain'}", "threat": "elite", "count": 1, "attack_name": "a boarding axe",
         "ranged": False, "description": f"Commands {target['name']}."},
    ]  # fmt: skip


def sync_hulls(battle: dict[str, Any], sheets: list[dict[str, Any]]) -> None:
    """Copy each ship fighter's HP back to its hull."""
    by_id = {s["id"]: s for s in sheets}
    for f in battle["fighters"]:
        if f.get("ship") and f.get("character_id") in by_id:
            sheet = by_id[f["character_id"]]
            ship = next((s for s in shp.owned(sheet) if s["id"] == f["ship"]), None)
            if ship:
                ship["hull"] = max(1, min(int(ship["max_hull"]), hull_of(int(f["hp"]), int(sheet.get("level", 1)))))
