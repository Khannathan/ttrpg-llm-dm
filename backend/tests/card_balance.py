"""The balance simulator for card fights: heroes of each role and level, with the deck their
sheet gives them, fight typical encounters played by the game's own card policy."""

from __future__ import annotations

import copy
import random
from typing import Any

from app.play.cards import decks
from app.play.cards import engine as eng
from app.rules.sim import ENCOUNTERS, fights, hero  # noqa: F401


def geared(sheet: dict[str, Any], rarity: str) -> dict[str, Any]:
    """The same hero with their weapon, armor and shield swapped for ones of this rarity."""
    from app.rules import items as itm

    s = copy.deepcopy(sheet)
    for i in list(s["inventory"]):
        if i.get("equipped") and i["kind"] in ("weapon", "armor", "shield"):
            new = itm.make_item(i["base"], rarity=rarity, level=int(s["level"]))
            s["inventory"].remove(i)
            itm.add_item(s, new)
            itm.equip(s, new["id"])
    return s


def grind_run(sheet: dict[str, Any], level: int, fights_max: int = 40, seed: int = 1) -> tuple[int, str]:
    """A lone hero grinding a spot of ``level``: HP, slots and pool carry from fight to fight,
    every fifth fight is tougher (the spot's boss) and is followed by the well (a short rest).
    Returns the fights won and why the run ended: "low" (under a quarter of HP, where an
    offline run stops), "lost" or "all"."""
    from app.play import grind as grd
    from app.rules import abilities as abl
    from tests.balance import ORDINARY

    rng = random.Random(seed)
    s = copy.deepcopy(sheet)
    for i in range(fights_max):
        if s["hp"] < 0.25 * s["max_hp"]:
            return i, "low"
        boss = (i + 1) % grd.BOSS_EVERY == 0
        enc = ENCOUNTERS[2] if boss else ORDINARY[i % len(ORDINARY)]
        h = decks.fighter(s, uid="pc1", controlled="ai")
        h["character_id"] = s["id"]
        b = eng.start_battle(random.Random(rng.random()), [h], enc, foe_level=level, foe_hp=grd.reference_hp(level))
        s["hp"] = max(0, round(h["hp"] / decks.card_factor(s)))
        if h.get("resources"):
            s["resources"] = h["resources"]
        if b["status"] != "victory":
            return i, "lost"
        if boss:
            con = s["abilities"]["CON"]["mod"]
            roll = rng.randint(1, int(s.get("hit_die") or 8))
            s["hp"] = min(s["max_hp"], s["hp"] + max(1, roll + con) * 4)  # HP on the card scale
            abl.short_rest(s.setdefault("resources", {}))
    return fights_max, "all"


def run_sheet(sheet: dict[str, Any], encounters: list[list[dict[str, Any]]], n: int = 40, seed: int = 1) -> float:
    """Win rate of this exact sheet (played by the AI) over the encounters."""
    rng = random.Random(seed)
    wins = 0
    for i in range(n):
        h = decks.fighter(copy.deepcopy(sheet), uid="pc1", controlled="ai")
        b = eng.start_battle(random.Random(rng.random()), [h], encounters[i % len(encounters)])
        wins += b["status"] == "victory"
    return wins / n
