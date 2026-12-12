"""Raids: the living world comes to the towns where heroes stand.

Each world day, a town may be marked for a raid: by a faction at war with its ruler, or by
the region's own raiders. The raid is announced a day ahead (one real hour), in the News,
the chronicle and on the map. Any hero standing in the town can meet it (a card fight
against the raiders); if the town is still undefended when the day comes, it suffers:
prosperity drops and its markets thin for a few days. Towns are never razed by a raid.
"""

from __future__ import annotations

import random
from typing import Any

from app.storage.world_store import WorldStore

RAID_ODDS = 0.15  # per day, times the world's pace
HERE_SHARE = 0.7  # how often the raid falls on a town a hero is in (when there is one)
WARNING_DAYS = 1
RENOWN = 40
GOLD_PER_LEVEL = 6
TOWN_GOOD_WORD = 12  # affinity a town gives its defenders
RAIDER = {
    "name": "Raider",
    "threat": "standard",
    "description": "Hard-bitten raiders after food, coin and captives.",
    "attack_name": "hacked blade",
}


def _day(store: WorldStore) -> int:
    return int((store.get_meta("clock") or {}).get("day", 1))


def _w(store: WorldStore) -> dict[str, Any]:
    return store.get_world_meta("world") or {}


def pending(store: WorldStore) -> dict[str, dict[str, Any]]:
    """Raids announced and not yet met, by town id."""
    return dict(_w(store).get("raids") or {})


def at(store: WorldStore, town_id: str | None) -> dict[str, Any] | None:
    return pending(store).get(town_id or "")


# ---- in the world's daily turn (called from world._Tick) ---------------------------------


def maybe_announce(tick: Any, pace: float) -> None:
    raids = tick.w.setdefault("raids", {})
    if tick.rng.random() >= RAID_ODDS * pace:
        return
    living = [t for t in tick.living_towns() if t not in raids]
    if not living:
        return
    occupied = [t for t in living if t in tick.here]
    tid = tick.rng.choice(occupied if occupied and tick.rng.random() < HERE_SHARE else living)
    ctl = tick.w["towns"][tid]["controller"]
    enemies = [x["b"] if x["a"] == ctl else x["a"] for x in tick.w["wars"] if ctl and ctl in (x["a"], x["b"])]
    by = tick.rng.choice(enemies) if enemies else None
    raids[tid] = {"due": tick.day + WARNING_DAYS, "by": by, "announced": tick.day}
    who = tick.name(by) if by else "Raiders"
    tick.report(
        "raid_warning",
        f"{who} are gathering to raid {tick.name(tid)}. The raid comes tomorrow; any hero there can stand against it.",
        [tid, by],
    )


def land_due(tick: Any) -> None:
    """Raids whose day has come and that nobody met: the town pays."""
    raids = tick.w.setdefault("raids", {})
    for tid, r in list(raids.items()):
        if r["due"] > tick.day:
            continue
        raids.pop(tid)
        t = tick.w["towns"].get(tid)
        if not t or t["status"] == "ruined":
            continue
        t["prosperity"] = max(1, t["prosperity"] - 1)
        tick.add_effect(tid, "raided", by=r.get("by"))
        who = tick.name(r.get("by")) if r.get("by") else "Raiders"
        tick.report("raided", f"{who} raided {tick.name(tid)} with no one to stop them. Stores are looted and prices climb.",
                    [tid, r.get("by")])  # fmt: skip


# ---- meeting a raid -----------------------------------------------------------------------


def foes(store: WorldStore, town: dict[str, Any], raid: dict[str, Any], rng: random.Random) -> list[dict[str, Any]]:
    """Who comes at the defenders: the raiding faction's soldiers, or the region's foes."""
    by = store.get_entity(raid["by"]) if raid.get("by") else None
    if by:
        lead = {**RAIDER, "name": f"{by['name']} raider", "description": f"Soldiers of {by['name']}, come to plunder."}
        return [{**lead, "count": 3 + rng.randint(0, 1)}, {**lead, "name": f"{by['name']} captain", "threat": "elite", "count": 1}]
    region = store.get_entity(town["data"].get("region_id") or "")
    from app.play import grind as grd

    pack = grd._foe_list(region) if region else []
    if not pack:
        return [{**RAIDER, "count": 3 + rng.randint(0, 1)}]
    lead = pack[0]
    out = [{**lead, "count": 3 if lead.get("threat") == "minion" else 2}]
    if len(pack) > 1:
        out.append({**pack[1], "count": 1})
    return out


def repelled(store: WorldStore, town: dict[str, Any], character: dict[str, Any], turn: int) -> str:
    """The defenders won: the raid is over, the town is grateful. Returns the line to show."""
    from app.play import chronicle as chron
    from app.play import renown as ren
    from app.play import reputation as rep

    w = _w(store)
    raid = (w.get("raids") or {}).pop(town["id"], None)
    if raid is None:
        return ""
    day = _day(store)
    who = (store.get_entity(raid["by"]) or {}).get("name") if raid.get("by") else None
    text = f"{character['name']} drove {who or 'the raiders'} from {town['name']}."
    store.set_world_meta("world", w)
    store.set_world_meta("news", (store.get_world_meta("news") or [])[-40:] + [
        {"day": day, "kind": "raid_repelled", "text": text, "about": [town["id"], raid.get("by")] if raid.get("by") else [town["id"]]}
    ])
    chron.record(store, "raid_repelled", text, {"town_id": town["id"], "by": raid.get("by")}, hex=town["data"].get("hex"))
    book = rep._book(store)
    rep._bump(store, book, town["id"], TOWN_GOOD_WORD, "drove off a raid", day)
    store.save_standings(book)
    gold = GOLD_PER_LEVEL * int(character.get("level", 1))
    character["gold"] = int(character.get("gold", 0)) + gold
    ren.award(store, character, RENOWN, f"defended {town['name']}", turn)
    return f"{town['name']} is safe. The townsfolk press {gold} gold on you for your trouble."


def markers(store: WorldStore) -> list[dict[str, Any]]:
    """For the map: towns under threat of a raid."""
    out = []
    for tid, r in pending(store).items():
        town = store.get_entity(tid)
        if not town or not town["data"].get("hex"):
            continue
        by = store.get_entity(r["by"]) if r.get("by") else None
        out.append({"town_id": tid, "name": town["name"], "hex": town["data"]["hex"], "due": r["due"],
                    "by": by["name"] if by else "Raiders"})  # fmt: skip
    return out
