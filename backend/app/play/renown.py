"""Renown: what each region thinks of a hero's good deeds, spent on regional favours.

A hero earns renown in the region where they do good: finishing quests, felling the lairs'
great foes, freeing a relic from its guardian, winning people over. (Grinding, trade and bad
deeds earn none; infamy is a later idea.) Each region keeps its own count, capped at
``DAILY_CAP`` a game day so a long session can't buy everything at once.

Renown is a currency: the hero spends it on favours in that region, each with
``MAX_RANK`` ranks costing ``rank * RANK_COST``:

* spoils: more finds on the fallen there;
* bargain: its shops charge less;
* trade: its shops pay more;
* valor: more XP from its fights.

Spent renown still counts towards the hero's standing title (``title``), so spending never
makes a region forget you. Guilds will keep their own renown (``guild`` key, stage 23).
"""

from __future__ import annotations

from typing import Any

MAX_RANK = 10
RANK_COST = 25
DAILY_CAP = 200
QUEST = {"small": 20, "medium": 40, "large": 80}
LAIR = 50
WORLD_BOSS = 150
GUARDIAN = 60
GOOD_WORD = 5  # a person, town or faction thinks better of you
BUFFS: dict[str, dict[str, Any]] = {
    "spoils": {"label": "Spoils", "per_rank": 0.03, "text": "+{p}% chance of finds on the fallen"},
    "bargain": {"label": "Bargains", "per_rank": 0.015, "text": "shops charge {p}% less"},
    "trade": {"label": "Fair trade", "per_rank": 0.02, "text": "shops pay {p}% more"},
    "valor": {"label": "Valor", "per_rank": 0.02, "text": "+{p}% XP from fights"},
}
TITLES = ((0, "Unknown"), (50, "Noticed"), (200, "Known"), (500, "Respected"), (1200, "Honoured"), (2500, "Renowned"), (5000, "Legendary"))


def of(sheet: dict[str, Any], region_id: str) -> dict[str, Any]:
    book = sheet.setdefault("renown", {})
    r = book.setdefault(region_id, {})
    r.setdefault("points", 0)  # earned in all, never goes down
    r.setdefault("spent", 0)
    r.setdefault("buffs", {})
    return r


def free(sheet: dict[str, Any], region_id: str) -> int:
    r = (sheet.get("renown") or {}).get(region_id) or {}
    return int(r.get("points", 0)) - int(r.get("spent", 0))


def title(points: int) -> str:
    out = TITLES[0][1]
    for need, name in TITLES:
        if points >= need:
            out = name
    return out


def earn(sheet: dict[str, Any], region_id: str | None, points: int, day: int) -> int:
    """Add renown in a region, up to what's left of today's cap. Returns what was added."""
    if not region_id or points <= 0:
        return 0
    r = of(sheet, region_id)
    today = r.get("today") or {}
    used = int(today.get("n", 0)) if today.get("day") == day else 0
    gain = max(0, min(points, DAILY_CAP - used))
    r["today"] = {"day": day, "n": used + gain}
    r["points"] = int(r["points"]) + gain
    return gain


def rank(sheet: dict[str, Any], region_id: str | None, buff: str) -> int:
    if not region_id:
        return 0
    r = (sheet.get("renown") or {}).get(region_id) or {}
    return int((r.get("buffs") or {}).get(buff, 0))


def factor(sheet: dict[str, Any] | None, region_id: str | None, buff: str) -> float:
    """The buff's share in this region: 0.06 means +6% (or 6% less, for bargains)."""
    if not sheet:
        return 0.0
    return rank(sheet, region_id, buff) * float(BUFFS[buff]["per_rank"])


def cost(next_rank: int) -> int:
    return next_rank * RANK_COST


def buy(sheet: dict[str, Any], region_id: str, buff: str) -> int:
    """Raise a buff one rank with the region's free renown. Returns the new rank."""
    if buff not in BUFFS:
        raise ValueError("No such favour")
    r = of(sheet, region_id)
    now = int(r["buffs"].get(buff, 0))
    if now >= MAX_RANK:
        raise ValueError("That favour is at its highest rank")
    price = cost(now + 1)
    if free(sheet, region_id) < price:
        raise ValueError(f"That takes {price} renown here; you have {free(sheet, region_id)} to spend")
    r["spent"] = int(r["spent"]) + price
    r["buffs"][buff] = now + 1
    return now + 1


def describe(buff: str, rank_: int) -> str:
    b = BUFFS[buff]
    return b["text"].format(p=round(rank_ * b["per_rank"] * 100, 1))


def view(sheet: dict[str, Any], regions: dict[str, dict[str, Any]], here: str | None) -> dict[str, Any]:
    book = sheet.get("renown") or {}
    rows = []
    for rid in sorted(set(book) | ({here} if here else set()), key=lambda k: (k != here, (regions.get(k) or {}).get("name", k))):
        if rid not in regions:
            continue
        r = book.get(rid) or {}
        pts = int(r.get("points", 0))
        rows.append(
            {
                "region_id": rid,
                "name": regions[rid]["name"],
                "here": rid == here,
                "points": pts,
                "free": free(sheet, rid),
                "title": title(pts),
                "today": int((r.get("today") or {}).get("n", 0)),
                "buffs": [
                    {
                        "id": k,
                        "label": b["label"],
                        "rank": rank(sheet, rid, k),
                        "text": describe(k, rank(sheet, rid, k)) if rank(sheet, rid, k) else "",
                        "next": describe(k, rank(sheet, rid, k) + 1) if rank(sheet, rid, k) < MAX_RANK else "",
                        "cost": cost(rank(sheet, rid, k) + 1) if rank(sheet, rid, k) < MAX_RANK else None,
                    }
                    for k, b in BUFFS.items()
                ],
            }
        )
    return {"regions": rows, "daily_cap": DAILY_CAP, "max_rank": MAX_RANK}


def region_here(store: Any) -> dict[str, Any] | None:
    from app.worldgen import nature

    return nature.region_at(store, (store.get_meta("party") or {}).get("hex"))


def award(store: Any, sheet: dict[str, Any], points: int, why: str, turn: int = 0) -> int:
    """Renown for a good deed in the region the party stands in, noted in the log."""
    from app.play import clock as clk

    region = region_here(store)
    if not region:
        return 0
    gain = earn(sheet, region["id"], points, int(clk.read(store)["day"]))
    if gain:
        store.add_message(
            "renown",
            f"+{gain} renown in {region['name']} ({why}).",
            {"region_id": region["id"], "gain": gain},
            turn,
        )
    return gain
