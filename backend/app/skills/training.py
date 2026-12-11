"""Timed training, run by code: pick an action on your tile and it repeats every few
seconds until the time you queued runs out (30 minutes at most), your pack is full, you
move, or a fight starts. Training started with ``away`` keeps going when you leave the game:
at half speed, for up to 6 hours after you go, and only while the host's PC is on. Coming
back stops it, with the usual summary.

Training state lives on the hero's sheet (``skill_xp`` and ``training``), so it follows
them in and out of parties. ``advance`` settles every try due up to now; the world's
ticker calls it every few seconds for heroes whose players are here.
"""

from __future__ import annotations

import copy
import random
import time
from typing import Any

from app.rules import items as itm
from app.skills import catalog as cat
from app.skills.spots import spots_at

MAX_MINUTES = 30
AWAY_HOURS = 6  # training carries on this long after its player leaves
AWAY_SLOWER = 2  # at half speed
OFF_GAP_S = 120.0  # a longer gap between settles while away: the server was off
INTERRUPT_ODDS = 0.003  # per try: something on the road needs your attention
CAUGHT_ODDS = 0.35  # a failed Thieving try that gets you noticed


class SkillError(ValueError):
    """Shown to the player as is."""


def xp_of(sheet: dict[str, Any], skill_id: str) -> float:
    return float((sheet.get("skill_xp") or {}).get(skill_id, 0))


def level_of(sheet: dict[str, Any], skill_id: str) -> int:
    return cat.level_for(xp_of(sheet, skill_id))


def free_slots(sheet: dict[str, Any]) -> int:
    used = sum(1 for i in sheet.get("inventory", []) if not i.get("equipped"))
    return cat.PACK_SLOTS - used


def material_item(store: Any, s: dict[str, Any], tier: int, qty: int = 1, name: str | None = None) -> dict[str, Any]:
    item = itm.make_item("material", name or cat.product(store, s, tier), qty=qty, source=s["id"])
    item["price"] = cat.TIER_PRICE[tier]
    item["material"] = {"skill": s["id"], "kind": s.get("material"), "tier": tier}
    from app.skills import local

    k = local.continent_of(store, s.get("material") or "", tier, item["name"])
    if k:
        item["material"]["local"] = k  # still its tier's material in every recipe; also the continent's own
    return item


def _fits(sheet: dict[str, Any], name: str) -> bool:
    same = any(i["kind"] == "material" and i["name"] == name for i in sheet.get("inventory", []))
    return same or free_slots(sheet) > 0


def options(store: Any, sheet: dict[str, Any], hex_: list[int] | None) -> list[dict[str, Any]]:
    """What this hero can train here: one line per skill and tier on offer."""
    out = []
    for spot in spots_at(store, hex_):
        s = cat.skill(store, spot["skill"])
        level = level_of(sheet, s["id"])
        for tier in range(spot["tier"] + 1):
            need = cat.TIER_LEVEL[tier]
            out.append({
                "skill": s["id"],
                "skill_name": s["name"],
                "tier": tier,
                "label": f"{s['verb']} {cat.product(store, s, tier, hex_)}" if s.get("material") else f"{s['verb']} the {cat.product(store, s, tier).lower()}",
                "product": cat.product(store, s, tier, hex_),
                "need": need,
                "ok": level >= need,
                "why": "" if level >= need else f"Needs {s['name']} {need}",
                "seconds": cat.interval(tier),
                "xp": round(cat.TIER_XP[tier] * cat.pace(store)),
                "chance": round(cat.success_chance(level, tier), 2),
            })  # fmt: skip
    return out


def start(
    store: Any,
    sheet: dict[str, Any],
    hex_: list[int] | None,
    skill_id: str,
    tier: int,
    minutes: int,
    now: float | None = None,
    away: bool = False,
) -> dict[str, Any]:
    now = now or time.time()
    choice = next((o for o in options(store, sheet, hex_) if o["skill"] == skill_id and o["tier"] == tier), None)
    if not choice:
        raise SkillError("You can't do that here")
    if not choice["ok"]:
        raise SkillError(choice["why"])
    s = cat.skill(store, skill_id)
    if s["group"] == "gathering" and not _fits(sheet, choice["product"]):
        raise SkillError("Your pack is full. Bank or sell something first.")
    minutes = max(1, min(MAX_MINUTES, int(minutes)))
    sheet["training"] = {
        "skill": skill_id,
        "tier": tier,
        "label": choice["label"],
        "product": choice["product"],
        "hex": list(hex_ or []),
        "started": now,
        "until": now + minutes * 60,
        "next_at": now + cat.interval(tier),
        "made": 0,
        "tries": 0,
        "xp": 0,
        "gold": 0,
        "status": "active",
        "reason": "",
        "away": bool(away),
    }
    return sheet["training"]


