"""Simulated card fights, for balance: heroes of each role at the start of a rank, the
typical encounters, and ``fights`` (win rate, rounds, HP left) played by the game's own
card policy. The tests' balance guard rails use it, and so does the free rein checker,
which runs it with a world's rulebook active against the code's fun targets (``TARGETS``).
"""

from __future__ import annotations

import copy
import random
from typing import Any

from app.play.cards import decks
from app.play.cards import engine as eng
from app.rules import abilities as abl
from app.rules import leveling as lvl
from app.rules.character import CharacterChoices, build_sheet
from app.rules.items import starting_kit
from app.rules.templates import apply_class_template

KEY = {
    "martial": "STR",
    "skirmisher": "DEX",
    "caster": "INT",
    "support": "WIS",
    "hybrid": "STR",
}
ORDER = ["STR", "DEX", "CON", "INT", "WIS", "CHA"]


def hero(
    role: str, level: int, ruleset: str = "5e_like", numbers: dict[str, Any] | None = None,
    progression: list[dict[str, Any]] | None = None, gimmick: str = "none",
) -> dict[str, Any]:
    """A hero at the start of rank ``level`` (1-10, the old ten levels the balance windows
    were set for): rank 3 is hero level 11, with exactly that rank's numbers.
    ``numbers``: a free rein class's own (hit_die, saving_throws, primary_abilities,
    armor_training, pool_scale) in place of its role's template."""
    level = lvl.lv.first_level(level)
    key = KEY[role]
    klass_data = apply_class_template(
        {"role": role, "key_ability": key, "features": [], **(numbers or {})}
    )
    prog = progression or abl.default_progression(role)
    klass = {
        "id": "class:x",
        "name": role.title(),
        "data": {**klass_data, "abilities": prog},
    }
    race = {
        "id": "race:x",
        "name": "Human",
        "data": {
            "ability_bonuses": [
                {"ability": key, "bonus": 2},
                {"ability": "CON", "bonus": 1},
            ],
            "speed": 30,
        },
    }
    prefs = [key, "CON"] + [
        a for a in ("DEX", "WIS", "STR", "INT", "CHA") if a not in (key, "CON")
    ]
    scores = dict(zip(prefs, [15, 14, 13, 12, 10, 8]))
    choices = CharacterChoices(
        name="Sim",
        race_id="race:x",
        class_id="class:x",
        alignment="true neutral",
        method="standard_array",
        base_scores={a: scores[a] for a in ORDER},
        skills=["Athletics", "Perception", "Stealth"],
    )
    sheet = build_sheet(choices, race, klass, ruleset)
    sheet.update(id="pc:sim", name="Sim", inventory=[], gimmick=gimmick)  # "none": plain cards
    starting_kit(sheet)
    abl.refresh_powers(sheet, prog, ruleset, rest=True)
    if level > 1:
        sheet["xp"] = lvl.XP_TABLE[level - 1]
        lvl.auto_level(sheet, klass, level)
    sheet["hp"] = sheet["max_hp"]
    abl.refresh_powers(sheet, prog, ruleset, rest=True)
    return sheet


ENCOUNTERS = [
    [{"name": "Bandit", "threat": "standard", "count": 3, "attack_name": "a club"},
     {"name": "Archer", "threat": "standard", "count": 2, "attack_name": "a bow", "ranged": True}],
    [{"name": "Wolf", "threat": "minion", "count": 6, "attack_name": "a bite"}],
    [{"name": "Ogre", "threat": "elite", "count": 1, "attack_name": "a great club"},
     {"name": "Goblin", "threat": "minion", "count": 3, "attack_name": "a spear"}],
    [{"name": "Wyrm", "threat": "boss", "count": 1, "attack_name": "fire breath"}],
]  # fmt: skip


ORDINARY = ENCOUNTERS[:3]
BOSS = ENCOUNTERS[3:]


def fights(
    role: str,
    level: int,
    n: int = 100,
    seed: int = 1,
    difficulty: str = "normal",
    encounters: list[list[dict[str, Any]]] | None = None,
    pool_left: float = 1.0,
    party: int = 1,
    numbers: dict[str, Any] | None = None,
    progression: list[dict[str, Any]] | None = None,
    gimmick: str = "none",
    growth: dict[str, Any] | None = None,
    twist: str = "",
    cards: list[dict[str, Any]] | None = None,
) -> dict[str, float]:
    """Win rate, average rounds and average share of HP left after a win (``gimmick``: the
    hero's class gimmick, ``growth`` what it has built up)."""
    encounters = encounters or ENCOUNTERS
    rng = random.Random(seed)
    sheet = hero(role, level, numbers=numbers, progression=progression, gimmick=gimmick)
    if growth:
        sheet["gimmick_growth"] = {gimmick: growth}
    if twist:  # a subclass that twists the gimmick this way
        sheet["subclass"] = {"id": "subclass:sim", "name": "Sim path", "twists": {gimmick: twist}}
    if cards:  # a free rein class pool's drafts, made at this hero's level and put in the deck
        from app.play.cards import forge, rewards

        for i, d in enumerate(cards):
            rewards.add_card(sheet, forge.compose(d, sheet, d.get("rarity") or "common", key=f"pool:{i}"), "sim")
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



# ---- the code's fun targets, for the free rein checker ------------------------------------

ROLES = ("martial", "skirmisher", "caster", "support", "hybrid")
TARGETS = {
    "ordinary_win": 0.85,  # ordinary fights are usually won...
    "rounds": (2.0, 8.0),  # ...in a handful of rounds...
    "hp_left": 0.95,  # ...and they cost something
    "boss_win": (0.1, 0.97),  # a lone boss is dangerous but beatable
}
RANKS = (1, 5, 10)


def judge(book: dict[str, Any] | None, n: int = 16) -> dict[str, Any]:
    """Run every role through ordinary fights at ranks 1, 5 and 10 and a lone boss at rank
    5 with this rulebook active, and say what misses the targets."""
    from app.rules import rulebook

    failures: list[str] = []
    results: dict[str, Any] = {}
    with rulebook.use(book):
        for role in ROLES:
            for rank in RANKS:
                r = fights(role, rank, n=n, encounters=ORDINARY)
                results[f"{role}@{rank}"] = {k: round(v, 2) for k, v in r.items()}
                if r["win"] < TARGETS["ordinary_win"]:
                    failures.append(f"{role} at rank {rank} wins only {r['win']:.0%} of ordinary fights (want {TARGETS['ordinary_win']:.0%}+)")
                lo, hi = TARGETS["rounds"]
                if not lo <= r["rounds"] <= hi:
                    failures.append(f"{role} at rank {rank}: ordinary fights last {r['rounds']:.1f} rounds (want {lo:g}-{hi:g})")
                if r["win"] and r["hp_left"] > TARGETS["hp_left"]:
                    failures.append(f"{role} at rank {rank} ends ordinary fights almost unhurt ({r['hp_left']:.0%} HP left)")
            b = fights(role, 5, n=n, encounters=BOSS)
            results[f"{role}@boss"] = {k: round(v, 2) for k, v in b.items()}
            lo, hi = TARGETS["boss_win"]
            if not lo <= b["win"] <= hi:
                failures.append(f"{role} at rank 5 beats a lone boss {b['win']:.0%} of the time (want {lo:.0%}-{hi:.0%})")
    return {"ok": not failures, "failures": failures, "results": results}
