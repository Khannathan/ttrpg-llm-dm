"""Flora, fauna and foes: every continent's own, shared out over its regions.

The world model makes three pools for each continent (``scale.SCALE``: 100 plants, 100
animals and 100 foes on an epic one), a batch at a time, each batch aimed at the kinds of land
that have the fewest so far (``focus``). Each entry says which kinds of land it lives in;
the code then gives every region 8-10 of each, matched to its land and danger, so
neighbouring forests share some deer and differ in the rest, and makes sure every entry
lives somewhere (``assign``). Plants and animals have a tier (1 common to 6 legendary). They change only the plant and animal materials: gathering
herbs or hunting game in a region yields that region's plant or animal of the tier you work
(it still counts as that tier's herb or hide for every recipe), and a place without one of
that tier keeps the world's own material name. Hostile animals join the region's foes.
Hazardous plants can sting a careless gatherer (a lingering -1 to checks until a short
rest). Each gets a codex page.

World meta "nature": {region name (lower case): {"plants": [...], "animals": [...], "foes": [...]}}.
"""

from __future__ import annotations

import zlib
from typing import Any

from app.storage.world_store import WorldStore

META = "nature"
HAZARD_ODDS = 0.15  # a failed gather among hazardous plants stings this often
MAX_FOES = 16  # region foes, hostile animals included
THREAT_ORDER = {"minion": 0, "standard": 1, "elite": 2, "boss": 3}


def _val(v: Any) -> Any:
    return getattr(v, "value", v)


def _lands(item: dict[str, Any]) -> set[str]:
    return {str(_val(x)) for x in item.get("lands") or []}


def focus(regions: list[dict[str, Any]], made: list[dict[str, Any]], k: int = 3) -> tuple[list[str], list[int]]:
    """The kinds of land the next batch should be for: those with the fewest entries made
    per region of that land so far, and the dangers of those regions."""
    need: dict[str, int] = {}
    danger: dict[str, list[int]] = {}
    for r in regions:
        b = str(_val(r.get("biome")) or "plains")
        need[b] = need.get(b, 0) + 1
        danger.setdefault(b, []).append(int(r.get("danger_level", 2) or 2))
    have = {b: sum(1 for m in made if b in _lands(m)) for b in need}
    order = sorted(need, key=lambda b: (have[b] / need[b], -need[b], b))[:k]
    return order, sorted({d for b in order for d in danger[b]})


def _danger(r: dict[str, Any]) -> int:
    try:
        return max(1, min(5, int(r.get("danger_level", 2))))
    except (TypeError, ValueError):
        return 2


def assign(
    regions: list[dict[str, Any]], pools: dict[str, list[dict[str, Any]]], seed: int | str
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Each region's plants, animals and foes, drawn from the continent's pools: 8-10 of each
    (``scale.PER_REGION``), those of its own land first, plants and animals of tiers near its
    danger, foes of its danger. Every pool entry lives in at least one region."""
    import random

    from app.worldgen import scale

    rng = random.Random(f"{seed}:nature")
    out: dict[str, dict[str, list[dict[str, Any]]]] = {r["name"].strip().lower(): {"plants": [], "animals": [], "foes": []} for r in regions}

    def fit(item: dict[str, Any], r: dict[str, Any], kind: str) -> float:
        biome = str(_val(r.get("biome")) or "")
        d = _danger(r)
        s = 0.0 if biome in _lands(item) else 3.0
        if kind == "foes":
            s += abs(int(item.get("danger", 2) or 2) - d)
        else:
            s += abs(int(item.get("tier", 1) or 1) - (d + 0.5)) * 0.6
        return s + rng.random() * 0.8

    for kind in ("plants", "animals", "foes"):
        pool = [x for x in pools.get(kind) or [] if isinstance(x, dict) and x.get("name")]
        if not pool:
            continue
        lo, hi = scale.PER_REGION
        used: set[int] = set()
        for r in regions:
            want = min(len(pool), rng.randint(lo, hi))
            ranked = sorted(range(len(pool)), key=lambda i: fit(pool[i], r, kind))
            pick = ranked[:want]
            out[r["name"].strip().lower()][kind] = [pool[i] for i in pick]
            used.update(pick)
        for i in range(len(pool)):  # nothing in the pool goes unused
            if i in used:
                continue
            best = min(regions, key=lambda r: (fit(pool[i], r, kind) + len(out[r["name"].strip().lower()][kind]) * 0.3))
            out[best["name"].strip().lower()][kind].append(pool[i])
        if kind == "foes":
            for mine in out.values():
                mine["foes"].sort(key=lambda f: THREAT_ORDER.get(str(_val(f.get("threat"))), 1))
    return out


def settle_pools(
    store: WorldStore, regions: list[dict[str, Any]], pools: dict[str, list[dict[str, Any]]], seed: int | str, merge: bool = False
) -> dict[str, Any]:
    """Share the pools out over the regions and keep the result as world meta; ``merge``
    adds a new continent's regions to what the world already has."""
    shared = assign(regions, pools, seed)
    clean = {
        key: {kind: [{k: _val(v) for k, v in x.items()} for x in items] for kind, items in mine.items()}
        for key, mine in shared.items()
    }
    out = {**(store.get_world_meta(META) or {}), **clean} if merge else clean
    store.set_world_meta(META, out)
    return out


def with_beasts(region: dict[str, Any], nature: dict[str, Any]) -> dict[str, Any]:
    """The region with its foes from the continent's pool, and its hostile animals among
    them."""
    mine = nature.get(region["name"].strip().lower()) or {}
    foes = list(region.get("foes") or [])
    have = {f["name"].strip().lower() for f in foes}
    for f in mine.get("foes") or []:
        if f["name"].strip().lower() not in have and len(foes) < MAX_FOES:
            foes.append({k: f.get(k) for k in ("name", "threat", "attack_name", "ranged", "description")})
            have.add(f["name"].strip().lower())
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


def codex(store: WorldStore, keys: list[str] | None = None) -> None:
    """A codex page for every plant and animal, naming the regions it lives in (``keys``:
    only those regions' life, for a new continent)."""
    nature = store.get_world_meta(META) or {}
    regions = {r["name"].strip().lower(): r["name"] for r in store.list_entities("region")}
    pages: dict[tuple[str, str], tuple[dict[str, Any], list[str]]] = {}
    for key, mine in nature.items():
        if keys is not None and key not in keys:
            continue
        where = regions.get(key, key.title())
        for kind in ("plants", "animals"):
            for x in mine.get(kind) or []:
                page = pages.setdefault((kind, x["name"].strip().lower()), (x, []))
                page[1].append(where)
    for (kind, _), (x, where) in pages.items():
        places = ", ".join(where[:6]) + (f" and {len(where) - 6} more" if len(where) > 6 else "")
        if kind == "plants":
            warn = "\n\n**Careful:** it stings, poisons or bewilders careless hands." if x.get("hazard") else ""
            store.add_lore(x["name"], "flora", f"*A plant of {places}* (tier {x['tier']})\n\n{x['description']}{warn}", tags=list({w.lower() for w in where}))
        else:
            how = {"docile": "Docile.", "wary": "Wary; it flees hunters.", "hostile": "Hostile: it attacks travellers."}.get(x.get("temperament"), "")
            store.add_lore(x["name"], "fauna", f"*An animal of {places}* (tier {x['tier']})\n\n{x['description']}\n\n{how}", tags=list({w.lower() for w in where}))
