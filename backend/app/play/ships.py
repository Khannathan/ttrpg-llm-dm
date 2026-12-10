"""Ships: crossing water.

Ship types run from a rowboat (lakes and coastal shallows only) to a galleon (``TYPES``).
A hero buys them at ports (a town beside the water; bigger towns sell bigger ships) or
has one built at their own shipyard (a building in their village or city on the water).
Every hero keeps their ships in ``sheet["ships"]``; each lies at a hex (a port, a shore,
or at anchor out at sea).

Sailing: when every hero in the party has their active ship where the party stands, the
party can set sail as a fleet. A fleet moves over water at the slowest ship's speed and
can cross open ocean only if every ship can; on land it can only put in at the hex it
sails to. Ships need crew: the hero's manpower on the crew job (Manpower add-on), or hired
sailors paid by the day (upkeep). At sea the party eats rations as on the road, may sail
into waters no one has mapped, and meets the sea's own trouble, rolled by code each day:
storms that batter the hull, flotsam worth fishing out, and beasts of the deep (a card
fight). Pirates and ship-to-ship fights come with naval combat. A battered ship is
repaired at a port, for gold.
"""

from __future__ import annotations

import random
import uuid
from typing import Any

from app.worldgen.hexmap import WATER, neighbors

TYPES: dict[str, dict[str, Any]] = {
    "rowboat": {"label": "Rowboat", "speed": 1.0, "ocean": False, "crew": 0, "hull": 20, "hold": 4, "guns": 0, "price": 80, "port": 1},
    "sloop": {"label": "Sloop", "speed": 1.6, "ocean": True, "crew": 4, "hull": 60, "hold": 10, "guns": 1, "price": 600, "port": 2},
    "brig": {"label": "Brig", "speed": 1.4, "ocean": True, "crew": 12, "hull": 120, "hold": 20, "guns": 3, "price": 2000, "port": 3},
    "galleon": {"label": "Galleon", "speed": 1.2, "ocean": True, "crew": 30, "hull": 250, "hold": 40, "guns": 6, "price": 6000, "port": 4},
}  # fmt: skip
PORT_TIER = {"hamlet": 1, "outpost": 1, "village": 2, "port": 3, "town": 3, "fortress": 3, "city": 4, "capital": 4}
SEA_COST = 1.0  # a water hex for a ship of speed 1 (a plains hex on foot)
SELL_RATE = 0.5
REPAIR_GOLD = 2  # per hull point
SAILOR_WAGE = 1  # a hired sailor, a day (without manpower)
BUILD_SHARE = 0.6  # a shipyard builds for this share of the price (plus wood and metal)
BUILD_DAYS = {"rowboat": 1, "sloop": 2, "brig": 4, "galleon": 7}
STORM_ODDS = 0.12  # a day at sea
FLOTSAM_ODDS = 0.1
BEAST_ODDS = 0.06
SEA_BEASTS = (
    {"name": "Reef shark", "threat": "standard", "count": 2, "attack_name": "rows of teeth"},
    {"name": "Giant crab", "threat": "standard", "count": 2, "attack_name": "crushing claws"},
    {"name": "Sea serpent", "threat": "elite", "count": 1, "attack_name": "coils and fangs"},
    {"name": "Kraken arm", "threat": "elite", "count": 2, "attack_name": "a sucker-lined lash"},
)


class ShipError(ValueError):
    pass


