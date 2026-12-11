"""Relics: three kinds of lasting treasure.

* **Quest relics** (3 to 5 a world): each rests at a ruin or dungeon, guarded. A legend
  about it is told in the nearest town; following it is a quest the game tracks (go to the
  town, go to the place, beat the guardian). A hero wears up to ``SLOTS`` of them, each a
  fight passive at legendary strength plus +1 to every check.
* **Collection relics** (12 a world): small trinkets that drop now and then from elites and
  bosses anywhere (more often at grind spot bosses and lairs). Every one a hero owns adds a
  small bonus (gold, XP or checks) without a slot. A second copy is sold for gold.
* **Uber relics** (5, one of each power): made from ``SHARDS`` shards of their kind, which
  drop only in the endgame grind spots (level ``SHARD_LEVEL`` and up; each spot drops one
  kind), about 100 hours of grinding for one. A spot also drops the finished relic outright,
  ``OUTRIGHT`` per kill. Shards and uber relics are bound. They take no slot: each is a power
  the hero uses from the relics panel.

Where everything is follows from the world's seed; the model writes the names and the
legends once (worldgen step "relics"), and the code has names of its own as a fallback.
A hero's relics live on their sheet under ``relics``.
"""

from __future__ import annotations

import hashlib
import random
import time
from typing import Any

from app.play import grind as grd
from app.play.cards import gear
from app.rules import levels as lv

SLOTS = 3
SHARDS = 100
SHARD_LEVEL = 81  # the endgame: danger 5 regions
# Active play runs about one grind fight a minute, so 1 in 60 is a shard an hour: 100 hours.
SHARD_CHANCE = 1 / 60
OUTRIGHT = 0.000001  # 0.0001% a kill
COLLECTION_CHANCE = {"elite": 0.003, "boss": 0.01}  # a collection relic, per foe of that threat
LAIR_COLLECTION = 0.25  # a lair's boss, per hero
COLLECTION_SIZE = 12
DUPLICATE_GOLD = 150
QUEST_PASSIVES = ("might_start", "ward_start", "draw_first", "guard_first")
COLLECTION_KINDS = (("gold", 2), ("xp", 2), ("check", 1))  # +2% gold, +2% XP, +1 to checks (capped)
CHECK_CAP = 3  # the most collection relics can add to a check
COOLDOWN_S = 600  # an uber power, once every ten minutes of real time

UBER: dict[str, dict[str, str]] = {
    "endless_healing": {"name": "The Bottomless Draught", "text": "Heal half your HP, outside a fight."},
    "endless_mana": {"name": "The Unfailing Well", "text": "Refill your spell slots and class pools, outside a fight."},
    "mount_swap": {"name": "The Stable Key", "text": "Call any mount you own to you, from any stable."},
    "town_teleport": {"name": "The Wayfarer's Stone", "text": "Step to any settlement you have visited."},
    "party_summon": {"name": "The Calling Horn", "text": "Call a hero in this world to your side, if they aren't fighting."},
}
UBER_ORDER = list(UBER)


def _roll(seed: Any, key: str) -> int:
    return int(hashlib.sha256(f"{seed}:relic:{key}".encode()).hexdigest()[:8], 16)


