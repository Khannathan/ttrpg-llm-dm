"""A balance simulator: heroes of each role and level fight typical encounters, run by the
same code the game uses, with the hero played by the companion AI."""

from __future__ import annotations

import copy
import random
from typing import Any

from app.play import combat as cmb
from app.rules import abilities as abl
from app.rules import leveling as lvl
from app.rules.character import CharacterChoices, build_sheet
from app.rules.dice import Dice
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


def hero(role: str, level: int, ruleset: str = "5e_like") -> dict[str, Any]:
    """A hero at the start of rank ``level`` (1-10, the old ten levels the balance windows
    were set for): rank 3 is hero level 11, with exactly that rank's numbers."""
    level = lvl.lv.first_level(level)
    key = KEY[role]
    klass_data = apply_class_template(
        {"role": role, "key_ability": key, "features": []}
    )
    prog = abl.default_progression(role)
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
    sheet.update(id="pc:sim", name="Sim", inventory=[])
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


def win_rate(
    role: str,
    level: int,
    fights: int = 200,
    seed: int = 1,
    difficulty: str = "normal",
    encounters: list[list[dict[str, Any]]] = ENCOUNTERS,
    pool_left: float = 1.0,
) -> float:
    """How often a lone hero of this role and level wins, played by the companion AI.
    ``pool_left`` starts them with that share of their technique pool (0 = spent earlier)."""
    rng = random.Random(seed)
    sheet = hero(role, level)
    pool = sheet["resources"].get("pool")
    if pool:
        pool["points"] = int(pool["max"] * pool_left)
    wins = 0
    for i in range(fights):
        dice = Dice(random.Random(rng.random()))
        f = cmb.start_combat(
            dice,
            copy.deepcopy(sheet),
            encounters[i % len(encounters)],
            difficulty=difficulty,
        )
        f.get("pc").controlled = "ai"
        f.get("pc").potions = 0  # the baseline: a hero who doesn't reach for potions
        cmb.advance_to_player(dice, f)
        wins += f.status == "victory"
    return wins / fights
