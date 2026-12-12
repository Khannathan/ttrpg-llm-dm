"""Leveling up: the XP table, hit points, proficiency, ability increases and new features.

All of it is code. A level-up never asks the model for anything, so it is instant and
the numbers can't drift. Levels run 1-100; classes are written for ten *ranks* of five
levels each (see ``rules.levels``), and every level brings something (``rules.growth``).
"""

from __future__ import annotations

import random
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.rules import abilities as abl
from app.rules import growth
from app.rules import levels as lv
from app.rules.character import ABILITIES, SKILLS, hp_scale, modifier
from app.rules.dice import Dice
from app.rules.items import recompute

MAX_LEVEL = lv.MAX_LEVEL
# XP needed to reach each level (index 0 is level 1).
XP_TABLE = lv.XP_TABLE
ASI_LEVELS = (lv.first_level(4), lv.first_level(8))  # +2 to one ability or +1 to two
SCORE_CAP = 20


def proficiency_for(level: int) -> int:
    return 2 + (lv.rank(level) - 1) // 4


def level_for_xp(xp: int) -> int:
    level = 1
    for i, need in enumerate(XP_TABLE):
        if xp >= need:
            level = i + 1
    return min(level, MAX_LEVEL)


def feature_level(index: int) -> int:
    """The class's generated features arrive one per rank: the first at level 1, the next at 6..."""
    return lv.first_level(index + 1)


