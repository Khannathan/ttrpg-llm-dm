"""Test heroes of each role and level, and the typical encounters the card balance
simulator (tests/card_balance.py) runs them through."""

from __future__ import annotations

from typing import Any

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
