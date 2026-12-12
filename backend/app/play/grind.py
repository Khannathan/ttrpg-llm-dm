"""Grind spots: places in every region where the same kind of foe keeps coming back, so a
party can chain card fights for XP and loot without the DM.

Like skill spots, where they are follows from the map and the world's seed: nothing about a
spot is stored except its name and description, which the AI writes once at world creation
(worlds made before that get names from the code). Region danger 1-5 sets the region's
levels, its share of its continent's levels (app/play/tiers.py: 1-20 ... 81-100 with one continent), and the region has 3 to 6 spots, more in more dangerous lands.
Each spot covers a band of 5 to 7 levels; the bands spread over the region's levels and
overlap, so there is always a next spot a little harder than the last.

Each fight rolls its level inside the spot's band, whatever the heroes' level, and the spot
shows the card power it expects at the top of its band (``recommended``) and the power an
offline party needs (1.5 times that). Every fifth fight in a row is the spot's boss;
beating it charges the spot's well, which gives the party a short rest without using one
of the day's two. ``drops`` lays out what each foe drops and what an hour there is worth.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.play.cards import decks as cdecks
from app.rules import levels as lv
from app.worldgen.hexmap import ANY_WATER, neighbors

# A hero at the start of each rank (levels 1, 6, 11 ... 46) with the starting kit (common
# gear): the median card power of the five roles (a mean let the spell-heavy roles pull it
# up), and their average HP in a card fight. Measured with tests/balance.py
# (tests/test_grind.py checks the tables still match).
REF_CP = (102, 118, 131, 156, 171, 189, 210, 232, 277, 296, 325, 352, 372, 406, 426, 458, 478, 501, 527, 639)  # 11-20: mastery; 20: capstone
REF_HP = (40, 68, 96, 124, 152, 180, 208, 264, 296, 328, 360, 392, 424, 456, 488, 520, 552, 584, 616, 648)
LEVELS_PER_DANGER = 20
BAND_WIDTH = (5, 7)
FIGHTS_PER_HOUR = 60  # active play, about a minute a fight
OFFLINE_FACTOR = 1.5  # an offline party needs this much more card power
BOSS_EVERY = 5  # every fifth fight in a row is the boss, and charges the well
UNIQUE_CHANCE = 0.001  # a unique item, per fight, in a region's hardest spot
NO_SPOT = ANY_WATER


def _by_rank(table: tuple[int, ...], level: int) -> float:
    """The table at this level, straight-line between the rank starts."""
    level = max(1, min(lv.POWER_MAX, int(level)))
    r = lv.rank(level)
    if r >= len(table):  # the last rank and past it (Endgame levels): carry on at the same pace
        return table[-1] + (table[-1] - table[-2]) * (lv.span(level) - len(table))
    lo, hi = table[r - 1], table[r]
    return lo + (hi - lo) * (level - lv.first_level(r)) / 5


def recommended_cp(level: int) -> int:
    return round(_by_rank(REF_CP, level))


def offline_cp(level: int) -> int:
    return round(recommended_cp(level) * OFFLINE_FACTOR)


def reference_hp(level: int) -> float:
    """A typical hero's HP in a card fight at this level: the spot's foes hit as hard as
    they would against them, however strong the heroes who came are."""
    return _by_rank(REF_HP, level)


def region_band(store: Any, region: dict[str, Any]) -> tuple[int, int]:
    """A region's levels: its danger's share of its continent's levels (app/play/tiers.py)."""
    from app.play import tiers

    return tiers.band(store, region)


def band(danger: int) -> tuple[int, int]:
    """Levels by danger over the whole 1-100: 1-20 ... 81-100 (one continent)."""
    d = max(1, min(5, int(danger)))
    return LEVELS_PER_DANGER * (d - 1) + 1, LEVELS_PER_DANGER * d


def spot_bands(lo: int, hi: int, n: int, widths: list[int]) -> list[tuple[int, int]]:
    """``n`` overlapping bands of the given widths spread from ``lo`` to ``hi``."""
    out = []
    for i, w in enumerate(widths[:n]):
        w = max(1, min(w, hi - lo + 1))  # a narrow region (many continents) has narrower spots
        top = hi - w + 1
        start = lo if n == 1 else lo + round(i * (top - lo) / (n - 1))
        out.append((start, start + w - 1))
    return out


def fight_level(spot: dict[str, Any], rng: Any) -> int:
    """One fight's level, somewhere in the spot's band."""
    a, b = spot.get("band") or (spot["level"], spot["level"])
    return rng.randint(int(a), int(b))


def _roll(seed: Any, key: str) -> int:
    return int(hashlib.sha256(f"{seed}:grind:{key}".encode()).hexdigest()[:8], 16)


