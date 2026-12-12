"""Story delves: short chains of scenes at a map site, built by code (rework stage 12).

Every grind spot is also a delve site, in the same level band. A delve is 3-6 steps picked
from the site and a seed:

    check   a skill challenge played with the deck (``play.challenge``), its skill fitting
            the ground; a failure costs its stake but the delve goes on
    choice  two ways forward: the bold one makes the next fight harder and the purse bigger
    fight   the site's foes at the band's level; the last step is always a fight against
            the site's boss (or its toughest foe); losing a fight ends the delve

The DM writes each scene's words (with the game's own words when it is busy); code decides
everything else and pays out at the end: XP and gold for each step cleared, more for bold
choices, and a card offer for a full clear. Delves can be run again and again; notice
boards post them too (``board``), and finishing one ticks off that notice.
"""

from __future__ import annotations

import random
from typing import Any

MIN_STEPS, MAX_STEPS = 3, 6
XP_PER_STEP = 120
GOLD_PER_STEP_LEVEL = 2  # gold per step cleared, per level of the band
BOLD = 0.25  # each bold choice adds this share to the purse
LOST_SHARE = 0.5  # what a delve pays when its last fight is lost: half of what was cleared

SKILLS_BY_TERRAIN = {
    "forest": ["Survival", "Stealth", "Nature", "Perception"],
    "jungle": ["Survival", "Nature", "Athletics", "Perception"],
    "hills": ["Athletics", "Perception", "Survival", "History"],
    "mountains": ["Athletics", "Acrobatics", "Survival", "Perception"],
    "swamp": ["Survival", "Nature", "Medicine", "Perception"],
    "desert": ["Survival", "Athletics", "Perception", "History"],
    "tundra": ["Survival", "Athletics", "Medicine", "Perception"],
    "plains": ["Perception", "Stealth", "Animal Handling", "Survival"],
}
DEFAULT_SKILLS = ["Perception", "Investigation", "Athletics", "Arcana", "Religion", "Stealth"]
CHECK_WORDS = {
    "Survival": "find the way through", "Stealth": "slip past unseen", "Nature": "read the signs of the land",
    "Perception": "spot the danger before it springs", "Athletics": "force a way past the obstacle",
    "Acrobatics": "cross the treacherous footing", "History": "make sense of the old markings",
    "Medicine": "tend the wounds of a stranger found here", "Animal Handling": "calm the frightened beasts",
    "Investigation": "search the remains for what matters", "Arcana": "unpick the old warding",
    "Religion": "understand the shrine's rites",
}  # fmt: skip
CHOICES = [
    ("Press straight on", "Take the long way round"),
    ("Follow the fresh tracks", "Keep to the old path"),
    ("Break down the barred door", "Look for another way in"),
    ("Go down into the dark", "Stay on the upper ledge"),
]


