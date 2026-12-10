"""Supply and demand: what each town makes cheaply and pays well for.

Every town looks at the land around it (three hexes out): mines and crags make metal cheap,
forests wood and game, coasts and rivers fish, fields and marsh herbs. What the land makes
is cheap to buy there and sells for little; what it lacks costs more and sells for more. So
carrying hides from the forest to a harbour town pays. Festivals, plague, sieges and war
(app/play/world.py) still move every price on top. Code only, from the map.
"""

from __future__ import annotations

from typing import Any

from app.storage.world_store import WorldStore
from app.worldgen.hexmap import hex_distance

RADIUS = 3
GOODS = ("metals", "woods", "fish", "herbs", "beasts")
GOOD_NAMES = {"metals": "ore and metal", "woods": "timber", "fish": "fish", "herbs": "herbs", "beasts": "hides and game"}
# Which terrains make each good.
MAKES = {
    "metals": ("hills", "mountains", "badlands", "desert"),
    "woods": ("forest", "jungle", "swamp"),
    "fish": ("coast", "shallows", "river", "lake", "swamp"),
    "herbs": ("plains", "forest", "jungle", "swamp", "tundra"),
    "beasts": ("forest", "plains", "hills", "tundra", "jungle"),
}
CHEAPEST, DEAREST = 0.8, 1.25  # where it's made, and where it isn't at all
GEAR_GOOD = {"weapon": "metals", "armor": "metals", "shield": "woods"}


def factors(store: WorldStore, settlement: dict[str, Any] | None) -> dict[str, float]:
    """Each good's price factor in this town (1 = the usual)."""
    if not settlement or not settlement["data"].get("hex"):
        return {g: 1.0 for g in GOODS}
    key = f"market:{settlement['id']}"
    cached = store.get_world_meta(key)
    if cached:
        return cached
    c, r = settlement["data"]["hex"]
    cells = [(c + dc, r + dr) for dc in range(-RADIUS - 1, RADIUS + 2) for dr in range(-RADIUS, RADIUS + 1)]
    cells = [x for x in cells if hex_distance(x, (c, r)) <= RADIUS]
    terrains = [h["terrain"] for h in store.get_hexes(cells)]
    out = {}
    for good, makes in MAKES.items():
        share = sum(t in makes for t in terrains) / max(1, len(terrains))
        out[good] = round(DEAREST - (DEAREST - CHEAPEST) * min(1.0, share * 2), 2)
    store.set_world_meta(key, out)
    return out


def good_of(item: dict[str, Any]) -> str | None:
    mat = item.get("material") or {}
    if mat.get("kind") in GOODS:
        return mat["kind"]
    return GEAR_GOOD.get(item.get("kind"))


def factor(store: WorldStore, settlement: dict[str, Any] | None, item: dict[str, Any]) -> float:
    good = good_of(item)
    return factors(store, settlement).get(good, 1.0) if good else 1.0


def summary(store: WorldStore, settlement: dict[str, Any] | None) -> list[dict[str, Any]]:
    """For the shop: what's cheap here and what sells dear."""
    out = []
    for good, f in factors(store, settlement).items():
        if f <= 0.9:
            out.append({"good": good, "name": GOOD_NAMES[good], "factor": f, "note": "made here: cheap, sells low"})
        elif f >= 1.15:
            out.append({"good": good, "name": GOOD_NAMES[good], "factor": f, "note": "scarce here: dear, sells high"})
    return out


def coin(store: WorldStore) -> str:
    """The world's name for its money ("gold" unless the world named it)."""
    return store.get_world_meta("coin") or "gold"
