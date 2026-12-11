"""The world census: what each continent holds, against what its size calls for.

The targets come from app/worldgen/scale.py. The census counts each kind of thing per
continent and per region, and lists the shortfalls in plain words, so the player (at a
review stop, or on the world page) can see at a glance that every region has its towns,
places, plants, animals and foes. Code only; nothing is stored.
"""

from __future__ import annotations

from typing import Any

from app.storage.world_store import WorldStore
from app.worldgen import scale
from app.worldgen.batches import norm

ROWS = (
    ("regions", "Regions"),
    ("races", "Peoples"),
    ("factions", "Factions"),
    ("settlements", "Settlements"),
    ("points", "Ruins, dungeons and places"),
    ("plants", "Plants"),
    ("animals", "Animals"),
    ("foes", "Foes"),
)
# A region is called thin when it has fewer than this of a kind.
THIN = {"settlements": 1, "plants": 2, "animals": 2, "foes": 2}


def _targets(settings: dict[str, Any]) -> dict[str, int]:
    return scale.counts(settings.get("world_size", "medium"), settings.get("race_count"), settings.get("faction_count"))


def tally(
    targets: dict[str, int],
    regions: list[dict[str, Any]],
    things: dict[str, list[str]],
    nature: dict[str, dict[str, list[str]]],
    rulers: dict[str, str | None] | None = None,
    races: int | None = None,
) -> dict[str, Any]:
    """One continent's census. ``regions`` are {name, foes: [names]}; ``things`` maps
    settlements/points/factions to the region name of each (factions: their home);
    ``nature`` maps a region name to its {plants, animals} names."""
    by_region: dict[str, dict[str, Any]] = {}
    for r in regions:
        key = norm(r["name"])
        mine = nature.get(key) or nature.get(r["name"].strip().lower()) or {}
        by_region[key] = {
            "name": r["name"],
            "settlements": 0,
            "points": 0,
            "plants": len(mine.get("plants") or []),
            "animals": len(mine.get("animals") or []),
            "foes": len(r.get("foes") or []),
            "ruler": (rulers or {}).get(r["name"]),
        }
    for kind in ("settlements", "points"):
        for where in things.get(kind, []):
            row = by_region.get(norm(where))
            if row is not None:
                row[kind] += 1
    pools = {
        "plants": {norm(p) for m in nature.values() for p in m.get("plants") or []},
        "animals": {norm(a) for m in nature.values() for a in m.get("animals") or []},
        "foes": {norm(f) for r in regions for f in r.get("foes") or []},
    }
    have = {
        "regions": len(regions),
        "races": races if races is not None else 0,
        "factions": len(things.get("factions", [])),
        "settlements": len(things.get("settlements", [])),
        "points": len(things.get("points", [])),
        **{k: len(v) for k, v in pools.items()},
    }
    rows = [
        {"kind": k, "label": label, "have": have[k], "want": targets.get(k, 0)}
        for k, label in ROWS
        if not (k == "races" and races is None)
    ]
    short = [f"{r['label']}: {r['have']} of {r['want']}" for r in rows if r["have"] < r["want"]]
    for row in by_region.values():
        thin = [k for k, least in THIN.items() if row[k] < least]
        if thin:
            short.append(f"{row['name']} has too few {', '.join(thin)}")
    return {"rows": rows, "regions": list(by_region.values()), "short": short}


