"""Skill challenges: a check played with cards from your deck (rework stage 11).

When the DM asks for a check, the hero takes it on with their own deck instead of a d20:

* up to ``ROUNDS`` rounds; each round they draw ``DRAW`` cards and play ``PLAY`` of them;
* a card tagged with the check's ability (``cards.abilities.tag``: Strength for blows,
  Wisdom for healing...) adds its value (``2 + cost``, +1 if upgraded or mastered); a card
  of the same kind (body or mind) adds 1, any other nothing;
* the score starts at the hero's bonus for the check (ability + proficiency, gear, pets),
  and their skill levels add bonus cards to the first draw: one for being trained in the
  skill, one per 25 levels of the matching trained skill (Athletics: Agility...);
* advantage draws one more card a round and its luck is never 0; disadvantage draws one
  fewer and its luck never reaches the top;
* each round the moment itself adds 0-7 points of luck;
* reach the target (from the DC) and it passes at once; run out of rounds and it fails.

Passing pays hero XP and skill XP. Failing costs something the scene puts at stake, shown
before the hero starts (``stake``): HP for bodily feats, gold for dealings with people,
time (one of today's short rests) for study and searching. The d20 stays for fleeing,
demands and morale in fights.
"""

from __future__ import annotations

import random
from typing import Any

from app.rules.character import SKILLS

ROUNDS = 3
DRAW = 4
# Calibrated 2026-12-14 (tests/test_challenges.py): with two cards a round and 0-3 luck, a
# +6 hero passed a DC 12 check at disadvantage without playing a card, and two cards of the
# check's ability made even DC 18 near certain. Now, at +5: cards of the check's ability
# pass ~15 points above a d20, a hand with none of them ~25 below, and disadvantage costs
# up to a third of the chance.
PLAY = 1
MAX_BONUS_CARDS = 3
LUCK = 7  # each round the moment adds 0 to this many points
# Target score: TARGET_BASE + TARGET_PER_DC x DC.
TARGET_BASE = 8
TARGET_PER_DC = 1.0
XP_BASE = 50
XP_PER_DC = 5
SKILL_XP_PER_DC = 6
HP_SHARE = 0.1  # of max HP, on a failed bodily check
GOLD_PER_LEVEL = 3

TRAINED = {  # check skill -> trained skill whose levels add cards
    "Athletics": "agility", "Acrobatics": "agility", "Sleight of Hand": "thieving", "Stealth": "thieving",
    "Survival": "hunting", "Nature": "herbalism", "Medicine": "alchemy", "Animal Handling": "hunting",
}  # fmt: skip
BODY = {"Athletics", "Acrobatics", "Stealth", "Sleight of Hand", "Survival", "strength", "dexterity", "constitution"}
PEOPLE = {"Persuasion", "Deception", "Intimidation", "Performance", "Insight", "charisma"}
ABILITY_WORDS = {"strength": "STR", "dexterity": "DEX", "constitution": "CON",
                 "intelligence": "INT", "wisdom": "WIS", "charisma": "CHA"}  # fmt: skip


class ChallengeError(ValueError):
    pass


def ability_of(label: str) -> str:
    """The ability a check runs on ('Athletics' -> STR, 'wisdom' -> WIS)."""
    if label in SKILLS:
        return SKILLS[label]
    return ABILITY_WORDS.get(label.lower(), "WIS")


def target(dc: int) -> int:
    return max(3, round(TARGET_BASE + TARGET_PER_DC * int(dc)))


def stake(label: str, sheet: dict[str, Any]) -> dict[str, Any]:
    """What failing costs, by the kind of scene (shown before the hero starts)."""
    level = int(sheet.get("level", 1))
    if label in BODY:
        n = max(1, round(int(sheet.get("max_hp", 10)) * HP_SHARE))
        return {"kind": "hp", "amount": n, "text": f"{n} HP"}
    if label in PEOPLE:
        n = GOLD_PER_LEVEL * level
        return {"kind": "gold", "amount": n, "text": f"{n} gold"}
    return {"kind": "time", "amount": 1, "text": "an hour (one of today's short rests)"}


def bonus_cards(sheet: dict[str, Any], label: str) -> int:
    from app.skills import training

    n = 1 if label in (sheet.get("skill_proficiencies") or []) else 0
    skill = TRAINED.get(label)
    if skill:
        n += training.level_of(sheet, skill) // 25
    return min(MAX_BONUS_CARDS, n)


BODY_ABILITIES = {"STR", "DEX", "CON"}


