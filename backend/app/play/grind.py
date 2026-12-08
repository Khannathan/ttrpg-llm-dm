"""Grind spots: places in every region where the same kind of foe keeps coming back, so a
party can chain card fights for XP and loot without the DM.

Like skill spots, where they are follows from the map and the world's seed: nothing about a
spot is stored except its name and description, which the AI writes once at world creation
(worlds made before that get names from the code). Each region has 2 to 4, more in more
dangerous lands. Region danger 1-5 sets the level band (1-10 ... 41-50) and the spots of a
region spread across it, so its hardest spot is the top of the band.

A spot fights at its own level, whatever the heroes' level, and shows the card power it
expects (``recommended``) and the power an offline party needs (1.5 times that). Every
fifth fight in a row is the spot's boss; beating it charges the spot's well, which gives
the party a short rest without using one of the day's two.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.play.cards import decks as cdecks
from app.rules import levels as lv
from app.worldgen.hexmap import neighbors

# A hero at the start of each rank (levels 1, 6, 11 ... 46) with the starting kit (common
# gear): the median card power of the five roles (a mean let the spell-heavy roles pull it
# up), and their average HP in a card fight. Measured with tests/balance.py
# (tests/test_grind.py checks the tables still match).
REF_CP = (99, 114, 129, 147, 164, 186, 203, 218, 262, 268)
REF_HP = (40, 68, 96, 124, 152, 180, 208, 264, 296, 328)
OFFLINE_FACTOR = 1.5  # an offline party needs this much more card power
BOSS_EVERY = 5  # every fifth fight in a row is the boss, and charges the well
UNIQUE_CHANCE = 0.001  # a unique item, per fight, in a region's hardest spot
NO_SPOT = ("ocean", "shallows")


def _by_rank(table: tuple[int, ...], level: int) -> float:
    """The table at this level, straight-line between the rank starts."""
    level = max(1, min(lv.MAX_LEVEL, int(level)))
    r = lv.rank(level)
    lo = table[min(r, len(table)) - 1]
    hi = table[min(r + 1, len(table)) - 1]
    if hi == lo:
        return float(lo)
    return lo + (hi - lo) * (level - lv.first_level(r)) / 5


def recommended_cp(level: int) -> int:
    return round(_by_rank(REF_CP, level))


def offline_cp(level: int) -> int:
    return round(recommended_cp(level) * OFFLINE_FACTOR)


def reference_hp(level: int) -> float:
    """A typical hero's HP in a card fight at this level: the spot's foes hit as hard as
    they would against them, however strong the heroes who came are."""
    return _by_rank(REF_HP, level)


def band(danger: int) -> tuple[int, int]:
    d = max(1, min(5, int(danger)))
    return 10 * (d - 1) + 1, 10 * d


def _roll(seed: Any, key: str) -> int:
    return int(hashlib.sha256(f"{seed}:grind:{key}".encode()).hexdigest()[:8], 16)


def _count(danger: int) -> int:
    return min(4, 2 + int(danger) // 2)  # danger 1: 2, 2-3: 3, 4-5: 4


TERRAIN_WORDS = {
    "forest": ("Thicket", "Deepwood", "Briars"),
    "jungle": ("Tangle", "Green Maw", "Vine Hollow"),
    "hills": ("Barrow", "Tor", "Cairns"),
    "mountains": ("Crag", "Scree", "High Pass"),
    "desert": ("Dunes", "Bone Flats", "Dry Wells"),
    "swamp": ("Mire", "Sump", "Reedbeds"),
    "tundra": ("Drifts", "Frost Field", "White Waste"),
    "plains": ("Fields", "Old Track", "Long Grass"),
    "badlands": ("Gulch", "Broken Mesa", "Red Cut"),
}


def _code_name(spot: dict[str, Any]) -> str:
    """A name for a spot the model didn't name (worlds made before grind spots)."""
    words = TERRAIN_WORDS.get(spot["terrain"], ("Hollow", "Clearing", "Ruins"))
    word = words[_roll(spot["region_id"], spot["id"]) % len(words)]
    lead = spot["foes"][0]["name"] if spot["foes"] else "Beast"
    return f"{lead} {word}"


def _foe_list(region: dict[str, Any]) -> list[dict[str, Any]]:
    return [f for f in ((region.get("data") or {}).get("foes") or []) if f.get("name")]


