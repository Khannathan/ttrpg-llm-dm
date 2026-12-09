"""Flora and fauna: every region's own plants and animals.

The world model names 2-4 plants and 2-4 animals per region at world creation, each with a
tier (1 common to 6 legendary). They change only the plant and animal materials: gathering
herbs or hunting game in a region yields that region's plant or animal of the tier you work
(it still counts as that tier's herb or hide for every recipe), and a place without one of
that tier keeps the world's own material name. Hostile animals join the region's foes.
Hazardous plants can sting a careless gatherer (a lingering -1 to checks until a short
rest). Each gets a codex page.

World meta "nature": {region name (lower case): {"plants": [...], "animals": [...]}}.
"""

from __future__ import annotations

import zlib
from typing import Any

from app.storage.world_store import WorldStore

META = "nature"
HAZARD_ODDS = 0.15  # a failed gather among hazardous plants stings this often
MAX_FOES = 6  # region foes, hostile animals included


def settle(store: WorldStore, gen: dict[str, Any] | None, regions: list[dict[str, Any]]) -> dict[str, Any]:
    from app.worldgen.pipeline import NameMatcher

    names = [r["name"].strip().lower() for r in regions]
    match = NameMatcher({n: n for n in names})
    out: dict[str, Any] = {}
    unmatched = []
    for rn in (gen or {}).get("regions") or []:
        key = match.match(rn.get("region") or "")
        if key is None or key in out:
            unmatched.append(rn)
            continue
        out[key] = {"plants": rn.get("plants") or [], "animals": rn.get("animals") or []}
    for key, rn in zip([n for n in names if n not in out], unmatched):  # a misspelt name: keep the order
        out[key] = {"plants": rn.get("plants") or [], "animals": rn.get("animals") or []}
    store.set_world_meta(META, out)
    return out


def with_beasts(region: dict[str, Any], nature: dict[str, Any]) -> dict[str, Any]:
    """The region with its hostile animals among its foes."""
    mine = nature.get(region["name"].strip().lower()) or {}
    foes = list(region.get("foes") or [])
    have = {f["name"].strip().lower() for f in foes}
    for a in mine.get("animals") or []:
        if a.get("temperament") == "hostile" and a["name"].strip().lower() not in have and len(foes) < MAX_FOES:
            foes.append({"name": a["name"], "threat": a.get("threat") or "standard", "attack_name": a.get("attack_name") or "teeth and claws",
                         "ranged": False, "description": a.get("description", ""), "beast": True})  # fmt: skip
    return {**region, "foes": foes, "flora": [p["name"] for p in mine.get("plants") or []],
            "fauna": [a["name"] for a in mine.get("animals") or []]}  # fmt: skip


def region_at(store: WorldStore, hex_: Any) -> dict[str, Any] | None:
    if not hex_:
        return None
    cells = store.get_hexes([tuple(hex_)])
    rid = cells[0].get("region_id") if cells else None
    return store.get_entity(rid) if rid else None


def local(store: WorldStore, material: str, tier: int, hex_: Any) -> dict[str, Any] | None:
    """The region's own plant (herbs) or animal (beasts) of this tier (0-5), if it has one."""
    kind = {"herbs": "plants", "beasts": "animals"}.get(material)
    if not kind:
        return None
    region = region_at(store, hex_)
    if not region:
        return None
    mine = (store.get_world_meta(META) or {}).get(region["name"].strip().lower()) or {}
    options = [x for x in mine.get(kind) or [] if int(x.get("tier", 1)) - 1 == tier]
    if not options:
        return None
    return options[zlib.crc32(f"{region['name']}:{tier}".encode()) % len(options)]


def hazard(store: WorldStore, sheet: dict[str, Any], hex_: Any, tier: int, roll: float) -> str | None:
    """A failed gather among a hazardous plant: it stings (lingering -1 to checks)."""
    plant = local(store, "herbs", tier, hex_)
    if not plant or not plant.get("hazard") or roll >= HAZARD_ODDS:
        return None
    sheet.setdefault("lingering", {})[f"sting:{plant['name'].lower()}"] = {
        "name": f"Stung by {plant['name']}", "until": "short", "checks": -1,
        "text": f"{plant['name']} stung you: -1 to checks until a short rest.",
    }  # fmt: skip
    return plant["name"]


def codex(store: WorldStore) -> None:
    nature = store.get_world_meta(META) or {}
    regions = {r["name"].strip().lower(): r["name"] for r in store.list_entities("region")}
    for key, mine in nature.items():
        where = regions.get(key, key.title())
        for p in mine.get("plants") or []:
            warn = "\n\n**Careful:** it stings, poisons or bewilders careless hands." if p.get("hazard") else ""
            store.add_lore(p["name"], "flora", f"*A plant of {where}* (tier {p['tier']})\n\n{p['description']}{warn}", tags=[key])
        for a in mine.get("animals") or []:
            how = {"docile": "Docile.", "wary": "Wary; it flees hunters.", "hostile": "Hostile: it attacks travellers."}.get(a.get("temperament"), "")
            store.add_lore(a["name"], "fauna", f"*An animal of {where}* (tier {a['tier']})\n\n{a['description']}\n\n{how}", tags=[key])
