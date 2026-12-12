"""Gimmick riders on ability cards: a hero's class abilities carry a small piece of their
gimmick (an attack spell that also gains 1 Flow, a heal that also feeds the Thrall), paid
for out of the card's main number so the card stays on the value curve.

``RIDERS[gid]`` = (rider on cards aimed at foes, rider on cards aimed at the hero or allies).
A rider is ``{"effects": [...], "keywords": [...], "keys": {...}}``; ``None`` means no rider
on that kind of card (an effect that marks a foe can't ride on a heal). Amounts written as
``("amount", share)`` grow with the card's level: share x the level's power.
"""

from __future__ import annotations

import copy
from typing import Any

from app.play.cards import catalog as cat

MAIN = ("damage", "heal", "ward", "guard")  # the number a rider is paid from
MAX_SHARE = 0.5  # a rider never takes more than this share of a card's value
DRIFT = 0.2  # nor moves its worth by more than this share


def _fx(*effects: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"effects": list(effects), **extra}


RIDERS: dict[str, tuple[dict[str, Any] | None, dict[str, Any] | None]] = {
    "blades": (_fx({"do": "create", "card": "blade", "n": 1, "to": "hand"}),) * 2,
    "blood": (_fx(keys={"hp_cost": 2}), _fx(keys={"hp_cost": 2})),
    "bulwark": (_fx({"do": "reflect", "n": 1}),) * 2,
    "coin": (_fx({"do": "earn", "n": 1}),) * 2,
    "command": (_fx({"do": "rally", "amount": ("amount", 0.75)}),) * 2,
    "constructs": (_fx({"do": "upgrade", "n": 1}),) * 2,
    "devotion": (_fx({"do": "pray", "n": 1}),) * 2,
    "dice": (_fx({"do": "fate", "as": "guard", "per": 1}),) * 2,
    "echoes": (_fx(keywords=["echo"]),) * 2,
    "elements": (_fx({"do": "element", "el": "fire"}), None),
    "flow": (_fx({"do": "flow", "n": 1}),) * 2,
    "fury": (_fx({"do": "fury", "n": 1}),) * 2,
    "glyphs": (_fx({"do": "glyph", "turns": 2, "effects": [{"do": "guard", "amount": ("amount", 1.5)}]}),) * 2,
    "heat": (_fx({"do": "heat", "n": 1}),) * 2,
    "momentum": (_fx({"do": "keep_chain"}),) * 2,
    "omens": (_fx({"do": "foresee", "n": 1}),) * 2,
    "pact": (_fx({"do": "borrow", "n": 1}),) * 2,
    "quarry": (_fx({"do": "hunt"}), None),
    "reckoning": (_fx({"do": "status", "status": "reckoning", "stacks": 2}), None),
    "rituals": (_fx({"do": "hasten", "n": 1}),) * 2,
    "rot": (_fx({"do": "status", "status": "poisoned", "stacks": 1}), None),
    "shadow": (_fx({"do": "status", "status": "poisoned", "stacks": 1}), _fx({"do": "vanish"})),
    "siphon": (_fx({"do": "siphon_heal", "amount": ("amount", 0.5)}),) * 2,
    "stances": (_fx({"do": "stance", "to": "fury"}), _fx({"do": "stance", "to": "calm"})),
    "thrall": (_fx({"do": "feed", "amount": ("amount", 1.0)}),) * 2,
    "tribute": (_fx({"do": "tribute", "n": 1}),) * 2,
    "verses": (_fx(keys={"verse": True}),) * 2,
    "wild": (_fx({"do": "wild", "n": 1}),) * 2,
}


def _sized(x: Any, level: int) -> Any:
    if isinstance(x, tuple) and x and x[0] == "amount":
        return max(1, round(float(x[1]) * cat.power(level)))
    if isinstance(x, dict):
        return {k: _sized(v, level) for k, v in x.items()}
    if isinstance(x, list):
        return [_sized(v, level) for v in x]
    return x


def rider_for(gid: str, card: dict[str, Any], level: int) -> dict[str, Any] | None:
    pair = RIDERS.get(gid)
    if not pair:
        return None
    spec = pair[0] if card.get("target") in ("foe", "row", "all_foes") else pair[1]
    return _sized(copy.deepcopy(spec), level) if spec else None


def _main(card: dict[str, Any]) -> dict[str, Any] | None:
    return next((e for e in card.get("effects", []) if e.get("do") in MAIN and "amount" in e and not e.get("if")), None)


def ride(card: dict[str, Any], gid: str, level: int) -> dict[str, Any]:
    """The ability card with its gimmick rider, its main number moved so its value stays
    where it was. A card too small to pay for the rider (or of a kind the gimmick has no
    rider for) comes back unchanged."""
    spec = rider_for(gid, card, level)
    main = _main(card)
    if not spec or not main:
        return card
    base = cat.value(card, level)
    c = copy.deepcopy(card)
    c["effects"] += spec.get("effects", [])
    c["keywords"] = list(dict.fromkeys([*c.get("keywords", []), *spec.get("keywords", [])]))
    c.update(spec.get("keys", {}))
    c["gimmick"] = gid
    c["rider"] = gid
    if c.get("fallback"):  # the weaker form it plays at when out of slots rides too
        fb = ride({**card, "effects": copy.deepcopy(card["fallback"]), "fallback": None}, gid, level)
        c["fallback"] = fb["effects"] if fb.get("rider") else c["fallback"]
    m = _main(c)
    assert m is not None
    if cat.value(c, level) - base > MAX_SHARE * base:
        return card  # too small a card to carry it
    # Walk the main number down (or up, for a rider that costs: HP, Debt) until the card is
    # worth as near its old value as whole numbers allow.
    for _ in range(200):
        if cat.value(c, level) > base and int(m["amount"]) > 1:
            m["amount"] = int(m["amount"]) - 1
        elif cat.value(_bumped(c, m), level) <= base:
            m["amount"] = int(m["amount"]) + 1
        else:
            break
    up = cat.value(_bumped(c, m), level)
    if up - base < base - cat.value(c, level):  # the nearer of the two
        m["amount"] = int(m["amount"]) + 1
    if abs(cat.value(c, level) - base) > DRIFT * base:
        return card  # whole numbers can't bring it near enough
    return c


def _bumped(c: dict[str, Any], m: dict[str, Any]) -> dict[str, Any]:
    return dict(c, effects=[dict(e, amount=int(e["amount"]) + 1) if e is m else e for e in c["effects"]])
