"""Foes in card fights: stats by threat tier, and the moves they telegraph (intents).

The DM names a foe, picks its threat tier and says how it attacks; ``tactics.pick_special``
reads those words for a special (a venomous bite poisons, a net entangles). This module
turns tier plus special into a fixed, readable pattern of moves, so every fight is fair
and the balance simulator can check it.

Numbers grow with the party: foe HP by the same curve as the heroes' cards, foe damage by
the party's own HP, so a level 10 fight is as long and as dangerous as a level 1 one.
"""

from __future__ import annotations

import random
from typing import Any

from app.play import tactics as tac
from app.play.cards import traits as tr
from app.play.cards.catalog import power
from app.rules import levels as lv
from app.rules import rulebook as _rb

# At level 1, against heroes with about 40 HP.
FOE_STATS: dict[str, dict[str, int]] = _rb.Tuned("foes.", {
    "minion": {"hp": 12, "hit": 4, "xp": 25},
    "standard": {"hp": 22, "hit": 7, "xp": 50},
    "elite": {"hp": 70, "hit": 11, "xp": 175},
    "boss": {"hp": 130, "hit": 14, "xp": 250},
})
BASE_HERO_HP = 40
DIFFICULTY = {"story": 0.75, "normal": 1.0, "hard": 1.3}  # foe HP and damage

# The encounter budget, in threat points: a hero at full health can take on this much.
THREAT_POINTS = {"minion": 1, "standard": 2, "elite": 4, "boss": 7}
TIER_ORDER = ["minion", "standard", "elite", "boss"]
SAVE_BONUS = {"minion": 0, "standard": 1, "elite": 3, "boss": 5}
POINTS_PER_HERO = 7
CROWD = 0.5  # each foe after the first costs this much more
MAX_FOES = 6


def room(
    specs: list[dict[str, Any]], party_size: int = 1, health: float = 1.0
) -> float:
    """How much budget a fitted fight leaves unused, as a multiple (1 = none): a big party
    facing the DM's three bandits gets three tougher bandits, not an easy win."""
    budget = POINTS_PER_HERO * party_size * max(0.5, min(1.0, health))
    used = sum(THREAT_POINTS[e["threat"]] for e in specs) + CROWD * max(
        0, len(specs) - 1
    )
    return max(1.0, min(float(party_size), budget / max(1.0, used)))


def fit(
    specs: list[dict[str, Any]], party_size: int = 1, health: float = 1.0
) -> list[dict[str, Any]]:
    """Downgrade or drop foes until the fight fits the party. The DM picks *what* attacks; the
    code decides *how much*. Unlike classic fights the budget doesn't grow with level (foes'
    numbers do), so a level 1 hero can meet a real boss and a level 10 one isn't swarmed."""
    budget = POINTS_PER_HERO * party_size * max(0.5, min(1.0, health))
    out: list[dict[str, Any]] = []
    for s in specs:
        threat = s.get("threat") if s.get("threat") in THREAT_POINTS else "standard"
        for _ in range(max(1, min(MAX_FOES, int(s.get("count", 1) or 1)))):
            out.append(dict(s, threat=threat, count=1))
    out = out[:MAX_FOES]

    def cost() -> float:
        return sum(THREAT_POINTS[e["threat"]] for e in out) + CROWD * max(
            0, len(out) - 1
        )

    while out and cost() > budget:
        strongest = max(out, key=lambda e: TIER_ORDER.index(e["threat"]))
        tier = TIER_ORDER.index(strongest["threat"])
        if tier > 0 and (len(out) == 1 or tier > 1):
            strongest["threat"] = TIER_ORDER[tier - 1]
        elif len(out) > 1:
            out.remove(
                min(
                    (e for e in out if e["threat"] == "minion"),
                    default=out[-1],
                    key=lambda e: 0,
                )
                if any(e["threat"] == "minion" for e in out)
                else out[-1]
            )
        else:
            break
    return out


# Statuses a foe's special puts on heroes, and how many stacks.
RIDER = {"venom": ("poisoned", 3), "slam": ("prone", 1), "burn": ("burning", 4)}


def scaled(
    threat: str, level: int, damage_scale: float, difficulty: str = "normal"
) -> dict[str, int]:
    """A foe's HP and basic hit at this party level."""
    t = FOE_STATS.get(threat, FOE_STATS["standard"])
    d = DIFFICULTY.get(difficulty, 1.0)
    return {
        "hp": max(1, round(t["hp"] * power(level) * d)),
        "hit": max(1, round(t["hit"] * damage_scale * d)),
        "xp": t["xp"],
    }


def _attack(hit: int, mult: float = 1.0, **extra: Any) -> dict[str, Any]:
    return {"kind": "attack", "amount": max(1, round(hit * mult)), **extra}


