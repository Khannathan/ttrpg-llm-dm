"""Faction lands: every region has a ruler.

A region belongs to the faction holding most of its standing towns (bigger towns count
more); a region with no held town belongs to the faction that claimed it when the world
began (app/worldgen/territory.py), or else the one whose home it is, if any. So
control shifts by itself as the living world's wars capture towns (app/play/world.py),
and later as the player's armies take them. Code only.

The ruler sets the terms of its land:
- **tax** on everything bought in its towns, by what kind of power it is;
- **patrols**: lawful rulers keep the roads safer (-1 danger), chaotic ones let them go
  wild (+1), on top of bandits and war;
- **welcome**: how the ruler sees the player (its standing tier), shown on the map.
"""

from __future__ import annotations

from typing import Any

from app.play import reputation as rep_
from app.storage.world_store import WorldStore

TOWN_WEIGHT = {"capital": 4, "city": 3, "town": 2, "village": 1, "outpost": 1, "port": 2}
TAX = {"kingdom": 0.10, "military": 0.15, "company": 0.05, "guild": 0.05, "religious_order": 0.08,
       "cult": 0.12, "tribe": 0.0, "secret_society": 0.06, "other": 0.07}  # fmt: skip
PALETTE = ["#b5523b", "#3b6db5", "#5c9a3d", "#a63fa8", "#c9902c", "#2f9a95", "#8a5a2b", "#6f6f9f", "#b53b73", "#4f7a2f",
           "#9a3d3d", "#3d5f9a", "#d4793a", "#5a8fd6", "#8bb33f", "#7d4fc4", "#d1b23a", "#3fb3a8", "#a8743f", "#c45a8f",
           "#6b8f3d", "#4a4fa8", "#c43f3f", "#3f8f6b"]  # fmt: skip


def controllers(store: WorldStore) -> dict[str, str | None]:
    """Each region's ruling faction id (or None)."""
    from app.play import world as wld

    w = wld.state(store)
    weights: dict[str, dict[str, int]] = {}
    for t in store.list_entities("settlement"):
        rid = t["data"].get("region_id")
        tw = w["towns"].get(t["id"]) or {}
        ruler = tw.get("controller") or t["data"].get("ruling_faction_id")
        if not rid or not ruler or tw.get("status", t["data"].get("status")) == "ruined":
            continue
        weights.setdefault(rid, {})
        weights[rid][ruler] = weights[rid].get(ruler, 0) + TOWN_WEIGHT.get(t["data"].get("kind", "village"), 1)
    factions = store.list_entities("faction")
    alive = {f["id"] for f in factions}
    homes = {f["data"].get("home_region_id"): f["id"] for f in factions if f["data"].get("home_region_id")}
    out: dict[str, str | None] = {}
    for r in store.list_entities("region"):
        held = weights.get(r["id"])
        claimed = r["data"].get("claimed_by")
        if held:
            out[r["id"]] = sorted(held.items(), key=lambda kv: (-kv[1], kv[0] != claimed, kv[0] != homes.get(r["id"]), kv[0]))[0][0]
        else:  # no towns: whoever claimed it at the start, else the faction whose home it is
            out[r["id"]] = claimed if claimed in alive else homes.get(r["id"])
    return out


def ruler_of(store: WorldStore, region_id: str | None) -> dict[str, Any] | None:
    fid = controllers(store).get(region_id or "")
    return store.get_entity(fid) if fid else None


def tax(faction: dict[str, Any] | None) -> float:
    if not faction:
        return 0.0
    return TAX.get(faction["data"].get("kind", "other"), 0.07)


def patrols(faction: dict[str, Any] | None) -> int:
    """Road danger the ruler adds (-1 lawful, +1 chaotic, 0 otherwise)."""
    if not faction:
        return 0
    align = str(faction["data"].get("alignment", ""))
    return -1 if align.startswith("lawful") else 1 if align.startswith("chaotic") else 0


def overlay(store: WorldStore) -> dict[str, Any]:
    """For the map: each region's ruler, its colour, tax and how it sees the player."""
    factions = {f["id"]: f for f in store.list_entities("faction")}
    colours = {fid: PALETTE[i % len(PALETTE)] for i, fid in enumerate(sorted(factions))}
    out = {}
    for rid, fid in controllers(store).items():
        f = factions.get(fid or "")
        if not f:
            out[rid] = None
            continue
        affinity = rep_.standing(store, f["id"])["affinity"]
        out[rid] = {"id": f["id"], "name": f["name"], "colour": colours[f["id"]], "tax": tax(f),
                    "patrols": patrols(f), "welcome": rep_.tier(affinity)}  # fmt: skip
    return out