def owned(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    return sheet.setdefault("ships", [])


def active(sheet: dict[str, Any]) -> dict[str, Any] | None:
    return next((s for s in owned(sheet) if s.get("active")), None)


def make(kind: str, name: str = "", hex_: Any = None, ready_day: int | None = None) -> dict[str, Any]:
    t = TYPES[kind]
    return {
        "id": f"ship:{uuid.uuid4().hex[:8]}",
        "type": kind,
        "name": name or f"The {t['label']}",
        "hull": t["hull"],
        "max_hull": t["hull"],
        "hex": list(hex_) if hex_ else None,
        "active": False,
        "ready_day": ready_day,
    }


def is_port(store: Any, town: dict[str, Any] | None) -> bool:
    if not town or not town["data"].get("hex") or town["data"].get("status") == "ruined":
        return False
    return touches_water(store, town["data"]["hex"])


def touches_water(store: Any, hex_: Any) -> bool:
    size = store.get_meta("map_size") or {}
    near = neighbors(int(hex_[0]), int(hex_[1]), int(size.get("cols", 0)), int(size.get("rows", 0)))
    return any(c.get("terrain") in WATER for c in store.get_hexes([tuple(n) for n in near]))


def for_sale(store: Any, town: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not is_port(store, town):
        return []
    tier = PORT_TIER.get(town["data"].get("kind", "village"), 2)
    return [{"type": k, **TYPES[k]} for k, t in TYPES.items() if t["port"] <= tier]


def buy(store: Any, sheet: dict[str, Any], town: dict[str, Any], kind: str, name: str = "") -> dict[str, Any]:
    if kind not in {s["type"] for s in for_sale(store, town)}:
        raise ShipError(f"No one in {town['name']} sells a {kind}")
    price = int(TYPES[kind]["price"])
    if int(sheet.get("gold", 0)) < price:
        raise ShipError(f"A {TYPES[kind]['label'].lower()} costs {price} gold")
    sheet["gold"] = int(sheet["gold"]) - price
    ship = make(kind, name, town["data"]["hex"])
    if not active(sheet):
        ship["active"] = True
    owned(sheet).append(ship)
    return ship


def sell(store: Any, sheet: dict[str, Any], town: dict[str, Any], ship_id: str) -> int:
    ship = _here(sheet, ship_id, town["data"].get("hex"))
    if not is_port(store, town):
        raise ShipError("Sell ships at a port")
    gold = round(int(TYPES[ship["type"]]["price"]) * SELL_RATE * int(ship["hull"]) / int(ship["max_hull"]))
    owned(sheet).remove(ship)
    sheet["gold"] = int(sheet.get("gold", 0)) + gold
    return gold


def _here(sheet: dict[str, Any], ship_id: str, hex_: Any) -> dict[str, Any]:
    ship = next((s for s in owned(sheet) if s["id"] == ship_id), None)
    if not ship:
        raise ShipError("No such ship")
    if hex_ is None or list(ship.get("hex") or []) != list(hex_):
        raise ShipError(f"{ship['name']} isn't here")
    return ship


def choose(sheet: dict[str, Any], ship_id: str) -> dict[str, Any]:
    ship = next((s for s in owned(sheet) if s["id"] == ship_id), None)
    if not ship:
        raise ShipError("No such ship")
    for s in owned(sheet):
        s["active"] = s is ship
    return ship


def repair(sheet: dict[str, Any], ship_id: str, hex_: Any) -> int:
    ship = _here(sheet, ship_id, hex_)
    missing = int(ship["max_hull"]) - int(ship["hull"])
    if missing <= 0:
        raise ShipError(f"{ship['name']} is sound")
    gold = missing * REPAIR_GOLD
    if int(sheet.get("gold", 0)) < gold:
        raise ShipError(f"Repairs cost {gold} gold")
    sheet["gold"] = int(sheet["gold"]) - gold
    ship["hull"] = ship["max_hull"]
    return gold


def crew_needed(sheet: dict[str, Any]) -> int:
    s = active(sheet)
    return int(TYPES[s["type"]]["crew"]) if s else 0


def crew_problem(store: Any, sheet: dict[str, Any]) -> str:
    from app.worldgen.settings import addon_on

    need = crew_needed(sheet)
    if not need or not addon_on(store, "manpower"):
        return ""  # hired sailors (paid in upkeep)
    have = int((((sheet.get("manpower") or {}).get("jobs") or {}).get("crew", 0)))
    return "" if have >= need else f"{sheet['name']}'s ship needs {need} crew; {have} of their people are on the crew job"


def fleet_problem(store: Any, sheets: list[dict[str, Any]], here: Any, day: int) -> str:
    """Why this party can't set sail from here ('' if it can)."""
    for h in sheets:
        s = active(h)
        if not s:
            return f"{h['name']} has no ship"
        if list(s.get("hex") or []) != list(here or []):
            return f"{h['name']}'s {s['name']} isn't here"
        if s.get("ready_day") and int(s["ready_day"]) > day:
            return f"{s['name']} isn't finished yet"
        crew = crew_problem(store, h)
        if crew:
            return crew
    return ""


def fleet(sheets: list[dict[str, Any]]) -> dict[str, Any]:
    ships = [active(h) for h in sheets]
    kinds = [TYPES[s["type"]] for s in ships if s]
    return {
        "speed": min((k["speed"] for k in kinds), default=1.0),
        "ocean": all(k["ocean"] for k in kinds) if kinds else False,
        "ships": [s["id"] for s in ships if s],
    }


def water_cost(terrain: str, f: dict[str, Any]) -> float | None:
    if terrain not in WATER:
        return None
    if terrain == "ocean" and not f["ocean"]:
        return None
    return SEA_COST / float(f["speed"])


def move(sheets: list[dict[str, Any]], end: Any) -> None:
    for h in sheets:
        s = active(h)
        if s:
            s["hex"] = list(end)


def sea_days(path: list[Any], cells: dict[Any, dict[str, Any]]) -> int:
    return sum(1 for p in path if (cells.get(tuple(p)) or {}).get("terrain") in WATER)


def roll_sea(rng: random.Random, days: int) -> dict[str, Any] | None:
    """The sea's trouble, one roll per day at sea: the first thing that happens, or None."""
    for d in range(1, max(0, days) + 1):
        r = rng.random()
        if r < BEAST_ODDS:
            return {"kind": "beast", "day": d, "foe": dict(rng.choice(SEA_BEASTS))}
        if r < BEAST_ODDS + STORM_ODDS:
            return {"kind": "storm", "day": d, "harm": rng.uniform(0.1, 0.3)}
        if r < BEAST_ODDS + STORM_ODDS + FLOTSAM_ODDS:
            return {"kind": "flotsam", "day": d, "gold": rng.randint(5, 40)}
    return None


def storm(sheets: list[dict[str, Any]], harm: float) -> list[str]:
    out = []
    for h in sheets:
        s = active(h)
        if s:
            lost = max(1, round(int(s["max_hull"]) * harm))
            s["hull"] = max(1, int(s["hull"]) - lost)
            out.append(f"{s['name']} ({s['hull']}/{s['max_hull']})")
    return out


def beast_specs(event: dict[str, Any], danger: int) -> list[dict[str, Any]]:
    foe = dict(event["foe"])
    foe["count"] = int(foe["count"]) + (1 if danger >= 4 else 0)
    foe["ranged"] = False
    foe["description"] = "Something from the deep, come up to the ships."
    return [foe]


def wage_lines(store: Any, sheet: dict[str, Any]) -> list[dict[str, Any]]:
    from app.worldgen.settings import addon_on

    need = crew_needed(sheet)
    if not need or addon_on(store, "manpower"):
        return []
    return [{"label": "Hired sailors", "amount": -need * SAILOR_WAGE}]


def order(sheet: dict[str, Any], kind: str, hex_: Any, day: int, name: str = "") -> dict[str, Any]:
    """A shipyard lays down a hull: gold (``BUILD_SHARE`` of the price) now, ready in days."""
    from app.play import building as bld

    t = TYPES[kind]
    gold = round(int(t["price"]) * BUILD_SHARE)
    wood = int(t["price"]) // 40
    metal = int(t["price"]) // 120
    if bld.held(sheet, "wood") < wood or bld.held(sheet, "metal") < metal:
        raise ShipError(f"A {t['label'].lower()} takes {wood} wood and {metal} metal")
    if int(sheet.get("gold", 0)) < gold:
        raise ShipError(f"Building a {t['label'].lower()} costs {gold} gold")
    sheet["gold"] = int(sheet["gold"]) - gold
    bld._use(sheet, "wood", wood)
    bld._use(sheet, "metal", metal)
    ship = make(kind, name, hex_, ready_day=day + BUILD_DAYS[kind])
    owned(sheet).append(ship)
    return ship


def view(sheet: dict[str, Any], day: int) -> list[dict[str, Any]]:
    return [
        {
            **s,
            **{k: TYPES[s["type"]][k] for k in ("label", "speed", "ocean", "crew", "hold", "guns")},
            "ready": not s.get("ready_day") or int(s["ready_day"]) <= day,
            "repair": (int(s["max_hull"]) - int(s["hull"])) * REPAIR_GOLD,
        }
        for s in owned(sheet)
    ]
