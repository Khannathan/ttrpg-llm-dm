"""Enemy special attacks and morale: tables the card fights' foes draw on.

Kept apart from the card engine so the rules read as data. Everything here
is code-set; the DM only ever names a foe and its attack, and the special it gets is
picked from those words (a "venomous bite" poisons, a "net" restrains).
"""

from __future__ import annotations

import random
from typing import Any

# Special attacks for tougher foes.
#   active: used on the foe's turn instead of attacking, then recharges on a 5-6
#   rider:  rides along with every hit (the target saves to shrug it off)
SPECIALS: dict[str, dict[str, Any]] = {
    "breath": {"kind": "active", "label": "a blast", "save": "DEX", "area": True, "damage": True,
               "words": ("breath", "breathe", "acid", "frost", "spit", "spray")},
    "web": {"kind": "active", "label": "entangle", "save": "DEX", "condition": "restrained",
            "words": ("web", "net", "vine", "grasp", "chain", "rope", "snare", "root", "tentacle")},
    "roar": {"kind": "active", "label": "a terrifying cry", "save": "WIS", "area": True, "condition": "frightened",
             "words": ("roar", "howl", "cry", "scream", "shriek", "wail", "horn", "terror", "fear")},
    "flash": {"kind": "active", "label": "a blinding burst", "save": "CON", "area": True, "condition": "blinded",
              "words": ("flash", "light", "sand", "dust", "spore", "glare", "ink", "smoke")},
    "daze": {"kind": "active", "label": "a stunning shock", "save": "CON", "condition": "stunned",
             "words": ("mind", "psychic", "shock", "lightning", "thunder", "gaze", "hex", "curse")},
    "venom": {"kind": "rider", "label": "venom", "save": "CON", "condition": "poisoned",
              "words": ("poison", "venom", "fang", "sting", "bite", "toxic", "barb")},
    "slam": {"kind": "rider", "label": "a knockdown", "save": "STR", "condition": "prone",
             "words": ("slam", "club", "hammer", "maul", "tusk", "fist", "charge", "tail", "shield", "kick")},
    "burn": {"kind": "rider", "label": "flames", "save": "DEX", "condition": "burning",
             "words": ("burn", "torch", "brand", "ember", "scorch", "molten", "fire", "flame")},
}  # fmt: skip


def breath_dice(threat: str, level: int) -> str:
    """Area damage that keeps pace with the party: a boss's breath hurts, but a level 3 hero survives it."""
    n = {"standard": 2, "elite": 2 + level // 3, "boss": 2 + level // 2}.get(threat, 2)
    return f"{min(n, 8)}d6"


SPECIAL_DC = {"minion": 10, "standard": 11, "elite": 12, "boss": 14}
SPECIAL_ODDS = {"minion": 0.0, "standard": 0.3, "elite": 1.0, "boss": 1.0}


def pick_special(
    rng: random.Random, threat: str, attack_name: str, description: str, level: int
) -> dict[str, Any] | None:
    """A special attack for this foe, chosen from its words, or at random for elites and bosses."""
    if rng.random() >= SPECIAL_ODDS.get(threat, 0.0):
        return None
    words = f"{attack_name} {description}".lower()
    matches = [k for k, s in SPECIALS.items() if any(w in words for w in s["words"])]
    if not matches and threat not in ("elite", "boss"):
        return None
    key = matches[0] if matches else rng.choice(list(SPECIALS))
    s = SPECIALS[key]
    special = {
        "key": key,
        "kind": s["kind"],
        "label": s["label"],
        "save": s["save"],
        "dc": SPECIAL_DC.get(threat, 11) + (level - 1) // 4,
        "area": bool(s.get("area")),
        "condition": s.get("condition"),
        "ready": True,
    }
    if s.get("damage"):
        special["dice"] = breath_dice(threat, level)
    return special


def morale_dc(leader_down: bool) -> int:
    return 12 if leader_down else 10