def _special_moves(special: dict[str, Any] | None, hit: int) -> list[dict[str, Any]]:
    # ``hit`` here is the foe's blow before any party-size boost: an area hits everyone anyway.
    """An active special as one or two moves (a breath is shown a round ahead)."""
    if not special or special.get("kind") != "active":
        return []
    key, label = special["key"], special["label"]
    if key == "breath":
        return [
            {"kind": "charge", "label": f"draws breath for {label}"},
            {"kind": "area", "amount": max(1, round(hit * 1.2)), "label": label},
        ]
    if key == "web":
        return [
            {
                "kind": "junk",
                "card": "tangle",
                "n": 2,
                "status": "restrained",
                "stacks": 1,
                "label": label,
            }
        ]
    if key == "roar":
        return [
            {
                "kind": "afflict",
                "status": "frightened",
                "stacks": 2,
                "area": True,
                "label": label,
            }
        ]
    if key == "flash":
        return [
            {
                "kind": "afflict",
                "status": "blinded",
                "stacks": 2,
                "area": True,
                "label": label,
            }
        ]
    if key == "daze":
        return [
            {
                "kind": "afflict",
                "status": "stunned",
                "stacks": 1,
                "area": False,
                "label": label,
            }
        ]
    return []


def pattern(
    threat: str, hit: int, special: dict[str, Any] | None, area_hit: int | None = None
) -> list[dict[str, Any]]:
    """The moves a foe cycles through. ``area_hit`` is the blow its area moves are sized from."""
    rider = (
        RIDER.get((special or {}).get("key", ""))
        if (special or {}).get("kind") == "rider"
        else None
    )
    hit_with = (
        (lambda m=1.0: _attack(hit, m, status=rider[0], stacks=rider[1]))
        if rider
        else (lambda m=1.0: _attack(hit, m))
    )
    moves = _special_moves(special, area_hit or hit)
    if threat == "minion":
        return [hit_with()]
    if threat == "standard":
        return [
            hit_with(),
            _attack(hit),
            *(moves or [{"kind": "guard", "amount": round(hit * 0.8)}]),
        ]
    if threat == "elite":
        return [
            hit_with(),
            *(moves or [{"kind": "buff", "might": 2}]),
            _attack(hit, 1.3),
        ]
    # boss
    return [
        hit_with(),
        {"kind": "guard", "amount": hit, "might": 1},
        *(moves or [_attack(hit, 0.7, hits=2)]),
        _attack(hit, 1.5),
    ]


def phase_two(threat: str, hit: int) -> list[dict[str, Any]]:
    """A bloodied boss fights harder: a flurry joins its moves."""
    return [
        _attack(hit, 0.7, hits=2),
        _attack(hit, 1.2),
        {"kind": "buff", "might": 2},
        _attack(hit, 1.6),
    ]


ROOM_DAMAGE = (
    0.35  # share of the unused budget that goes into harder blows (the rest is HP)
)


def build(
    spec: dict[str, Any],
    uid: str,
    level: int,
    damage_scale: float,
    difficulty: str,
    rng: random.Random,
    extra: float = 1.0,
) -> dict[str, Any]:
    """A foe fighter from one of the DM's (budget-fitted) enemy specs. ``extra`` is the
    unused budget (see ``room``), spent on more HP and somewhat harder blows."""
    threat = spec.get("threat") if spec.get("threat") in FOE_STATS else "standard"
    s = scaled(
        threat, level, damage_scale * (1 + ROOM_DAMAGE * (extra - 1)), difficulty
    )
    own_hp, own_hit = _rb.foe_scale(spec.get("name") or "")
    s["hp"] = max(1, round(s["hp"] * extra * own_hp * float(spec.get("hp_mult") or 1.0)))
    s["hit"] = max(1, round(s["hit"] * own_hit))
    area_hit = max(1, round(scaled(threat, level, damage_scale, difficulty)["hit"] * own_hit))
    special = tac.pick_special(
        rng, threat, spec.get("attack_name") or "", spec.get("description", ""), lv.rank(level)
    )
    if spec.get("traits") is None and _rb.foe_traits(spec.get("name") or "") is not None:
        spec = {**spec, "traits": _rb.foe_traits(spec.get("name") or "")}
    f = {
        "id": uid,
        "name": (spec.get("name") or "Foe").strip() or "Foe",
        "side": "foe",
        "hp": s["hp"],
        "max_hp": s["hp"],
        "guard": 0,
        "ward": 0,
        "statuses": {},
        "row": "back" if spec.get("ranged") else "front",
        "threat": threat,
        "xp": s["xp"],
        "hit": s["hit"],
        "attack_name": spec.get("attack_name") or "an attack",
        "description": spec.get("description", ""),
        "special": special,
        "pattern": pattern(threat, s["hit"], special, area_hit),
        "step": 0,
        "intent": None,
        "phase": 1,
        "out": "",
        "save_bonus": tac_save(threat, level),
    }
    tr.apply(f, tr.pick(spec, threat, level))
    return f


def tac_save(threat: str, level: int) -> int:
    return SAVE_BONUS.get(threat, 1) + (lv.rank(level) - 1) // 4
