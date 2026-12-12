"""Characters: ability scores, the three ways to set them, and derived stats.

The numbers here are the game's, not the model's. A character sheet is computed from
the player's choices plus the world's generated race and class, so a model can't hand
out a +5 bonus or 40 hit points at level 1.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.domain import Ability, Alignment

ABILITIES = [a.value for a in Ability]

STANDARD_ARRAY = [15, 14, 13, 12, 10, 8]
POINT_BUY_BUDGET = 27
POINT_BUY_COST = {8: 0, 9: 1, 10: 2, 11: 3, 12: 4, 13: 5, 14: 7, 15: 9}

SKILLS: dict[str, str] = {
    "Acrobatics": "DEX", "Animal Handling": "WIS", "Arcana": "INT", "Athletics": "STR",
    "Deception": "CHA", "History": "INT", "Insight": "WIS", "Intimidation": "CHA",
    "Investigation": "INT", "Medicine": "WIS", "Nature": "INT", "Perception": "WIS",
    "Performance": "CHA", "Persuasion": "CHA", "Religion": "INT", "Sleight of Hand": "DEX",
    "Stealth": "DEX", "Survival": "WIS",
}  # fmt: skip
SKILL_CHOICES = 3  # skills a level 1 character is trained in
PROFICIENCY_BONUS_L1 = 2
STARTING_GOLD = {"5e_like": 15}

Method = Literal["standard_array", "point_buy", "roll"]


def modifier(score: int) -> int:
    return (score - 10) // 2


# Hit points are counted four times finer than the d20 hit die (a card's blow is a tenth of
# a hero's HP). Heroes are made on this scale; every hit-die gain or heal is multiplied by it.
CARD_HP_SCALE = 4


def hp_scale(sheet: dict[str, Any]) -> int:
    """CARD_HP_SCALE for every sheet in play (1 only on sheets from before card fights)."""
    return max(1, int(sheet.get("hp_scale") or 1))


def set_hp_scale(sheet: dict[str, Any], scale: int) -> bool:
    """Move a sheet to another HP scale, keeping the same share of health. Returns True if
    anything changed. Safe to call twice."""
    old = hp_scale(sheet)
    if old == scale:
        return False
    sheet["max_hp"] = max(1, round(int(sheet["max_hp"]) * scale / old))
    hp = int(sheet.get("hp", 0))
    sheet["hp"] = 0 if hp <= 0 else max(1, min(sheet["max_hp"], round(hp * scale / old)))
    sheet["hp_scale"] = scale
    return True


class CharacterChoices(BaseModel):
    """Everything the player picks in the creator."""

    name: str = Field(min_length=1, max_length=60)
    pronouns: str = Field("", max_length=30)
    race_id: str
    class_id: str
    alignment: Alignment
    method: Method
    base_scores: dict[str, int] = Field(description="Ability -> score before racial bonuses")
    roll_id: str | None = Field(None, description="Which server roll the scores came from (method=roll)")
    skills: list[str] = Field(min_length=SKILL_CHOICES, max_length=SKILL_CHOICES)
    appearance: str = Field("", max_length=1000)
    personality: str = Field("", max_length=1000)
    backstory: str = Field("", max_length=6000)
    gimmick: str | None = Field(None, max_length=30, description="A deck gimmick id, 'none', or empty for the class's own")

    @field_validator("base_scores")
    @classmethod
    def six_scores(cls, v: dict[str, int]) -> dict[str, int]:
        if sorted(v) != sorted(ABILITIES):
            raise ValueError(f"Give exactly one score for each of {', '.join(ABILITIES)}")
        return v

    @field_validator("skills")
    @classmethod
    def known_skills(cls, v: list[str]) -> list[str]:
        unknown = [s for s in v if s not in SKILLS]
        if unknown:
            raise ValueError(f"Unknown skills: {', '.join(unknown)}")
        if len(set(v)) != len(v):
            raise ValueError("Pick different skills")
        return v


def check_scores(method: Method, scores: dict[str, int], rolled: list[int] | None = None) -> None:
    """Raise ValueError if the scores aren't legal for the method."""
    values = sorted(scores.values(), reverse=True)
    if method == "standard_array":
        if values != STANDARD_ARRAY:
            raise ValueError(f"Standard array must use exactly {STANDARD_ARRAY}")
    elif method == "point_buy":
        if any(s not in POINT_BUY_COST for s in values):
            raise ValueError("Point buy scores must be between 8 and 15")
        spent = sum(POINT_BUY_COST[s] for s in values)
        if spent > POINT_BUY_BUDGET:
            raise ValueError(f"That costs {spent} points; you have {POINT_BUY_BUDGET}")
    elif method == "roll":
        if rolled is None or sorted(rolled, reverse=True) != values:
            raise ValueError("Rolled scores must match the dice the game rolled")


