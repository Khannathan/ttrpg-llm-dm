"""Mounts: faster travel.

A mount is an item in the pack (kind "mount") with a speed by its rarity, from 1.25 times
(common) to 2.5 times (mythic). The one a hero rides is "equipped"; a party travels at the
pace of its slowest rider (no mount: 1), so journeys take fewer days (fewer rations, fewer
days for trouble to find you).

A hero can keep one mount with them without a stable: the one they ride. Every other mount
lives in a town stable, rented by the day (``RENT``, part of the daily upkeep). While the
hero owes upkeep they can't take a mount out. Stablemasters sell common and uncommon
mounts and buy any but mythic ones at half price; mounts trade like other items, but
mythic mounts are bound.

Mount Horns drop in grind spots (``HORN_CHANCE`` a fight, rarity by the spot's level);
blowing one calls a mount of that rarity. Mythic mounts have lairs (one or two a world,
placed by seed): beat the beast there in a card fight and it bows to you.
"""

from __future__ import annotations

import hashlib
import math
import random
from typing import Any

from app.play import grind as grd
from app.rules import items as itm
from app.rules import levels as lv

SPEED = {"common": 1.25, "uncommon": 1.5, "rare": 1.75, "epic": 2.0, "legendary": 2.25, "unique": 2.5}
PRICE = {"common": 80, "uncommon": 250, "rare": 800, "epic": 2500, "legendary": 7000, "unique": 0}
RENT = {"common": 2, "uncommon": 3, "rare": 4, "epic": 5, "legendary": 6, "unique": 8}  # gold a day
SELL_RATE = 0.5
HORN_CHANCE = 0.005
NO_STABLE = ("hamlet", "outpost")
SPECIES = {
    "common": ("Pony", "Riding horse", "Mule"),
    "uncommon": ("Courser", "Palfrey", "Steppe runner"),
    "rare": ("Warhorse", "Destrier", "Sand strider"),
    "epic": ("Swiftstrider", "Moon courser", "Thunderhoof"),
    "legendary": ("Stormcharger", "Sunmane", "Ashwind steed"),
}
MYTHIC_HP = 2.5


def _roll(seed: Any, key: str) -> int:
    return int(hashlib.sha256(f"{seed}:mount:{key}".encode()).hexdigest()[:8], 16)


def make(rarity: str, rng: random.Random, name: str | None = None, mythic: bool = False, description: str = "") -> dict[str, Any]:
    species = name or rng.choice(SPECIES.get(rarity, SPECIES["common"]))
    item = itm.make_item("mount", species, "unique" if mythic else rarity, description)
    item["speed"] = SPEED["unique" if mythic else rarity]
    item["price"] = PRICE["unique" if mythic else rarity]
    item.pop("level", None)
    if mythic:
        item["mythic"] = True
        item["bound"] = "mythic"
    return item