def _hp_gain(die: int, con: int, level: int) -> int:
    """Average hit points the level-up to ``level`` adds: a fifth of a rank's (die/2+1+CON)."""
    return lv.share_of_rank(max(1, die // 2 + 1 + con), level)


def status(sheet: dict[str, Any]) -> dict[str, Any]:
    """XP progress and whether a level-up is waiting."""
    level = int(sheet.get("level", 1))
    xp = int(sheet.get("xp", 0))
    earned = level_for_xp(xp)
    return {
        "level": level,
        "xp": xp,
        "xp_this": XP_TABLE[min(level, MAX_LEVEL) - 1],
        "xp_next": XP_TABLE[level] if level < MAX_LEVEL else None,
        "pending": max(0, earned - level),
        "max_level": MAX_LEVEL,
    }


class LevelUpChoice(BaseModel):
    """What the player picks on the level-up screen."""

    hp: Literal["average", "roll"] = "average"
    increases: dict[str, int] = Field(
        default_factory=dict,
        description="At levels 16 and 36: +2 to one ability or +1 to two",
    )
    knack: str | None = Field(None, description="On a knack level (3, 8, 13 ...): the knack to take; empty = a sensible pick")

    @field_validator("increases")
    @classmethod
    def legal(cls, v: dict[str, int]) -> dict[str, int]:
        v = {a: n for a, n in v.items() if n}
        if any(a not in ABILITIES for a in v):
            raise ValueError("Unknown ability")
        if v and (sum(v.values()) != 2 or any(n not in (1, 2) for n in v.values())):
            raise ValueError("Add +2 to one ability or +1 to two")
        return v


class LevelUpError(ValueError):
    pass


def preview(sheet: dict[str, Any], klass: dict[str, Any]) -> dict[str, Any]:
    """What the next level brings, before the player commits."""
    level = int(sheet.get("level", 1)) + 1
    con = sheet["abilities"]["CON"]["mod"]
    die = int(sheet.get("hit_die", 8))
    k = hp_scale(sheet)
    return {
        "level": level,
        "hit_die": die,
        "hp_average": _hp_gain(die, con, level) * k,
        "hp_roll_range": [lv.share_of_rank(max(1, 1 + con), level) * k, lv.share_of_rank(max(1, die + con), level) * k],
        "proficiency_bonus": proficiency_for(level),
        "increase": level in ASI_LEVELS,
        "features": new_features(sheet, klass, level),
        "powers": [
            {"name": p["name"], "description": p["description"], "kind": p["kind"]}
            for p in klass.get("data", {}).get("abilities") or []
            if lv.first_level(int(p["level"])) == level
        ],
        "resources": _resource_gain(sheet, level),
        "step": growth.step(level, {**sheet, "level": level}),
        "knacks": growth.knack_list(sheet) if growth.kind(level) == "knack" else [],
    }


def _resource_gain(sheet: dict[str, Any], level: int) -> str:
    """What the next level adds to Focus, in words ('' if nothing)."""
    now = abl.resources_for(sheet)
    after = abl.resources_for({**sheet, "level": level})
    gain = after["focus"]["max"] - now["focus"]["max"]
    return f"+{gain} Focus" if gain else ""


def new_features(sheet: dict[str, Any], klass: dict[str, Any], level: int) -> list[dict[str, str]]:
    have = {f["name"] for f in sheet.get("features", [])}
    out = []
    for i, f in enumerate(klass.get("data", {}).get("features", [])):
        if feature_level(i) == level and f["name"] not in have:
            out.append({"name": f["name"], "description": f["description"], "source": klass["name"]})
    return out


def refresh(sheet: dict[str, Any]) -> None:
    """Recompute everything derived from scores, level and gear."""
    prof = proficiency_for(int(sheet.get("level", 1)))
    sheet["proficiency_bonus"] = prof
    for v in sheet["abilities"].values():
        v["mod"] = modifier(v["score"])
    mods = {a: sheet["abilities"][a]["mod"] for a in ABILITIES}
    saves = sheet.get("save_proficiencies", [])
    sheet["saving_throws"] = {a: mods[a] + (prof if a in saves else 0) for a in ABILITIES}
    trained = sheet.get("skill_proficiencies", [])
    sheet["skills"] = {s: mods[ab] + (prof if s in trained else 0) for s, ab in SKILLS.items()}
    sheet["passive_perception"] = 10 + mods["WIS"] + (prof if "Perception" in trained else 0)
    sheet["initiative"] = mods["DEX"]
    recompute(sheet)


def level_up(
    sheet: dict[str, Any], klass: dict[str, Any], choice: LevelUpChoice, dice: Dice | None = None
) -> dict[str, Any]:
    """Raise the sheet one level in place. Returns what changed."""
    st = status(sheet)
    if st["level"] >= MAX_LEVEL:
        raise LevelUpError(f"Level {MAX_LEVEL} is the level cap")
    if not st["pending"]:
        raise LevelUpError(f"You need {st['xp_next']} XP to reach level {st['level'] + 1}")
    level = st["level"] + 1
    if level in ASI_LEVELS:
        if not choice.increases:
            raise LevelUpError("Choose your ability increase")
        for a, n in choice.increases.items():
            if sheet["abilities"][a]["score"] + n > SCORE_CAP:
                raise LevelUpError(f"{a} can't go above {SCORE_CAP}")
    elif choice.increases:
        raise LevelUpError(f"Ability increases come at levels {' and '.join(map(str, ASI_LEVELS))}")
    knack = None
    if growth.kind(level) == "knack":
        knack = choice.knack or growth.auto_knack(sheet)
        if knack and not growth.knack_open(sheet, knack):
            raise LevelUpError("Pick a knack you haven't taken five times")

    old_con = sheet["abilities"]["CON"]["mod"]
    for a, n in choice.increases.items():
        sheet["abilities"][a]["score"] += n
        sheet["abilities"][a]["increase"] = sheet["abilities"][a].get("increase", 0) + n
    sheet["level"] = level
    refresh(sheet)
    con = sheet["abilities"]["CON"]["mod"]

    die = int(sheet.get("hit_die", 8))
    rolled = None
    if choice.hp == "roll":
        rolled = (dice or Dice()).roll(f"1d{die}").total
        gain = lv.share_of_rank(max(1, rolled + con), level)
    else:
        gain = _hp_gain(die, con, level)
    # A higher CON counts for every earlier rank too (a fifth of it per level).
    gain += round((con - old_con) * (level - 1) / lv.LEVELS_PER_RANK)
    gain *= hp_scale(sheet)
    sheet["max_hp"] += gain
    sheet["hp"] = min(sheet["max_hp"], sheet["hp"] + gain)

    took = growth.take_knack(sheet, knack) if knack else None
    feats = new_features(sheet, klass, level)
    sheet.setdefault("features", []).extend(feats)
    progression = klass.get("data", {}).get("abilities")
    learned = (
        abl.refresh_powers(sheet, progression, sheet.get("ruleset", "5e_like"))
        if progression
        else []
    )
    return {
        "level": level,
        "hp_gain": gain,
        "rolled": rolled,
        "max_hp": sheet["max_hp"],
        "proficiency_bonus": sheet["proficiency_bonus"],
        "increases": choice.increases,
        "features": feats,
        "powers": [{"name": p["name"], "kind": p["kind"]} for p in learned],
        "step": growth.step(level, sheet),
        "knack": took,
    }


def auto_choice(sheet: dict[str, Any], rng: random.Random | None = None) -> LevelUpChoice:
    """A sensible pick for companions: average HP, increases to the key ability first."""
    level = int(sheet.get("level", 1)) + 1
    if level not in ASI_LEVELS:
        return LevelUpChoice()
    order = list(sheet.get("primary_abilities") or []) + ["CON", "DEX", "WIS"]
    room = [a for a in dict.fromkeys(order) if a in ABILITIES and sheet["abilities"][a]["score"] < SCORE_CAP]
    if not room:
        room = [a for a in ABILITIES if sheet["abilities"][a]["score"] < SCORE_CAP] or [ABILITIES[0]]
    first = room[0]
    if sheet["abilities"][first]["score"] + 2 <= SCORE_CAP:
        return LevelUpChoice(increases={first: 2})
    second = room[1] if len(room) > 1 else None
    return LevelUpChoice(increases={first: 1, second: 1} if second else {first: 1, "CON": 1})


def auto_level(sheet: dict[str, Any], klass: dict[str, Any], target: int | None = None) -> list[dict[str, Any]]:
    """Level a companion (or catch a new one up) without asking anyone."""
    done = []
    target = min(target or level_for_xp(int(sheet.get("xp", 0))), MAX_LEVEL)
    while int(sheet.get("level", 1)) < target:
        if level_for_xp(int(sheet.get("xp", 0))) <= int(sheet.get("level", 1)):
            sheet["xp"] = XP_TABLE[int(sheet.get("level", 1))]
        done.append(level_up(sheet, klass, auto_choice(sheet)))
    return done