def points(card: dict[str, Any], ability: str) -> int:
    """A card tagged with the check's ability: 2 + its cost (+1 upgraded or mastered). One
    of the same kind (body: STR/DEX/CON, mind: INT/WIS/CHA): 1. Any other: 0."""
    a = card.get("ability") or ""
    if card.get("type") == "junk" or not a:
        return 0
    if a == ability:
        return 2 + int(card.get("cost", 1)) + (1 if card.get("upgraded") or card.get("mastered") else 0)
    return 1 if (a in BODY_ABILITIES) == (ability in BODY_ABILITIES) else 0


def _deal(ch: dict[str, Any], n: int) -> None:
    rng = random.Random(f"{ch['seed']}:{ch['round']}")
    while len(ch["hand"]) < n:
        if not ch["draw"]:
            if not ch["discard"]:
                return
            ch["draw"], ch["discard"] = ch["discard"], []
            rng.shuffle(ch["draw"])
        ch["hand"].append(ch["draw"].pop())


def _hand_size(ch: dict[str, Any]) -> int:
    return max(1, DRAW + {"advantage": 1, "disadvantage": -1}.get(ch["mode"], 0))


def start(check: dict[str, Any], sheet: dict[str, Any], deck: list[dict[str, Any]], bonus: int, seed: int) -> dict[str, Any]:
    """A new challenge for a pending check. ``deck``: the hero's active cards; ``bonus``: their
    total check bonus (ability, proficiency, gear, pets)."""
    label = check["label"]
    ability = ability_of(label)
    cards = [{"uid": f"c{i}", "name": c["name"], "type": c.get("type", "attack"), "cost": int(c.get("cost", 1)),
              "ability": c.get("ability", ""), "upgraded": bool(c.get("upgraded")), "mastered": bool(c.get("mastered")),
              "points": 0} for i, c in enumerate(deck)]  # fmt: skip
    for c in cards:
        c["points"] = points(c, ability)
    rng = random.Random(seed)
    rng.shuffle(cards)
    ch = {
        "skill": check["skill"], "label": label, "ability": ability, "dc": int(check["dc"]),
        "reason": check.get("reason", ""), "mode": check.get("mode", "normal"),
        "hero": sheet["id"], "name": sheet["name"],
        "target": target(int(check["dc"])), "score": max(0, int(bonus)), "bonus": int(bonus),
        "round": 1, "rounds": ROUNDS, "play": PLAY, "seed": seed,
        "extra": bonus_cards(sheet, label), "stake": stake(label, sheet),
        "draw": cards, "hand": [], "discard": [], "log": [], "done": False, "success": None,
    }  # fmt: skip
    _deal(ch, _hand_size(ch) + ch["extra"])
    return ch


def play_round(ch: dict[str, Any], uids: list[str]) -> dict[str, Any]:
    """Play up to ``PLAY`` cards from the hand; the round ends and the rest are discarded."""
    if ch["done"]:
        raise ChallengeError("This challenge is over")
    uids = list(dict.fromkeys(uids or []))
    if len(uids) > ch["play"]:
        n = ch["play"]
        raise ChallengeError(f"Play at most {n} card{'' if n == 1 else 's'} a round")
    hand = {c["uid"]: c for c in ch["hand"]}
    if any(u not in hand for u in uids):
        raise ChallengeError("That card isn't in your hand")
    lo, hi = {"advantage": (1, LUCK), "disadvantage": (0, LUCK - 1)}.get(ch["mode"], (0, LUCK))
    luck = random.Random(f"{ch['seed']}:luck:{ch['round']}").randint(lo, hi)
    got = sum(hand[u]["points"] for u in uids) + luck
    ch["score"] += got
    ch["log"].append({"round": ch["round"], "cards": [hand[u]["name"] for u in uids], "luck": luck, "points": got})
    ch["discard"].extend(ch["hand"])
    ch["hand"] = []
    if ch["score"] >= ch["target"]:
        ch.update(done=True, success=True)
    elif ch["round"] >= ch["rounds"]:
        ch.update(done=True, success=False)
    else:
        ch["round"] += 1
        _deal(ch, _hand_size(ch))
    return ch


def best_pick(ch: dict[str, Any]) -> list[str]:
    """The cards a companion (or the simulator) plays: the highest points."""
    hand = sorted(ch["hand"], key=lambda c: -c["points"])
    return [c["uid"] for c in hand[: ch["play"]]]


def xp(ch: dict[str, Any]) -> int:
    return XP_BASE + XP_PER_DC * max(0, ch["dc"] - 10)


def skill_xp(ch: dict[str, Any]) -> tuple[str, int] | None:
    skill = TRAINED.get(ch["label"])
    return (skill, SKILL_XP_PER_DC * ch["dc"]) if skill else None


def view(ch: dict[str, Any] | None) -> dict[str, Any] | None:
    """What the screen shows (the draw pile stays face down)."""
    if not ch:
        return None
    return {k: v for k, v in ch.items() if k not in ("draw", "discard", "seed")} | {"left": len(ch["draw"])}