def dc_for(level: int) -> int:
    """A check's DC in a delve of this band level: 12 at level 1, 20 by level 100."""
    return 12 + min(8, max(0, int(level)) // 12)


def plan(spot: dict[str, Any], seed: int) -> dict[str, Any]:
    """A new delve at a grind spot (not saved)."""
    rng = random.Random(f"{spot['id']}:{seed}")
    n = rng.randint(MIN_STEPS, MAX_STEPS)
    skills = SKILLS_BY_TERRAIN.get(spot.get("terrain") or "", DEFAULT_SKILLS)
    level = int(spot.get("level") or 1)
    steps: list[dict[str, Any]] = []
    for i in range(n - 1):
        kind = rng.choice(["check", "check", "fight", "choice"]) if i else rng.choice(["check", "choice"])
        if kind == "choice" and steps and steps[-1]["kind"] == "choice":
            kind = "check"
        if kind == "check":
            skill = rng.choice(skills)
            steps.append({"kind": "check", "skill": skill, "dc": dc_for(level), "reason": CHECK_WORDS.get(skill, "get through")})
        elif kind == "choice":
            steps.append({"kind": "choice", "options": list(rng.choice(CHOICES))})
        else:
            steps.append({"kind": "fight", "boss": False})
    steps.append({"kind": "fight", "boss": True})
    for s in steps:
        s["state"] = "ahead"
    steps[0]["state"] = "open"
    return {
        "spot": spot["id"], "name": spot["name"], "region": spot.get("region", ""), "level": level,
        "band": list(spot.get("band") or [level, level]), "steps": steps, "at": 0, "bold": 0,
        "cleared": 0, "seed": seed, "over": False, "result": "",
    }  # fmt: skip


def current(d: dict[str, Any]) -> dict[str, Any] | None:
    if d.get("over") or d["at"] >= len(d["steps"]):
        return None
    return d["steps"][d["at"]]


def _advance(d: dict[str, Any]) -> None:
    d["at"] += 1
    if d["at"] >= len(d["steps"]):
        d["over"] = True
        d["result"] = d["result"] or "cleared"
    else:
        d["steps"][d["at"]]["state"] = "open"


def checked(d: dict[str, Any], success: bool) -> None:
    s = current(d)
    if not s or s["kind"] != "check":
        return
    s["state"] = "passed" if success else "failed"
    if success:
        d["cleared"] += 1
    _advance(d)


def chose(d: dict[str, Any], option: int) -> str:
    s = current(d)
    if not s or s["kind"] != "choice":
        raise ValueError("There's no choice to make right now")
    if option not in (0, 1):
        raise ValueError("Pick one of the two ways")
    s["state"] = "chose"
    s["picked"] = option
    if option == 0:  # the bold way
        d["bold"] += 1
        nxt = next((x for x in d["steps"][d["at"] + 1:] if x["kind"] == "fight"), None)
        if nxt:
            nxt["harder"] = int(nxt.get("harder", 0)) + 1
    d["cleared"] += 1
    _advance(d)
    return s["options"][option]


def fought(d: dict[str, Any], won: bool) -> None:
    s = current(d)
    if not s or s["kind"] != "fight":
        return
    s["state"] = "won" if won else "lost"
    if won:
        d["cleared"] += 1
        _advance(d)
    else:
        d["over"] = True
        d["result"] = "lost"


def fight_level(d: dict[str, Any], step: dict[str, Any]) -> int:
    """Foes come at the band's level, its top for the boss and for each bold choice."""
    lo, hi = d["band"]
    lvl = hi if step.get("boss") else round((lo + hi) / 2)
    return int(lvl + 2 * int(step.get("harder", 0)))


def payout(d: dict[str, Any]) -> dict[str, Any]:
    """What the delve pays when it ends: XP and gold for each step cleared, more for bold
    choices, half when the last fight was lost, a card offer for a full clear."""
    share = (1 + BOLD * d["bold"]) * (LOST_SHARE if d["result"] in ("lost", "left") else 1)
    return {
        "xp": round(XP_PER_STEP * d["cleared"] * share),
        "gold": round(GOLD_PER_STEP_LEVEL * d["level"] * d["cleared"] * share),
        "card": d["result"] == "cleared",
    }


def view(d: dict[str, Any] | None) -> dict[str, Any] | None:
    if not d:
        return None
    return {k: v for k, v in d.items() if k != "seed"} | {"current": current(d)}


def scene_words(d: dict[str, Any], step: dict[str, Any]) -> str:
    """The game's own words for a step (the DM's stand in when it is busy)."""
    where = d["name"]
    if step["kind"] == "check":
        return f"Deeper into {where}, you must {step['reason']}."
    if step["kind"] == "choice":
        return f"In {where} the way splits. {step['options'][0]}, or {step['options'][1].lower()}?"
    if step.get("boss"):
        return f"At the heart of {where}, the master of this place rises to meet you."
    return f"Something in {where} has heard you coming."
