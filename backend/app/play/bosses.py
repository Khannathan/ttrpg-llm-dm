"""World bosses: one great foe in a lair in every region, and one to three world bosses in
the most dangerous lands.

Like grind spots, where a lair is follows from the map and the world's seed; only the
bosses' names, titles and words are stored (world meta ``world_bosses``, written once by
the model at world creation, with names from the code as a fallback). When a boss falls
its lair stands empty for a while (real time) and then something new claims it: world
meta ``boss_kills`` keeps when each fell.

A region boss fights at the top of its region's level band (+2) with three times a boss's
HP; a world boss at level 50 with six times. Both are sized for the party like any fight,
so four heroes meet a sturdier boss than one. Beating one gives every hero a trophy of at
least rare (region) or epic (world) quality, on top of the ordinary drops.
"""

from __future__ import annotations

import hashlib
import time
from typing import Any

from app.play import grind as grd
from app.rules import levels as lv

REGION_HP = 3.0  # a region boss has this many times a boss's HP
WORLD_HP = 6.0
REGION_RESPAWN = 24 * 3600  # seconds of real time before a lair has a new boss
WORLD_RESPAWN = 72 * 3600
REGION_FLOOR = "rare"  # the least a region boss's trophy can be
WORLD_FLOOR = "epic"
WORLD_UNIQUE = 0.05  # a world boss's trophy is now and then a unique
MAX_WORLD = 3

ATTACKS = ("a crushing blow", "a sweeping strike", "a terrible roar", "rending claws")


def _roll(seed: Any, key: str) -> int:
    return int(hashlib.sha256(f"{seed}:boss:{key}".encode()).hexdigest()[:8], 16)


