"""Armies and war (first version).

A hero's army is their manpower on the "army" job (Manpower and armies add-on). Its
strength (``strength``) counts each soldier (mercenaries count more), plus commanders:
the hero, named leaders and companions each add a share, and the hero's level adds to it.

Armies:

* defend the hero's villages and cities from raids (``guilds.defence`` counts them);
* take on **guild war quests**: a fight against a rival war band for the guild's renown
  and gold (``war_quest``);
* go to **war with a faction** for the region the party stands in (``attack_region``):
  code fights the battle from the army's strength against the region's garrison (its
  ruler's power and towns, and how dangerous the land is). Both sides lose soldiers; a
  win hands every standing town in the region to the hero's banner (their guild, or a
  banner of their own), which changes the region's ruler on the lands overlay. The
  defeated faction never forgets.

The DM writes a short report of each battle; if it can't, the game writes one.
"""

from __future__ import annotations

import random
from typing import Any

from pydantic import BaseModel, Field

SOLDIER = 1.0
MERC = 1.5
COMMANDER = 0.05  # share of strength each commander adds
HERO_LEVEL = 2  # strength per hero level
GARRISON_POWER = 5  # per faction power point, per town weight
GARRISON_DANGER = 10  # per danger level of the region
WAR_COOLDOWN = 1  # game days between battles
LOSER_LOSS = (0.2, 0.4)
WINNER_LOSS = (0.05, 0.15)
ANGER = -3  # the DM's reputation scale (-3 outraged): a faction you attack
WAR_BAND = (20, 60)  # a guild war quest's foe strength, times the guild's size


class WarReport(BaseModel):
    report: str = Field(..., max_length=700, description="Two or three sentences: how the battle went")


class ArmyError(ValueError):
    pass


def soldiers(sheet: dict[str, Any]) -> int:
    return int((((sheet.get("manpower") or {}).get("jobs") or {}).get("army", 0)))


def commanders(sheet: dict[str, Any], companions: int = 0) -> int:
    return 1 + len((sheet.get("manpower") or {}).get("leaders") or []) + companions


def strength(sheet: dict[str, Any], companions: int = 0) -> int:
    m = sheet.get("manpower") or {}
    n = soldiers(sheet)
    if not n:
        return 0
    people, mercs = int(m.get("people", 0)), int(m.get("mercs", 0))
    merc_share = mercs / max(1, people + mercs)
    per = SOLDIER * (1 - merc_share) + MERC * merc_share
    return round(n * per * (1 + COMMANDER * commanders(sheet, companions)) + HERO_LEVEL * int(sheet.get("level", 1)))


def garrison(store: Any, region_id: str) -> dict[str, Any]:
    """Who holds the region and how strongly."""
    from app.play import lands
    from app.play import world as wld

    ruler = lands.ruler_of(store, region_id)
    w = wld.state(store)
    region = store.get_entity(region_id) or {"data": {}}
    power = int((w["factions"].get(ruler["id"]) or {}).get("power", 5)) if ruler else 0
    weight = 0
    for t in store.list_entities("settlement"):
        tw = w["towns"].get(t["id"]) or {}
        if t["data"].get("region_id") == region_id and tw.get("status", "standing") != "ruined" and ruler and tw.get("controller") == ruler["id"]:
            weight += lands.TOWN_WEIGHT.get(t["data"].get("kind", "village"), 1)
    danger = int(region["data"].get("danger_level", 2))
    return {
        "ruler": ruler,
        "strength": GARRISON_POWER * power * max(1, weight) + GARRISON_DANGER * danger,
        "towns": weight,
    }


def battle(rng: random.Random, attack: int, defend: int) -> dict[str, Any]:
    a = attack * rng.uniform(0.8, 1.2)
    d = defend * rng.uniform(0.8, 1.2)
    won = a > d
    return {
        "won": won,
        "attack": round(a),
        "defend": round(d),
        "loss": rng.uniform(*(WINNER_LOSS if won else LOSER_LOSS)),
    }


def lose_soldiers(sheet: dict[str, Any], share: float) -> int:
    """Soldiers fall: from the people first, mercenaries after."""
    m = sheet.get("manpower") or {}
    n = soldiers(sheet)
    dead = min(n, max(1, round(n * share))) if n else 0
    m["jobs"]["army"] = n - dead
    from_people = min(dead, int(m.get("people", 0)))
    m["people"] = int(m.get("people", 0)) - from_people
    m["mercs"] = max(0, int(m.get("mercs", 0)) - (dead - from_people))
    return dead


def banner(store: Any, sheet: dict[str, Any]) -> dict[str, Any]:
    """The faction that holds land in the hero's name: their guild's, or their own banner."""
    from app.play import guilds

    g = guilds.of_hero(store, sheet["id"])
    key = g["id"] if g else sheet["id"]
    found = next((f for f in store.list_entities("faction") if f["data"].get("player_banner") == key), None)
    if found:
        return found
    name = g["name"] if g else f"Banner of {sheet['name']}"
    fid = store.put_entity(
        "faction",
        name,
        {
            "kind": "guild" if g else "company",
            "description": f"The lands held by {name}.",
            "alignment": sheet.get("alignment", "neutral"),
            "player_banner": key,
            "goals": ["hold what was won"],
        },
    )
    store.add_lore(name, "faction", f"{name} holds land won by force of arms.", entity_id=fid, tags=["faction", "player"])
    return store.get_entity(fid)


def take_region(store: Any, region_id: str, faction_id: str) -> int:
    """Every standing town in the region goes over to the conqueror. Returns how many."""
    from app.play import world as wld

    w = wld.state(store)
    if faction_id not in w["factions"]:
        w["factions"][faction_id] = {"power": 5, "relations": {}}
    n = 0
    for t in store.list_entities("settlement"):
        tw = w["towns"].get(t["id"])
        if t["data"].get("region_id") == region_id and tw and tw.get("status", "standing") != "ruined":
            tw["controller"] = faction_id
            n += 1
    wld._save(store, w)
    return n


def fallback_report(where: str, foe: str, result: dict[str, Any], dead: int) -> str:
    if result["won"]:
        return f"Your army met {foe} at {where} and carried the field, losing {dead} soldiers."
    return f"Your army broke against {foe} at {where}. {dead} soldiers did not come back."


async def report(llm: Any, store: Any, where: str, foe: str, result: dict[str, Any], dead: int, took: bool) -> str:
    import logging

    from app.play.dm import system_prompt

    messages = [
        {"role": "system", "content": system_prompt(store)},
        {
            "role": "user",
            "content": (
                f"Write a short battle report (two or three sentences, past tense) for the player.\n"
                f"WHERE: {where}. AGAINST: {foe}. RESULT: the player's army "
                f"{'won' if result['won'] else 'lost'} (strength {result['attack']} against {result['defend']}). "
                f"The player lost {dead} soldiers."
                + (" The region now answers to the player's banner." if took else "")
            ),
        },
    ]
    try:
        out = await llm.generate_json("dm", WarReport, messages)
        return out.report.strip() or fallback_report(where, foe, result, dead)
    except Exception:  # noqa: BLE001  (any failure: the game writes it)
        logging.getLogger(__name__).warning("The DM couldn't write the battle report", exc_info=True)
        return fallback_report(where, foe, result, dead)