def owned(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    return [i for i in sheet.get("inventory") or [] if i.get("kind") == "mount"]


def riding(sheet: dict[str, Any]) -> dict[str, Any] | None:
    return next((m for m in owned(sheet) if m.get("equipped")), None)


def with_hero(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """Mounts with the hero rather than in a stable."""
    return [m for m in owned(sheet) if not m.get("stabled_at")]


def speed(sheets: list[dict[str, Any]]) -> float:
    """The party's pace: its slowest rider's (a hero on foot: 1)."""
    if not sheets:
        return 1.0
    return min(float((riding(s) or {}).get("speed", 1.0)) for s in sheets)


def travel_days(days: int, pace: float) -> int:
    return max(1, math.ceil(days / pace)) if days > 0 else days


def has_stable(town: dict[str, Any] | None) -> bool:
    return bool(town) and town["data"].get("kind") not in NO_STABLE and town["data"].get("status") != "ruined"


def rent_lines(store: Any, sheet: dict[str, Any]) -> list[dict[str, Any]]:
    towns = {t["id"]: t["name"] for t in store.list_entities("settlement")}
    out = []
    for m in owned(sheet):
        if m.get("stabled_at") and not m.get("own_stable"):
            out.append({"label": f"stable for {m['name']} in {towns.get(m['stabled_at'], 'a town')}", "amount": -RENT.get(m["rarity"], 2)})
    return out


def nearest_stable(store: Any, hex_: Any) -> dict[str, Any] | None:
    from app.worldgen.hexmap import hex_distance

    towns = [t for t in store.list_entities("settlement") if has_stable(t) and t["data"].get("hex")]
    if not towns or not hex_:
        return None
    return min(towns, key=lambda t: hex_distance(tuple(t["data"]["hex"]), tuple(hex_)))


def take_in(store: Any, sheet: dict[str, Any], mount: dict[str, Any], here: Any) -> str:
    """A new mount: ridden if the hero has none with them, else sent to a stable (here if
    the town has one, else the nearest). Adds it to the pack. Returns a line."""
    from app.play import shop

    itm.add_item(sheet, mount)
    if not with_hero(sheet)[:-1]:  # the new one is the only one with them
        mount["equipped"] = True
        return f"You ride {mount['name']} now."
    town = shop.settlement_here(store)
    stable = town if has_stable(town) else nearest_stable(store, here)
    if stable is None:
        mount["equipped"] = True
        old = next(m for m in with_hero(sheet) if m is not mount)
        old["equipped"] = False
        return f"You ride {mount['name']} now and lead {old['name']} beside you."
    mount["stabled_at"] = stable["id"]
    mount["equipped"] = False
    return f"{mount['name']} goes to the stable in {stable['name']} ({RENT.get(mount['rarity'], 2)} gold a day)."


def ride(store: Any, sheet: dict[str, Any], mount_id: str, owes: bool, anywhere: bool = False) -> str:
    """Ride this mount. One in a stable can be taken out only in its town (unless called
    from anywhere by a relic), and not while upkeep is owed; the one ridden now goes into
    that stable in its place."""
    from app.play import shop

    m = next((x for x in owned(sheet) if x["id"] == mount_id), None)
    if not m:
        raise ValueError("You don't have that mount")
    if m.get("equipped"):
        return f"You're already riding {m['name']}."
    town = shop.settlement_here(store)
    if m.get("stabled_at"):
        if owes:
            raise ValueError("The stablemaster won't let it go until you pay what you owe")
        if not anywhere and (not town or town["id"] != m["stabled_at"]):
            raise ValueError("That mount is in another town's stable")
        where = m.pop("stabled_at")
        m.pop("own_stable", None)
        current = riding(sheet)
        if current:
            current["equipped"] = False
            current["stabled_at"] = town["id"] if has_stable(town) else where
    else:
        current = riding(sheet)
        if current:
            current["equipped"] = False
    m["equipped"] = True
    return f"You ride {m['name']}."


def stable(store: Any, sheet: dict[str, Any], mount_id: str) -> str:
    from app.play import shop

    from app.play import building

    town = shop.settlement_here(store)
    room = building.stable_room(store, sheet, town["id"]) if town else 0
    if room:  # the hero's own stables: free, up to their size
        kept = sum(1 for x in owned(sheet) if x.get("stabled_at") == town["id"] and x.get("own_stable"))
        if kept < room:
            m = next((x for x in owned(sheet) if x["id"] == mount_id), None)
            if not m or m.get("stabled_at"):
                raise ValueError("That mount isn't with you")
            m["equipped"] = False
            m["stabled_at"] = town["id"]
            m["own_stable"] = True
            return f"You leave {m['name']} in your own stables in {town['name']}."
        if not has_stable(town):
            raise ValueError(f"Your stables here are full ({room})")
    if not has_stable(town):
        raise ValueError("There's no stable here")
    m = next((x for x in owned(sheet) if x["id"] == mount_id), None)
    if not m or m.get("stabled_at"):
        raise ValueError("That mount isn't with you")
    m["equipped"] = False
    m["stabled_at"] = town["id"]
    return f"You leave {m['name']} in the stable in {town['name']} ({RENT.get(m['rarity'], 2)} gold a day)."


def dismount(sheet: dict[str, Any]) -> None:
    m = riding(sheet)
    if m:
        m["equipped"] = False


def stablemaster(town: dict[str, Any], day: int) -> list[dict[str, Any]]:
    """Mounts for sale in a town with a stable: the same all day."""
    if not has_stable(town):
        return []
    rng = random.Random(f"{town['id']}:{day}:mounts")
    out = []
    for i, rarity in enumerate(["common", "common", "uncommon"]):
        m = make(rarity, rng)
        m["id"] = f"sale:{town['id']}:{day}:{i}"
        out.append(m)
    return out


def sell_price(m: dict[str, Any]) -> int:
    return 0 if m.get("mythic") else round(PRICE.get(m["rarity"], 80) * SELL_RATE)


# ---- Mount Horns ----------------------------------------------------------------------


def horn_rarity(level: int) -> str:
    """A horn from a spot of this level calls a mount of about this rarity."""
    return ("common", "uncommon", "rare", "epic", "legendary")[min(4, (max(1, int(level)) - 1) // 20)]


def roll_horn(rng: random.Random, spot: dict[str, Any] | None) -> dict[str, Any] | None:
    if not spot or rng.random() >= HORN_CHANCE:
        return None
    rarity = horn_rarity(int(spot.get("level", 1)))
    horn = itm.make_item("mount_horn", f"Mount Horn ({rarity})", rarity, "Blow it to call a mount.")
    horn.pop("level", None)
    return horn


# ---- mythic lairs ----------------------------------------------------------------------


def mythic_lairs(store: Any) -> list[dict[str, Any]]:
    """One or two places where a mythic beast can be won, by seed: in the most dangerous
    regions, away from settlements, grind spots and bosses' lairs."""
    from app.play import bosses

    seed = store.get_world_meta("seed") or 0
    regions = sorted(
        (r for r in store.list_entities("region") if not (r.get("data") or {}).get("continent")),
        key=lambda r: (-int((r.get("data") or {}).get("danger_level", 2)), _roll(seed, r["id"])),
    )
    taken = {tuple(s["hex"]) for s in grd.compute(store)} | {tuple(b["hex"]) for b in bosses.compute(store)}
    named = store.get_world_meta("mythic_mounts") or {}
    out = []
    for i, region in enumerate(regions[: 1 + len(regions) // 8][:2]):
        cells = [c for c in store.all_hexes() if c.get("region_id") == region["id"] and c["terrain"] not in grd.NO_SPOT
                 and not c.get("feature_id") and (c["col"], c["row"]) not in taken]  # fmt: skip
        if not cells:
            continue
        cell = min(cells, key=lambda c: _roll(seed, f"{c['col']},{c['row']}"))
        danger = int((region.get("data") or {}).get("danger_level", 2))
        mid = f"mythic:{i}"
        n = named.get(mid) or {}
        out.append({
            "id": mid,
            "hex": [cell["col"], cell["row"]],
            "region": region["name"],
            "level": min(lv.MAX_LEVEL, grd.band(danger)[1]),
            "name": n.get("name") or f"The Pale Stallion of {region['name']}",
            "description": n.get("description") or "A beast of legend that no rider has ever kept.",
            "attack_name": n.get("attack_name") or "thundering hooves",
        })
    return out


def mythic_at(store: Any, hex_: Any) -> dict[str, Any] | None:
    return next((m for m in mythic_lairs(store) if hex_ and m["hex"] == list(hex_)), None)