def quest_count(regions: int) -> int:
    return max(3, min(5, 2 + regions // 4))


# ---- the world's relics -------------------------------------------------------------


def _hex_of(e: dict[str, Any]) -> list[int] | None:
    h = (e.get("data") or {}).get("hex")
    return [int(h[0]), int(h[1])] if h else None


def _nearest_town(store: Any, hex_: list[int]) -> dict[str, Any] | None:
    from app.worldgen.hexmap import hex_distance

    towns = [s for s in store.list_entities("settlement") if _hex_of(s) and s["data"].get("status") != "ruined"]
    return min(towns, key=lambda s: hex_distance(tuple(_hex_of(s)), tuple(hex_)), default=None)


def places(store: Any) -> list[dict[str, Any]]:
    """Where the quest relics rest (by seed): ruins and dungeons, spread over the regions,
    each with the town that tells its legend."""
    seed = store.get_world_meta("seed") or 0
    regions = {r["id"]: r for r in store.list_entities("region") if not (r.get("data") or {}).get("continent")}
    pois = [p for p in store.list_entities("poi") if _hex_of(p) and p["data"].get("region_id") in regions and not p["data"].get("site")]
    pois.sort(key=lambda p: _roll(seed, p["id"]))
    picked: list[dict[str, Any]] = []
    used: set[str] = set()
    for p in pois:  # one per region first, then any
        if p["data"]["region_id"] not in used:
            picked.append(p)
            used.add(p["data"]["region_id"])
    picked += [p for p in pois if p not in picked]
    out = []
    for i, p in enumerate(picked[: quest_count(len(regions))]):
        region = regions[p["data"]["region_id"]]
        danger = int((region.get("data") or {}).get("danger_level", 2))
        town = _nearest_town(store, _hex_of(p))
        out.append({
            "id": f"relic:{i}",
            "poi_id": p["id"],
            "place": p["name"],
            "hex": _hex_of(p),
            "region": region["name"],
            "town_id": town["id"] if town else None,
            "town": town["name"] if town else "",
            "level": min(lv.MAX_LEVEL, grd.band(danger)[1]),
            "passive": QUEST_PASSIVES[i % len(QUEST_PASSIVES)],
        })
    return out


def collection_slots() -> list[dict[str, Any]]:
    return [
        {"id": f"curio:{i}", "kind": COLLECTION_KINDS[i % len(COLLECTION_KINDS)][0], "n": COLLECTION_KINDS[i % len(COLLECTION_KINDS)][1]}
        for i in range(COLLECTION_SIZE)
    ]


def world(store: Any) -> dict[str, list[dict[str, Any]]]:
    """Every relic of the world, with names (the model's, else the code's)."""
    words = store.get_world_meta("relics") or {}
    quest = []
    for i, r in enumerate(places(store)):
        w = (words.get("quest") or [{}] * 99)[i] if i < len(words.get("quest") or []) else {}
        quest.append({
            **r,
            "name": w.get("name") or f"The Relic of {r['place']}",
            "description": w.get("description") or f"A treasure of old, lost in {r['place']}.",
            "legend": w.get("legend") or f"They say in {r['town'] or r['region']} that something precious lies in {r['place']}.",
            "guardian": w.get("guardian") or f"Warden of {r['place']}",
            "guardian_attack": w.get("guardian_attack") or "an ancient blade",
        })
    collection = []
    names = words.get("collection") or []
    for i, c in enumerate(collection_slots()):
        w = names[i] if i < len(names) else {}
        collection.append({**c, "name": w.get("name") or f"Curio no. {i + 1}", "description": w.get("description") or "A small old thing."})
    uber = []
    named = words.get("uber") or []
    for i, kind in enumerate(UBER_ORDER):
        w = named[i] if i < len(named) else {}
        uber.append({"id": kind, "name": w.get("name") or UBER[kind]["name"], "description": w.get("description") or "", "text": UBER[kind]["text"]})
    return {"quest": quest, "collection": collection, "uber": uber}


def quest_relic(store: Any, relic_id: str) -> dict[str, Any] | None:
    return next((r for r in world(store)["quest"] if r["id"] == relic_id), None)


def shard_kind(spot: dict[str, Any]) -> str | None:
    """Which uber relic's shards an endgame grind spot drops, or None below the band."""
    if int(spot.get("level", 0)) < SHARD_LEVEL:
        return None
    return UBER_ORDER[_roll("shards", spot["id"]) % len(UBER_ORDER)]


# ---- a hero's relics ----------------------------------------------------------------


def of(sheet: dict[str, Any]) -> dict[str, Any]:
    r = sheet.setdefault("relics", {})
    r.setdefault("quest", [])  # ids owned
    r.setdefault("worn", [])  # ids in the slots
    r.setdefault("collection", [])
    r.setdefault("shards", {})
    r.setdefault("uber", [])
    r.setdefault("used", {})  # uber power -> when last used
    return r


def has_quest_relic(store: Any, relic_id: str) -> bool:
    """Only one of each quest relic exists: has any hero claimed it?"""
    claimed = store.get_world_meta("relics_claimed") or {}
    return relic_id in claimed


def give_quest_relic(store: Any, sheet: dict[str, Any], relic_id: str) -> None:
    r = of(sheet)
    if relic_id not in r["quest"]:
        r["quest"].append(relic_id)
    if relic_id not in r["worn"] and len(r["worn"]) < SLOTS:
        r["worn"].append(relic_id)
    found = quest_relic(store, relic_id)
    r.setdefault("names", {})[relic_id] = found["name"] if found else "A relic"
    claimed = dict(store.get_world_meta("relics_claimed") or {})
    claimed[relic_id] = sheet.get("id")
    store.set_world_meta("relics_claimed", claimed)


def wear(sheet: dict[str, Any], relic_id: str, on: bool) -> None:
    r = of(sheet)
    if relic_id not in r["quest"]:
        raise ValueError("You don't have that relic")
    if on:
        if relic_id in r["worn"]:
            return
        if len(r["worn"]) >= SLOTS:
            raise ValueError(f"You can wear {SLOTS} relics at once. Take one off first.")
        r["worn"].append(relic_id)
    elif relic_id in r["worn"]:
        r["worn"].remove(relic_id)


def passives(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """The fight passives of the quest relics a hero wears, at legendary strength."""
    worn = (sheet.get("relics") or {}).get("worn") or []
    if not worn:
        return []
    level = int(sheet.get("level", 1))
    known = {k: {"name": v} for k, v in ((sheet.get("relics") or {}).get("names") or {}).items()}
    out = []
    for rid in worn:
        try:
            n = int(rid.split(":")[1])
        except (IndexError, ValueError):
            continue
        kind = QUEST_PASSIVES[n % len(QUEST_PASSIVES)]
        name = (known.get(rid) or {}).get("name") or "A relic"
        out.append({"kind": kind, "n": gear._amount(kind, level, {"rarity": "legendary"}), "source": name})
    return out


def bonus(sheet: dict[str, Any], kind: str) -> int:
    """What the hero's relics and feats add: "gold" and "xp" in percent, "check" in points."""
    from app.play.cards import feats

    r = sheet.get("relics") or {}
    total = sum(c["n"] for c in collection_slots() if c["id"] in (r.get("collection") or []) and c["kind"] == kind)
    if kind == "check":
        total = min(CHECK_CAP, total) + len(r.get("worn") or [])
    return total + feats.bonus(sheet, kind)  # and the accessories' feats


def boosted(sheet: dict[str, Any], kind: str, amount: int) -> int:
    pct = bonus(sheet, kind)
    return amount + round(amount * pct / 100) if pct else amount


# ---- drops ---------------------------------------------------------------------------


def roll_finds(
    rng: random.Random, sheet: dict[str, Any], foes: list[dict[str, Any]], spot: dict[str, Any] | None, lair: bool
) -> list[str]:
    """Relic finds for one hero after a won fight. Changes the sheet; returns lines to show."""
    r = of(sheet)
    lines: list[str] = []
    chance = 0.0
    for f in foes:
        chance += COLLECTION_CHANCE.get(f.get("threat") or "", 0.0)
    if spot and spot.get("boss_fight"):
        chance *= 3
    if lair:
        chance = max(chance, LAIR_COLLECTION)
    if chance and rng.random() < chance:
        curio = rng.choice(collection_slots())
        if curio["id"] in r["collection"]:
            sheet["gold"] = int(sheet.get("gold", 0)) + DUPLICATE_GOLD
            lines.append(f"a curio you already own, sold for {DUPLICATE_GOLD} gold")
        else:
            r["collection"].append(curio["id"])
            lines.append(f"curio:{curio['id']}")
    kind = shard_kind(spot) if spot else None
    if kind and kind not in r["uber"]:
        kills = max(1, len(foes))
        if any(rng.random() < OUTRIGHT for _ in range(kills)):
            r["uber"].append(kind)
            r["shards"].pop(kind, None)
            lines.append(f"uber:{kind}")
        elif rng.random() < SHARD_CHANCE:
            r["shards"][kind] = int(r["shards"].get(kind, 0)) + 1
            lines.append(f"shard:{kind}")
            if r["shards"][kind] >= SHARDS:
                r["shards"].pop(kind)
                r["uber"].append(kind)
                lines.append(f"uber:{kind}")
    return lines


def describe(store: Any, lines: list[str], sheet: dict[str, Any]) -> list[str]:
    """Turn roll_finds' lines into words."""
    w = world(store)
    curios = {c["id"]: c for c in w["collection"]}
    ubers = {u["id"]: u for u in w["uber"]}
    out = []
    for line in lines:
        kind, _, key = line.partition(":")
        if kind == "curio" and key in curios:
            out.append(f"a relic for your collection, {curios[key]['name']}")
        elif kind == "shard" and key in ubers:
            n = (sheet.get("relics") or {}).get("shards", {}).get(key, 0)
            out.append(f"a shard of {ubers[key]['name']} ({n}/{SHARDS})")
        elif kind == "uber" and key in ubers:
            out.append(f"{ubers[key]['name']}, whole at last")
        else:
            out.append(line)
    return out


def ready(sheet: dict[str, Any], power: str, now: float | None = None) -> float:
    """Seconds until this uber power can be used again (0 if ready)."""
    used = float((sheet.get("relics") or {}).get("used", {}).get(power, 0))
    left = used + COOLDOWN_S - (now if now is not None else time.time())
    return max(0.0, left)


def view(store: Any, sheet: dict[str, Any]) -> dict[str, Any]:
    r = of(sheet)
    w = world(store)
    claimed = store.get_world_meta("relics_claimed") or {}
    now = time.time()
    return {
        "slots": SLOTS,
        "quest": [
            {
                **{k: q[k] for k in ("id", "name", "description", "legend", "place", "town", "region", "level")},
                "passive": gear.passive_text({"kind": q["passive"], "n": gear._amount(q["passive"], int(sheet.get("level", 1)), {"rarity": "legendary"})}),
                "owned": q["id"] in r["quest"],
                "worn": q["id"] in r["worn"],
                "claimed": q["id"] in claimed and q["id"] not in r["quest"],
            }
            for q in w["quest"]
        ],
        "collection": [
            {**c, "owned": c["id"] in r["collection"], "text": _curio_text(c)} for c in w["collection"]
        ],
        "uber": [
            {
                **u,
                "owned": u["id"] in r["uber"],
                "shards": int(r["shards"].get(u["id"], 0)),
                "wait": round(ready(sheet, u["id"], now)) if u["id"] in r["uber"] else 0,
            }
            for u in w["uber"]
        ],
        "shards_needed": SHARDS,
        "bonus": {k: bonus(sheet, k) for k in ("gold", "xp", "check")},
    }


def _curio_text(c: dict[str, Any]) -> str:
    return {"gold": f"+{c['n']}% gold from fights", "xp": f"+{c['n']}% XP from fights", "check": f"+{c['n']} to checks"}[c["kind"]]


def codex(store: Any) -> None:
    w = world(store)
    for q in w["quest"]:
        store.add_lore(
            f"Legend of {q['name']}",
            "legend",
            f"{q['legend']}\n\n{q['description']} It is said to rest in {q['place']}, in {q['region']}, guarded by {q['guardian']}.",
            tags=["relic"],
        )
    lines = ["Small treasures that turn up now and then on the fallen. Each adds a little to its keeper."]
    lines += [f"\n**{c['name']}**: {c['description']} ({_curio_text(c)})" for c in w["collection"]]
    store.add_lore("Curios of the world", "item", "\n".join(lines), tags=["relic"])
    lines = [f"Five great relics, each made whole from {SHARDS} shards found only in the world's deadliest places."]
    lines += [f"\n**{u['name']}**: {u['description']} *{u['text']}*" for u in w["uber"]]
    store.add_lore("The great relics", "legend", "\n".join(lines), tags=["relic"])
