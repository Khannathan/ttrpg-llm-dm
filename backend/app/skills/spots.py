"""Where each skill can be trained: spots the code places on the map from the terrain.

Nothing is stored. A tile's spots follow from its terrain, its region's danger and the
world's seed, so every player sees the same veins and fishing spots, and old worlds have
them too. Each spot has a top tier: it yields that tier of material and any below it.
Richer spots lie in more dangerous regions.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.skills import catalog as cat
from app.worldgen.hexmap import neighbors

SPOT_ODDS = 0.55  # chance a matching tile has a spot for a gathering skill
WILD_COURSE_ODDS = 0.3  # chance a hill or mountain has an Agility course
SETTLEMENT_TIER = {"hamlet": 0, "village": 0, "town": 1, "city": 2, "capital": 3, "fortress": 2}


def _roll(seed: Any, hex_: tuple[int, int], key: str) -> int:
    digest = hashlib.sha256(f"{seed}:{hex_[0]},{hex_[1]}:{key}".encode()).hexdigest()
    return int(digest[:8], 16)


def _cell(store: Any, hex_: tuple[int, int]) -> dict[str, Any] | None:
    found = store.get_hexes([hex_])
    return found[0] if found else None


def _coastal(store: Any, hex_: tuple[int, int]) -> bool:
    size = store.get_world_meta("map_size") or {}
    near = neighbors(hex_[0], hex_[1], size.get("cols", 0), size.get("rows", 0))
    return any(c["terrain"] in ("shallows", "ocean") for c in store.get_hexes(near))


def spots_at(store: Any, hex_: list[int] | tuple[int, int] | None) -> list[dict[str, Any]]:
    """The skills that can be trained on this tile: {skill, tier (top), spot}."""
    if not hex_:
        return []
    h = (int(hex_[0]), int(hex_[1]))
    cell = _cell(store, h)
    if not cell or cell["terrain"] in ("ocean", "shallows"):
        return []
    seed = store.get_world_meta("seed") or 0
    region = store.get_entity(cell.get("region_id") or "") if cell.get("region_id") else None
    danger = int(((region or {}).get("data") or {}).get("danger_level", 2))
    town = None
    if cell.get("feature_id"):
        feature = store.get_entity(cell["feature_id"])
        if feature and feature.get("kind") == "settlement":
            town = feature
    terrains = {cell["terrain"]}
    if town:
        terrains.add("settlement")
    if _coastal(store, h):
        terrains.add("coast")
    out = []
    for s in cat.skills(store):
        where = set(s.get("terrains") or [])
        if s["group"] == "making" or not (where & terrains):
            continue
        roll = _roll(seed, h, s["id"])
        if s["id"] in ("agility", "thieving") and town:
            kind = (town.get("data") or {}).get("kind", "village")
            tier = SETTLEMENT_TIER.get(kind, 1) + roll % 2
        else:
            odds = WILD_COURSE_ODDS if s["id"] == "agility" else SPOT_ODDS
            if (roll % 1000) / 1000 >= odds:
                continue
            tier = danger - 2 + (roll // 1000) % 3
        out.append({"skill": s["id"], "tier": max(0, min(cat.TIERS - 1, tier)), "spot": s.get("spot", "spot")})
    return out