def away_on(sheet: dict[str, Any]) -> bool:
    """Training that's carrying on while its player is away."""
    t = sheet.get("training") or {}
    return t.get("status") == "active" and bool(t.get("offline"))


def go_away(sheet: dict[str, Any], now: float) -> bool:
    """The player has left. Training they asked to keep going carries on at half speed for
    up to AWAY_HOURS; anything else stops. Returns whether it carries on."""
    t = sheet.get("training") or {}
    if t.get("status") != "active":
        return False
    if not t.get("away"):
        stop(sheet, "You stopped when you left.")
        return False
    if not t.get("offline"):
        t["offline"] = True
        t["left_at"] = now
        t["seen"] = now
        t["until"] = now + AWAY_HOURS * 3600
        t["next_at"] = max(t["next_at"], now)
    gap = now - float(t.get("seen") or now)
    if gap > OFF_GAP_S:  # the server was off: that time doesn't count
        t["next_at"] += gap
        t["until"] += gap
    t["seen"] = now
    return True


def come_back(sheet: dict[str, Any]) -> bool:
    """The player is back: training that went on while they were away stops, with its summary."""
    t = sheet.get("training") or {}
    if t.get("status") == "active" and t.get("offline"):
        return stop(sheet, "You're back: that's what you did while you were away.")
    return False


def _interval(t: dict[str, Any], tier: int) -> float:
    return cat.interval(tier) * (AWAY_SLOWER if t.get("offline") else 1)


def levels(sheet: dict[str, Any]) -> dict[str, int]:
    return {sid: level_of(sheet, sid) for sid in cat.SKILL_IDS}


