"""Spreading a continent's towns, places and small sites over its regions. Code, except the
names.

Settlements and places of adventure are shared out region by region before the model writes
them (``spread``): safer regions get more towns, dangerous ones more ruins and lairs, every
region at least one of each when there are enough. Each batch then asks for a given number in
given regions, so no region is left empty and none gets the lot.

Small sites fill the land between them: farmsteads, camps, shrines, waystones, watchtowers
and the like, fitting each region's land. The code picks how many each region gets and of
what kind (``plan``); the model only names them and writes a line about each, in batches.
They are places on the map ("poi" entities marked ``site``) that the DM brings to life when
the party arrives.
"""

from __future__ import annotations

import random
from typing import Any

# What small sites each kind of land holds.
KINDS: dict[str, tuple[str, ...]] = {
    "plains": ("farmstead", "mill", "herders' steading", "waystone", "shrine", "crossroads inn", "standing stones"),
    "forest": ("woodcutters' camp", "hunting lodge", "hermitage", "shrine", "charcoal burners' camp", "druid circle"),
    "hills": ("watchtower", "mine", "shepherds' hut", "cairn", "quarry", "shrine"),
    "mountains": ("mine", "watchtower", "pass fort", "hermitage", "cairn"),
    "desert": ("oasis", "caravan stop", "well", "nomad camp", "shrine"),
    "swamp": ("stilt hut", "peat cutters' camp", "witch's hut", "shrine", "ferry"),
    "tundra": ("trappers' lodge", "cairn", "hot spring", "reindeer camp", "watchtower"),
    "jungle": ("tree village", "hunters' camp", "shrine", "overgrown idol", "river landing"),
    "coast": ("fishing hamlet", "lighthouse", "salt pans", "smugglers' cove", "shrine"),
    "badlands": ("prospectors' camp", "bandit camp", "dry well", "watchtower", "cairn"),
}
DEFAULT_KINDS = ("waystone", "shrine", "camp", "watchtower")


def spread(total: int, weights: list[float]) -> list[int]:
    """``total`` shared out by weight (largest remainder), at least one each while there are
    enough to go round."""
    n = len(weights)
    if not n or total <= 0:
        return [0] * n
    base = [1] * n if total >= n else [0] * n
    left = total - sum(base)
    w = [max(0.01, float(x)) for x in weights]
    shares = [left * x / sum(w) for x in w]
    out = [b + int(s) for b, s in zip(base, shares)]
    rest = total - sum(out)
    for i in sorted(range(n), key=lambda i: -(shares[i] - int(shares[i])))[:rest]:
        out[i] += 1
    return out


def _danger(r: dict[str, Any]) -> int:
    try:
        return max(1, min(5, int(r.get("danger_level", 2))))
    except (TypeError, ValueError):
        return 2


def town_slots(regions: list[dict[str, Any]], total: int) -> list[str]:
    """The region of each settlement to make, in order: safer regions get more."""
    counts = spread(total, [6 - _danger(r) for r in regions])
    return [r["name"] for r, c in zip(regions, counts) for _ in range(c)]


def place_slots(regions: list[dict[str, Any]], total: int) -> list[str]:
    """The region of each place of adventure to make, in order: dangerous regions get more."""
    counts = spread(total, [1 + _danger(r) for r in regions])
    return [r["name"] for r, c in zip(regions, counts) for _ in range(c)]


def where_task(slots: list[str], rulers: dict[str, str | None] | None = None) -> str:
    """'Make them in these regions: 2 in A (held by F), 1 in B (wild land).'"""
    counts: dict[str, int] = {}
    for s in slots:
        counts[s] = counts.get(s, 0) + 1
    parts = []
    for name, c in counts.items():
        held = ""
        if rulers is not None:
            held = f", held by {rulers[name]}" if rulers.get(name) else ", wild land: ruling_faction empty"
        parts.append(f"- {c} in {name}{held}")
    return "\nPut them in these regions (use the region names exactly):\n" + "\n".join(parts)


def plan(regions: list[dict[str, Any]], total: int, seed: int | str) -> list[dict[str, Any]]:
    """The small sites to make: region, land and kind of each, in order."""
    rng = random.Random(f"{seed}:sites")
    counts = spread(total, [1.0 for _ in regions])
    out = []
    for r, c in zip(regions, counts):
        biome = str(getattr(r.get("biome"), "value", r.get("biome")) or "plains")
        kinds = list(KINDS.get(biome, DEFAULT_KINDS))
        rng.shuffle(kinds)
        for i in range(c):
            out.append({"region": r["name"], "biome": biome, "kind": kinds[i % len(kinds)], "danger": _danger(r)})
    return out


def names_task(chunk: list[dict[str, Any]]) -> str:
    lines = "\n".join(f"{i + 1}. a {s['kind']} in {s['region']} ({s['biome']})" for i, s in enumerate(chunk))
    return (
        "These small places dot the land between the towns and the ruins: where common folk work, rest, pray "
        "or keep watch. Give each a short name and one sentence on what a traveller finds there (who lives or "
        "works there, something odd or worth a look). Keep the order.\n" + lines
    )


def entities(plan_: list[dict[str, Any]], names: list[dict[str, Any]], taken: list[str] = ()) -> list[dict[str, Any]]:
    """The sites as places on the map ("poi" data marked ``site``), named by the model or,
    where it skipped one or repeated a name the world has, by their kind and region."""
    from app.worldgen.batches import Names, norm

    used = Names(exact=taken)
    exact = {norm(t) for t in taken}
    out = []
    for i, s in enumerate(plan_):
        n = names[i] if i < len(names) and isinstance(names[i], dict) else {}
        name = " ".join(str(n.get("name") or "").split())
        if not name or used.clash(name):
            plain = f"The {s['kind'].title()} of {s['region']}"
            name, k = plain, 2
            while norm(name) in exact:
                name, k = f"{plain} {k}", k + 1
        used.add(name)
        exact.add(norm(name))
        out.append({
            "name": name, "kind": s["kind"], "region": s["region"], "site": True,
            "description": " ".join(str(n.get("description") or "").split()) or f"A {s['kind']} in {s['region']}.",
            "danger_level": max(1, s["danger"] - 1), "rumor": "",
        })  # fmt: skip
    return out