def _count(danger: int) -> int:
    return 3 + (max(1, int(danger)) - 1) * 3 // 4  # danger 1-2: 3, 3: 4, 4: 5, 5: 6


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
        lo, hi = region_band(store, region)
        foes = _foe_list(region)
        widths = [BAND_WIDTH[0] + _roll(seed, f"{region['id']}:{i}:width") % (BAND_WIDTH[1] - BAND_WIDTH[0] + 1) for i in range(len(picked))]
        bands = spot_bands(lo, hi, len(picked), widths)
        for i, c in enumerate(picked):
            b_lo, b_hi = bands[i]
            level = round((b_lo + b_hi) / 2)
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
                "band": [b_lo, b_hi],
                "recommended": recommended_cp(b_hi),
                "offline": offline_cp(b_hi),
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


# ---- what a spot is worth --------------------------------------------------------------


def _rarity_odds(threat: str) -> dict[str, float]:
    """Exact odds of each rarity for one drop from a foe of this threat (best of its rolls)."""
    from app.play import loot as loot_
    from app.rules import rulebook as rb

    names = [r for r, _ in loot_.RARITY_ODDS]
    weights = [rb.num(f"loot.{r}") for r in names]
    total = sum(weights)
    cdf, acc = [], 0.0
    for w in weights:
        acc += w / total
        cdf.append(acc)
    rolls = loot_.ROLLS.get(threat, 1)
    out, prev = {}, 0.0
    for i, r in enumerate(names):
        at_most = min(1.0, cdf[i]) ** rolls
        out[r] = at_most - prev
        prev = at_most
    if threat == "boss":  # never plain gear
        out["uncommon"] += out.pop("common")
        out["common"] = 0.0
    return out


def _avg_roll(expr: str) -> float:
    """The average of a dice expression like '4d6+10'."""
    import re

    total = 0.0
    for sign, n, d, k in re.findall(r"([+-]?)(?:(\d*)d(\d+)|(\d+))", expr.replace(" ", "")):
        v = int(n or 1) * (int(d) + 1) / 2 if d else int(k)
        total += -v if sign == "-" else v
    return total


def drops(spot: dict[str, Any]) -> dict[str, Any]:
    """Each foe of the spot with its exact drop chances, and what an hour of active
    grinding there is worth on average (one hero, ``FIGHTS_PER_HOUR`` fights)."""
    from app.play import loot as loot_
    from app.play import relics as rel
    from app.play import session as ses
    from app.play.cards import foes as foe_
    from app.rules import rulebook as rb

    level = int(spot["level"])
    rows = []
    foes = list(spot.get("foes") or [])
    for n, f in enumerate(foes):
        avg = (3.5 if f["threat"] == "minion" else 2.5) if n == 0 else 1.5
        rows.append({"foe": f, "per_fight": avg * (BOSS_EVERY - 1) / BOSS_EVERY if spot.get("boss") else avg})
    if spot.get("boss"):
        rows.append({"foe": spot["boss"], "per_fight": 1 / BOSS_EVERY})
    table = []
    hour = {"gold": 0.0, "xp": 0.0, "items": 0.0, "scrolls": 0.0}
    for row in rows:
        f, per = row["foe"], row["per_fight"]
        threat = f.get("threat") or "standard"
        chance = loot_.DROP_CHANCE.get(threat, 0.1)
        odds = _rarity_odds(threat)
        gold = _avg_roll(ses.LOOT_GOLD.get(threat, "1d6")) * rb.num("economy.gold")
        xp = foe_.scaled(threat, level, 1.0, "normal")["xp"]
        table.append({
            "name": f["name"],
            "threat": threat,
            "drop": round(100 * chance, 2),
            "scroll": round(100 * chance * loot_.SCROLL_SHARE, 2),
            "rarity": {r: round(100 * chance * p, 3) for r, p in odds.items() if p > 0},
            "pouch": round(100 * loot_.POUCH_CHANCE.get(threat, 0.0), 2),
            "gold": round(gold, 1),
            "xp": xp,
        })
        k = per * FIGHTS_PER_HOUR
        hour["gold"] += gold * k
        hour["xp"] += xp * k
        hour["items"] += chance * k * (1 - loot_.SCROLL_SHARE)
        hour["scrolls"] += chance * k * loot_.SCROLL_SHARE
    out: dict[str, Any] = {
        "foes": table,
        "per_hour": {k: round(v, 1) for k, v in hour.items()},
        "fights_per_hour": FIGHTS_PER_HOUR,
    }
    if spot.get("hardest"):
        out["unique"] = round(100 * UNIQUE_CHANCE, 3)
    kind = rel.shard_kind(spot)
    if kind:
        out["shards"] = {"kind": kind, "chance": round(100 * rel.SHARD_CHANCE, 3), "per_hour": round(rel.SHARD_CHANCE * FIGHTS_PER_HOUR, 2)}
    return out