def start_make(
    store: Any,
    sheet: dict[str, Any],
    hex_: list[int] | None,
    in_town: bool,
    recipe_id: str,
    count: int,
    now: float | None = None,
    away: bool = False,
) -> dict[str, Any]:
    """Make something from a recipe, ``count`` times (or until the materials run out)."""
    from app.skills import recipes as rcp

    now = now or time.time()
    choice = next((o for o in rcp.options(store, sheet, in_town, levels(sheet)) if o["recipe"] == recipe_id), None)
    if not choice:
        raise SkillError("You can't make that yet")
    if not choice["ok"]:
        raise SkillError(choice["why"])
    r = rcp.get(recipe_id, store)
    count = max(1, min(int(count), choice["can_make"], int(MAX_MINUTES * 60 // cat.interval(r["tier"]))))
    sheet["training"] = {
        "skill": r["skill"],
        "tier": r["tier"],
        "recipe": recipe_id,
        "label": choice["label"],
        "product": choice["product"],
        "hex": list(hex_ or []),
        "started": now,
        "until": now + MAX_MINUTES * 60,
        "count": count,
        "next_at": now + cat.interval(r["tier"]),
        "made": 0,
        "tries": 0,
        "lost": 0,
        "xp": 0,
        "gold": 0,
        "status": "active",
        "reason": "",
    }
    sheet["training"]["away"] = bool(away)
    return sheet["training"]


def _make_once(store: Any, sheet: dict[str, Any], t: dict[str, Any], rng: random.Random, events: list[dict[str, Any]]) -> None:
    """One try at a recipe. Cooking can burn the fish; other failures only cost the time."""
    from app.skills import recipes as rcp

    r = rcp.get(t["recipe"], store)
    if rcp.batches(sheet, r) < 1:
        stop(sheet, "You've run out of materials.")
        return
    xp_map = sheet.setdefault("skill_xp", {})
    before = cat.level_for(xp_map.get(r["skill"], 0))
    if rng.random() >= rcp.chance(before, r):
        if r["skill"] == "cooking":
            rcp.take_inputs(sheet, r)
            t["lost"] = t.get("lost", 0) + 1
        return
    out = rcp.make_output(store, r, sheet.get("name", ""))
    stacks = any(i["name"] == out["name"] and i["kind"] == out["kind"] for i in sheet.get("inventory", [])) and out["kind"] in ("material", "consumable", "gear")
    if not stacks:
        trial = {"inventory": copy.deepcopy(sheet.get("inventory", []))}
        rcp.take_inputs(trial, r)
        if free_slots(trial) < 1:
            stop(sheet, "Your pack is full.")
            return
    rcp.take_inputs(sheet, r)
    itm.add_item(sheet, out)
    t["made"] += 1
    gain = r["xp"] * cat.pace(store)
    xp_map[r["skill"]] = xp_map.get(r["skill"], 0) + gain
    t["xp"] += gain
    after = cat.level_for(xp_map[r["skill"]])
    if after > before:
        s = cat.skill(store, r["skill"])
        events.append({"type": "level", "skill": s["id"], "name": s["name"], "level": after})
    if t["made"] >= t["count"]:
        stop(sheet, "You finish what you set out to make.")


def stop(sheet: dict[str, Any], reason: str = "You stop.") -> bool:
    t = sheet.get("training")
    if not t or t.get("status") != "active":
        return False
    t["status"] = "stopped"
    t["reason"] = reason
    return True


def active(sheet: dict[str, Any]) -> bool:
    return (sheet.get("training") or {}).get("status") == "active"


def advance(store: Any, sheet: dict[str, Any], now: float | None = None, rng: random.Random | None = None) -> list[dict[str, Any]]:
    """Settle every try due up to ``now``. Returns what happened worth telling the player:
    level-ups, and why training stopped."""
    t = sheet.get("training")
    if not t or t.get("status") != "active":
        return []
    now = now or time.time()
    rng = rng or random.Random()
    s = cat.skill(store, t["skill"])
    tier = int(t["tier"])
    pace = cat.pace(store)
    events: list[dict[str, Any]] = []
    xp_map = sheet.setdefault("skill_xp", {})
    while t["status"] == "active" and t["next_at"] <= min(now, t["until"]):
        t["tries"] += 1
        if t.get("recipe"):
            _make_once(store, sheet, t, rng, events)
            t["next_at"] += _interval(t, tier)
            continue
        before = cat.level_for(xp_map.get(s["id"], 0))
        if rng.random() < INTERRUPT_ODDS:
            stop(sheet, "Something stirs nearby, and you stop to look.")
            break
        if rng.random() < cat.success_chance(before, tier):
            if s["group"] == "gathering":
                if not _fits(sheet, t["product"]):
                    stop(sheet, "Your pack is full.")
                    break
                itm.add_item(sheet, material_item(store, s, tier, name=t.get("product")))
                t["made"] += 1
            elif s["id"] == "thieving":
                coins = rng.randint(1, 3) * cat.TIER_PRICE[tier]
                sheet["gold"] = int(sheet.get("gold", 0)) + coins
                t["gold"] += coins
                t["made"] += 1
            else:
                t["made"] += 1
            gain = cat.TIER_XP[tier] * pace
            xp_map[s["id"]] = xp_map.get(s["id"], 0) + gain
            t["xp"] += gain
            after = cat.level_for(xp_map[s["id"]])
            if after > before:
                events.append({"type": "level", "skill": s["id"], "name": s["name"], "level": after})
        elif s["id"] == "herbalism" and t.get("hex"):
            from app.worldgen import nature

            stung = nature.hazard(store, sheet, t["hex"], tier, rng.random())
            if stung:
                stop(sheet, f"The {stung} stings your hands (-1 to checks until a short rest).")
                events.append({"type": "stung", "skill": s["id"], "plant": stung})
                break
        elif s["id"] == "thieving" and rng.random() < CAUGHT_ODDS:
            stop(sheet, "A hand closes on your wrist: you're caught, and the town won't forget it.")
            events.append({"type": "caught", "skill": s["id"]})
            break
        t["next_at"] += _interval(t, tier)
    if t["status"] == "active" and t["next_at"] > t["until"]:
        stop(sheet, "You finish what you set out to do.")
    if t["status"] == "stopped":
        events.append({"type": "stopped", "reason": t["reason"], "made": t["made"], "xp": round(t["xp"])})
    return events


def summary(store: Any, sheet: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"id": s["id"], "name": s["name"], "group": s["group"], "text": s["text"],
         "trainable": True, **cat.progress(xp_of(sheet, s["id"]))}
        for s in cat.skills(store)
    ]  # fmt: skip


def total_level(sheet: dict[str, Any]) -> int:
    return sum(level_of(sheet, sid) for sid in cat.SKILL_IDS)


def agility_factor(level: int) -> float:
    """Rough country costs less to cross as Agility grows: up to 30% less at 99."""
    return 1.0 - 0.3 * (max(1, level) - 1) / (cat.MAX_LEVEL - 1)