def _gimmick_ok(gid: str | None) -> bool:
    from app.play.cards import gimmicks as gm

    return gid == "none" or gm.get(gid) is not None


def build_sheet(choices: CharacterChoices, race: dict[str, Any], klass: dict[str, Any], ruleset: str) -> dict[str, Any]:
    """Compute the level 1 character sheet from choices + the world's race and class."""
    bonuses: dict[str, int] = {}
    for b in race["data"].get("ability_bonuses", []):
        bonuses[b["ability"]] = bonuses.get(b["ability"], 0) + int(b["bonus"])
    scores = {a: max(1, min(20, choices.base_scores[a] + bonuses.get(a, 0))) for a in ABILITIES}
    mods = {a: modifier(s) for a, s in scores.items()}
    hit_die = int(klass["data"]["hit_die"])
    saves = list(dict.fromkeys(klass["data"].get("saving_throws", [])))
    prof = PROFICIENCY_BONUS_L1
    max_hp = max(1, hit_die + mods["CON"]) * CARD_HP_SCALE  # on the card scale from the start
    return {
        "level": 1,
        "xp": 0,
        "ruleset": ruleset,
        "race": {"id": race["id"], "name": race["name"]},
        "class": {"id": klass["id"], "name": klass["name"],
                  **{k: klass["data"][k] for k in ("gimmick", "gimmick_word", "gimmick_lanes", "card_names") if klass["data"].get(k)}},
        **({"gimmick": choices.gimmick} if _gimmick_ok(choices.gimmick) else {}),
        "class_role": klass["data"].get("role", "martial"),
        "pool_name": klass["data"].get("resource_name") or "",
        "pool_scale": float(klass["data"].get("pool_scale") or 1.0),  # free rein: the class's own pool size
        "primary_abilities": list(klass["data"].get("primary_abilities", [])),
        "abilities": {
            a: {"base": choices.base_scores[a], "bonus": bonuses.get(a, 0), "score": scores[a], "mod": mods[a]}
            for a in ABILITIES
        },
        "proficiency_bonus": prof,
        "hit_die": hit_die,
        "max_hp": max_hp,
        "hp": max_hp,
        "hp_scale": CARD_HP_SCALE,
        "temp_hp": 0,
        "armor_class": 10 + mods["DEX"],  # unarmored; armor arrives with items
        "initiative": mods["DEX"],
        "speed": int(race["data"].get("speed", 30)),
        "size": race["data"].get("size", "medium"),
        "saving_throws": {a: mods[a] + (prof if a in saves else 0) for a in ABILITIES},
        "save_proficiencies": saves,
        "skills": {
            s: mods[ab] + (prof if s in choices.skills else 0) for s, ab in SKILLS.items()
        },
        "skill_proficiencies": choices.skills,
        "passive_perception": 10 + mods["WIS"] + (prof if "Perception" in choices.skills else 0),
        "armor_training": klass["data"].get("armor_training", "none"),
        "features": [
            {"name": t["name"], "description": t["description"], "source": race["name"]}
            for t in race["data"].get("traits", [])
        ]
        + [
            {"name": f["name"], "description": f["description"], "source": klass["name"]}
            for f in klass["data"].get("features", [])[:1]  # level 1 feature; more as you level
        ],
        "gold": STARTING_GOLD.get(ruleset, 15),
        "conditions": [],
    }
