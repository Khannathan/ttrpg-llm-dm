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