def from_drafts(store: WorldStore) -> dict[str, Any]:
    """The census of the starting continent from world creation's drafts (at a review)."""
    settings = store.get_meta("settings") or {}
    regions = (store.get_meta("gen:regions") or {}).get("regions") or []
    from app.worldgen import nature as nat

    life = store.get_world_meta(nat.META) or {}  # the pools as shared out, once the nature step ran
    nature = {norm(k): {"plants": [p.get("name", "") for p in v.get("plants") or []],
                        "animals": [a.get("name", "") for a in v.get("animals") or []]}
              for k, v in life.items()}  # fmt: skip
    things = {
        "settlements": [t.get("region", "") for t in (store.get_meta("gen:settlements") or {}).get("settlements") or []],
        "points": [p.get("region", "") for p in (store.get_meta("gen:points") or {}).get("points") or []],
        "factions": [f.get("home_region", "") for f in (store.get_meta("gen:factions") or {}).get("factions") or []],
    }
    races = (store.get_meta("gen:races") or {}).get("races")
    regs = [{"name": r.get("name", ""), "foes": [f.get("name", "") for f in (life.get(r.get("name", "").strip().lower()) or {}).get("foes") or []]}
            for r in regions]  # fmt: skip
    from app.play import tiers

    return {"continents": [{"index": 0, "name": (store.get_meta("gen:overview") or {}).get("name", ""),
                            "levels": list(tiers.continent_range(store, 0)), "endgame": False,
                            **tally(_targets(settings), regs, things, nature, races=len(races) if races is not None else None)}]}  # fmt: skip


def world(store: WorldStore) -> dict[str, Any]:
    """The census of every continent of a finished world."""
    settings = store.get_meta("settings") or {}
    targets = _targets(settings)
    from app.play import lands
    from app.worldgen import nature as nat

    life = store.get_world_meta(nat.META) or {}
    rulers = {}
    try:
        ruling = lands.controllers(store)
    except Exception:  # a world without its living-world state yet
        ruling = {}
    regions = store.list_entities("region")
    names = {r["id"]: r["name"] for r in regions}
    factions = {f["id"]: f["name"] for f in store.list_entities("faction")}
    for rid, fid in ruling.items():
        if rid in names:
            rulers[names[rid]] = factions.get(fid or "")
    conts: dict[int, dict[str, Any]] = {}
    plan = {c["index"]: c.get("name", "") for c in store.get_world_meta("continents") or []}
    ov = store.get_meta("overview") or {}

    def cont(e: dict[str, Any]) -> int:
        return int((e.get("data") or {}).get("continent", 0) or 0)

    for r in regions:
        c = conts.setdefault(cont(r), {"regions": [], "things": {"settlements": [], "points": [], "factions": []}, "nature": {}})
        c["regions"].append({"name": r["name"], "foes": [f.get("name", "") for f in r["data"].get("foes") or [] if not f.get("beast")]})
        mine = life.get(r["name"].strip().lower()) or {}
        c["nature"][norm(r["name"])] = {"plants": [p.get("name", "") for p in mine.get("plants") or []],
                                        "animals": [a.get("name", "") for a in mine.get("animals") or []]}  # fmt: skip
    for kind, key, field in (("settlement", "settlements", "region_id"), ("poi", "points", "region_id"), ("faction", "factions", "home_region_id")):
        for e in store.list_entities(kind):
            if e["data"].get("site"):
                continue  # small sites are counted apart from the ruins and dungeons
            c = conts.get(cont(e))
            if c is not None:
                c["things"][key].append(names.get(e["data"].get(field) or "", ""))
    from app.play import tiers
    from app.worldgen import continents as ct

    races: dict[int, int] = {}
    for r in store.list_entities("race"):
        races[cont(r)] = races.get(cont(r), 0) + 1
    out = []
    for k in sorted(conts):
        c = conts[k]
        name = plan.get(k) or (ov.get("name", "") if k == 0 else f"Continent {k + 1}")
        want = targets if k == 0 else {**targets, "races": ct.natives(store, k)["peoples"]}  # its own peoples
        lo, hi = tiers.continent_range(store, k)
        out.append({"index": k, "name": name, "levels": [lo, hi], "endgame": tiers.is_endgame(store, k),
                    **tally(want, c["regions"], c["things"], c["nature"], rulers, races=races.get(k, 0))})  # fmt: skip
    return {"continents": out}