def _themed(foes: list[dict[str, Any]], roll: int, top: bool) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """The spot's pack (a lead foe and maybe a follower) and its boss."""
    if not foes:
        return [], None
    order = ("minion", "standard", "elite", "boss")
    plain = [f for f in foes if f.get("threat") in ("minion", "standard", None)] or foes
    lead = plain[roll % len(plain)]
    pack = [{**_spec(lead), "threat": "standard" if lead.get("threat") != "minion" else "minion"}]
    rest = [f for f in plain if f is not lead]
    if rest:
        pack.append({**_spec(rest[(roll // 7) % len(rest)]), "threat": "minion"})
    big = sorted(foes, key=lambda f: order.index(f["threat"]) if f.get("threat") in order else 1)
    boss = big[-1] if top or len(big) == 1 else big[-1 - (roll // 13) % min(2, len(big))]
    return pack, {**_spec(boss), "threat": "boss"}


def _spec(foe: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": foe["name"],
        "threat": foe.get("threat") or "standard",
        "description": foe.get("description", ""),
        "attack_name": foe.get("attack_name", ""),
        "ranged": bool(foe.get("ranged")),
    }


def compute(store: Any) -> list[dict[str, Any]]:
    """Every grind spot in the world, in region order. Names come from world meta."""
    seed = store.get_world_meta("seed") or 0
    cells = store.all_hexes()
    if not cells:
        return []
    size = store.get_world_meta("map_size") or {}
    cols = size.get("cols") or (max(c["col"] for c in cells) + 1)
    rows = size.get("rows") or (max(c["row"] for c in cells) + 1)
    by_region: dict[str, list[dict[str, Any]]] = {}
    for c in cells:
        if c.get("region_id") and c["terrain"] not in NO_SPOT and not c.get("feature_id"):
            by_region.setdefault(c["region_id"], []).append(c)
    names = store.get_world_meta("grind_spots") or {}
    out: list[dict[str, Any]] = []
    for region in store.list_entities("region"):
        free = by_region.get(region["id"]) or []
        if not free:
            continue
        danger = int((region.get("data") or {}).get("danger_level", 2))
        n = _count(danger)
        free.sort(key=lambda c: _roll(seed, f"{region['id']}:{c['col']},{c['row']}"))
        picked: list[dict[str, Any]] = []
        for c in free:  # spread out: no two spots side by side
            near = set(neighbors(c["col"], c["row"], cols, rows))
            if any((p["col"], p["row"]) in near for p in picked):
                continue
            picked.append(c)
            if len(picked) == n:
                break
        lo, hi = band(danger)
        foes = _foe_list(region)
        for i, c in enumerate(picked):
            level = lo if len(picked) == 1 else lo + round(i * (hi - lo) / (len(picked) - 1))
            top = i == len(picked) - 1
            roll = _roll(seed, f"{region['id']}:{i}:foes")
            pack, boss = _themed(foes, roll, top)
            spot = {
                "id": f"grind:{region['id']}:{i}",
                "hex": [c["col"], c["row"]],
                "region_id": region["id"],
                "region": region["name"],
                "terrain": c["terrain"],
                "danger": danger,
                "level": level,
                "recommended": recommended_cp(level),
                "offline": offline_cp(level),
                "foes": pack,
                "boss": boss,
                "hardest": top,
            }
            named = names.get(spot["id"]) or {}
            spot["name"] = named.get("name") or _code_name(spot)
            spot["description"] = named.get("description") or (
                f"{pack[0]['name']}s gather here again and again." if pack else "Something always lurks here."
            )
            out.append(spot)
    return out


def spot_at(store: Any, hex_: list[int] | tuple[int, int] | None) -> dict[str, Any] | None:
    if not hex_:
        return None
    h = [int(hex_[0]), int(hex_[1])]
    return next((s for s in compute(store) if s["hex"] == h), None)


def get(store: Any, spot_id: str) -> dict[str, Any] | None:
    return next((s for s in compute(store) if s["id"] == spot_id), None)


def fight_specs(spot: dict[str, Any], fight_no: int, rng: Any) -> list[dict[str, Any]]:
    """Who comes at the party in this spot's fight number ``fight_no`` (1-based, in a row)."""
    if fight_no % BOSS_EVERY == 0 and spot.get("boss"):
        return [{**spot["boss"], "count": 1}]
    out = []
    for n, f in enumerate(spot["foes"]):
        if n == 0:
            count = 3 + rng.randint(0, 1) if f["threat"] == "minion" else 2 + rng.randint(0, 1)
        else:
            count = 1 + rng.randint(0, 1)
        out.append({**f, "count": count})
    return out


def party_cp(sheets: list[dict[str, Any]]) -> int | None:
    """The party's average card power (what a spot compares against)."""
    powers = [p for p in (cdecks.power_of(s) for s in sheets) if p is not None]
    return round(sum(powers) / len(powers)) if powers else None


def visible(store: Any, revealed: list[list[int]] | None) -> list[dict[str, Any]]:
    """Spots on tiles the party has seen (for the map)."""
    seen = {tuple(h) for h in revealed or []}
    return [s for s in compute(store) if tuple(s["hex"]) in seen]