def world_count(regions: int) -> int:
    """1 world boss for a small world, up to 3 for a big one."""
    return max(1, min(MAX_WORLD, 1 + regions // 6))


def _lead_foe(region: dict[str, Any]) -> dict[str, Any] | None:
    order = ("minion", "standard", "elite", "boss")
    foes = [f for f in ((region.get("data") or {}).get("foes") or []) if f.get("name")]
    if not foes:
        return None
    return sorted(foes, key=lambda f: order.index(f["threat"]) if f.get("threat") in order else 1)[-1]


def _code_name(boss: dict[str, Any]) -> tuple[str, str]:
    kin = boss.get("kin") or "Beast"
    if boss["world"]:
        return f"The Undying {kin}", "Terror of the World"
    return f"Elder {kin}", f"Lord of {boss['region']}"


def compute(store: Any) -> list[dict[str, Any]]:
    """Every boss in the world: one per region with land to stand on, then the world
    bosses, each in its own lair. Names come from world meta."""
    seed = store.get_world_meta("seed") or 0
    cells = store.all_hexes()
    if not cells:
        return []
    taken = {tuple(s["hex"]) for s in grd.compute(store)}
    by_region: dict[str, list[dict[str, Any]]] = {}
    for c in cells:
        if (
            c.get("region_id")
            and c["terrain"] not in grd.NO_SPOT
            and not c.get("feature_id")
            and (c["col"], c["row"]) not in taken
        ):
            by_region.setdefault(c["region_id"], []).append(c)
    regions = store.list_entities("region")
    named = store.get_world_meta("world_bosses") or {}
    kills = store.get_world_meta("boss_kills") or {}
    out: list[dict[str, Any]] = []
    lairs: dict[str, list[dict[str, Any]]] = {}
    for region in regions:
        free = sorted(by_region.get(region["id"]) or [], key=lambda c: _roll(seed, f"{region['id']}:{c['col']},{c['row']}"))
        if free:
            lairs[region["id"]] = free
    for region in regions:
        free = lairs.get(region["id"])
        if not free:
            continue
        danger = int((region.get("data") or {}).get("danger_level", 2))
        lead = _lead_foe(region)
        out.append(_boss(store, f"boss:{region['id']}", region, free[0], danger, lead, False))
    # World bosses live on the first continent, so the ones the model named stay put when
    # more land is built later.
    home = [r for r in regions if not (r.get("data") or {}).get("continent")]
    worst = sorted(
        (r for r in home if lairs.get(r["id"]) and len(lairs[r["id"]]) > 1),
        key=lambda r: (-int((r.get("data") or {}).get("danger_level", 2)), _roll(seed, r["id"])),
    )
    for i, region in enumerate(worst[: world_count(len(home))]):
        danger = int((region.get("data") or {}).get("danger_level", 2))
        out.append(_boss(store, f"world:{i}", region, lairs[region["id"]][1], danger, _lead_foe(region), True))
    now = time.time()
    for b in out:
        n = named.get(b["id"]) or {}
        code_name, code_title = _code_name(b)
        b["name"] = (n.get("name") or "").strip() or code_name
        b["title"] = (n.get("title") or "").strip() or code_title
        b["description"] = (n.get("description") or "").strip() or (
            f"Something old and vast has made its lair in {b['region']}."
        )
        b["attack_name"] = (n.get("attack_name") or "").strip() or b.get("attack_name") or ATTACKS[_roll(seed, b["id"]) % len(ATTACKS)]
        fell = kills.get(b["id"])
        back = float(fell) + (WORLD_RESPAWN if b["world"] else REGION_RESPAWN) if fell else 0.0
        b["back_at"] = back if back > now else None
        b["alive"] = b["back_at"] is None
    return out


def _boss(
    store: Any, bid: str, region: dict[str, Any], cell: dict[str, Any], danger: int, lead: dict[str, Any] | None, world: bool
) -> dict[str, Any]:
    from app.play import tiers

    _, hi = tiers.split(*tiers.continent_range(store, tiers.continent_of(region)), danger)
    top = tiers.continent_range(store, tiers.continent_of(region))[1]
    level = top if world else min(top, hi + 2)  # a world boss at its continent's very top
    return {
        "id": bid,
        "world": world,
        "hex": [cell["col"], cell["row"]],
        "region_id": region["id"],
        "region": region["name"],
        "terrain": cell["terrain"],
        "danger": danger,
        "level": level,
        "recommended": grd.recommended_cp(level),
        "kin": (lead or {}).get("name") or "",
        "attack_name": (lead or {}).get("attack_name") or "",
        "ranged": bool((lead or {}).get("ranged")),
    }


def spec(boss: dict[str, Any]) -> dict[str, Any]:
    """The boss as a foe spec for the card engine."""
    return {
        "name": boss["name"],
        "threat": "boss",
        "count": 1,
        "description": f"{boss['title']}. {boss['description']}",
        "attack_name": boss["attack_name"],
        "ranged": boss.get("ranged", False),
        "hp_mult": WORLD_HP if boss["world"] else REGION_HP,
    }


def at(store: Any, hex_: list[int] | tuple[int, int] | None) -> dict[str, Any] | None:
    if not hex_:
        return None
    h = [int(hex_[0]), int(hex_[1])]
    return next((b for b in compute(store) if b["hex"] == h), None)


def get(store: Any, boss_id: str) -> dict[str, Any] | None:
    return next((b for b in compute(store) if b["id"] == boss_id), None)


def slain(store: Any, boss_id: str, when: float | None = None) -> None:
    kills = dict(store.get_world_meta("boss_kills") or {})
    kills[boss_id] = when if when is not None else time.time()
    store.set_world_meta("boss_kills", kills)


def visible(store: Any, revealed: list[list[int]] | None) -> list[dict[str, Any]]:
    seen = {tuple(h) for h in revealed or []}
    return [b for b in compute(store) if tuple(b["hex"]) in seen]


def marker(b: dict[str, Any]) -> dict[str, Any]:
    return {k: b[k] for k in ("id", "name", "title", "hex", "level", "recommended", "world", "alive", "back_at")}


def codex(store: Any) -> None:
    """A codex page for every boss (lore category "boss")."""
    for b in compute(store):
        text = (
            f"**{b['name']}**, {b['title']}. {b['description']}\n\nIts lair lies in {b['region']}. "
            + ("A world boss: one of the greatest threats there is. " if b["world"] else "")
            + f"It fights at level {b['level']}; bring about {b['recommended']} card power per hero."
        )
        store.add_lore(b["name"], "boss", text, tags=["boss", "world boss" if b["world"] else "region boss"])
