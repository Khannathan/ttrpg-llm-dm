"""The balance simulator for card fights: heroes of each role and level, with the deck their
sheet gives them, fight typical encounters played by the game's own card policy."""

from __future__ import annotations

import copy
import random
from typing import Any

from app.play.cards import decks
from app.play.cards import engine as eng
from tests.balance import ENCOUNTERS, hero


def fights(
    role: str,
    level: int,
    n: int = 100,
    seed: int = 1,
    difficulty: str = "normal",
    encounters: list[list[dict[str, Any]]] = ENCOUNTERS,
    pool_left: float = 1.0,
    party: int = 1,
) -> dict[str, float]:
    """Win rate, average rounds and average share of HP left after a win."""
    rng = random.Random(seed)
    sheet = hero(role, level)
    res = sheet["resources"]
    if res.get("pool"):
        res["pool"]["points"] = int(res["pool"]["max"] * pool_left)
    if pool_left < 1:
        for t in res.get("slots", {}):
            res["slots"][t] = int(res["slots"][t] * pool_left)
    wins = rounds = left = 0.0
    for i in range(n):
        heroes = [
            decks.fighter(copy.deepcopy(sheet), uid=f"pc{k + 1}", controlled="ai")
            for k in range(party)
        ]
        b = eng.start_battle(
            random.Random(rng.random()),
            heroes,
            encounters[i % len(encounters)],
            difficulty=difficulty,
        )
        won = b["status"] == "victory"
        wins += won
        rounds += b["round"]
        if won:
            left += sum(h["hp"] for h in heroes) / sum(h["max_hp"] for h in heroes)
    return {"win": wins / n, "rounds": rounds / n, "hp_left": left / max(1, wins)}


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
