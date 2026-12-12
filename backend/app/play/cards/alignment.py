"""Alignment as card tags (rework stage 8).

A hero's alignment no longer sits on the sheet doing nothing: every card leans toward one
side of each axis it touches (law/chaos, good/evil), worked out from what the card does,
and card offers lean toward cards that match the hero. Nothing is locked: a lawful hero
still sees chaotic cards, just less often.

Leans, by what a card does:
    good     heals or wards allies, protects the party
    evil     costs its own HP, poisons, frightens, drains
    lawful   guards, keeps cards, sets up and follows through (plans)
    chaotic  risky, X costs, discards, fades, hits everything at once
"""

from __future__ import annotations

from typing import Any

GOOD, EVIL, LAWFUL, CHAOTIC = "good", "evil", "lawful", "chaotic"
LEANS = (LAWFUL, CHAOTIC, GOOD, EVIL)
MATCH_WEIGHT = 2  # a matching card is this many times as likely to be offered

_TAGS = {
    "party": GOOD, "guard": LAWFUL, "combo": LAWFUL, "tokens": LAWFUL,
    "hp": EVIL, "poison": EVIL, "junk": EVIL,
    "x": CHAOTIC, "discard": CHAOTIC, "fade": CHAOTIC, "aoe": CHAOTIC, "tempo": CHAOTIC,
}  # fmt: skip
_KEYWORDS = {"keep": LAWFUL, "setup": LAWFUL, "followup": LAWFUL, "taunt": LAWFUL,
             "risky": CHAOTIC, "fade": CHAOTIC}  # fmt: skip
_EVIL_STATUSES = {"poisoned", "frightened"}


def _effects(card: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    stack = list(card.get("effects") or [])
    while stack:
        e = stack.pop()
        out.append(e)
        stack.extend(e.get("then") or [])
    return out


def leans(card: dict[str, Any]) -> list[str]:
    """The alignment tags a card (or recipe) carries, at most one per axis."""
    votes: dict[str, int] = {}

    def vote(lean: str, n: int = 1) -> None:
        votes[lean] = votes.get(lean, 0) + n

    for t in card.get("tags") or []:
        if t in _TAGS:
            vote(_TAGS[t])
    for k in card.get("keywords") or []:
        if k in _KEYWORDS:
            vote(_KEYWORDS[k])
    if card.get("x"):
        vote(CHAOTIC)
    if card.get("hp_cost"):
        vote(EVIL, 2)
    for e in _effects(card):
        do = e.get("do")
        if do in ("heal", "ward") and card.get("target") in ("ally", "all_allies"):
            vote(GOOD, 2)
        elif do == "lose_hp":
            vote(EVIL)
        elif do == "status" and e.get("status") in _EVIL_STATUSES:
            vote(EVIL)
        elif do == "guard":
            vote(LAWFUL)
    out = []
    for a, b in ((LAWFUL, CHAOTIC), (GOOD, EVIL)):
        if votes.get(a, 0) != votes.get(b, 0):
            out.append(a if votes.get(a, 0) > votes.get(b, 0) else b)
    return out


def of_hero(sheet: dict[str, Any]) -> set[str]:
    """The leans a hero's alignment favours ('lawful good' -> lawful, good; neutral -> none)."""
    words = str(sheet.get("alignment") or "").lower().split()
    return {w for w in words if w in LEANS}


def weight(sheet: dict[str, Any], card: dict[str, Any]) -> int:
    """How strongly offers favour this card for this hero (1, or MATCH_WEIGHT on a match)."""
    mine = of_hero(sheet)
    return MATCH_WEIGHT if mine and mine & set(leans(card)) else 1


def tag(card: dict[str, Any]) -> dict[str, Any]:
    """Put the card's leans on it (for the card face). In place; returns the card."""
    got = leans(card)
    if got:
        card["align"] = got
    else:
        card.pop("align", None)
    return card
