"""Statuses in card fights: the game's seven conditions as stacks, plus Might.

They work the same on heroes and foes, so a foe's venomous bite and a hero's poison spell
mean the same thing. Stacks are kept as ``{"poisoned": 3, ...}`` on each fighter.
"""

from __future__ import annotations

from typing import Any

STATUSES: dict[str, str] = {
    "poisoned": "Loses that much HP at the start of its turn, then 1 less.",
    "burning": "Loses that much HP at the end of its turn, then half as much.",
    "frightened": "Its attacks deal 25% less. Lasts that many rounds.",
    "blinded": "Its attacks deal 25% less and can't reach the back row. Lasts that many rounds.",
    "prone": "Takes 50% more attack damage until its next turn.",
    "restrained": "Takes 50% more attack damage; a hero draws 1 card fewer. Lasts that many rounds.",
    "stunned": "A hero gets 1 Action fewer next turn; a foe loses its next move.",
    "might": "Each attack deals that much more damage.",
    "taunting": "Foes attack it this round.",
}

WEAKENED = ("frightened", "blinded")  # attacks deal 25% less
EXPOSED = ("prone", "restrained")  # takes 50% more attack damage
COUNTDOWN = (
    "frightened",
    "blinded",
    "restrained",
)  # lose a stack at the end of its turn
WEAK_FACTOR = 0.75
EXPOSED_FACTOR = 1.5


def add(statuses: dict[str, int], name: str, stacks: int = 1) -> None:
    if name not in STATUSES or stacks <= 0:
        return
    if name in ("prone", "stunned", "taunting"):
        statuses[name] = 1
    else:
        statuses[name] = statuses.get(name, 0) + stacks


def has(statuses: dict[str, int], name: str) -> bool:
    return statuses.get(name, 0) > 0


def attack_damage(amount: int, attacker: dict[str, int], target: dict[str, int]) -> int:
    """An attack's damage after Might, weakness and exposure (before Guard)."""
    amount += attacker.get("might", 0)
    if any(has(attacker, s) for s in WEAKENED):
        amount = int(amount * WEAK_FACTOR)
    if any(has(target, s) for s in EXPOSED):
        amount = int(amount * EXPOSED_FACTOR)
    return max(0, amount)


def start_of_turn(statuses: dict[str, int]) -> int:
    """Poison bites. Prone ends (they get up). Returns HP lost."""
    lost = statuses.get("poisoned", 0)
    if lost:
        statuses["poisoned"] = lost - 1
    statuses.pop("prone", None)
    statuses.pop("taunting", None)
    _tidy(statuses)
    return lost


def end_of_turn(statuses: dict[str, int]) -> int:
    """Fire burns and dies down; timed statuses count down. Returns HP lost."""
    lost = statuses.get("burning", 0)
    if lost:
        statuses["burning"] = lost // 2
    for s in COUNTDOWN:
        if statuses.get(s):
            statuses[s] -= 1
    _tidy(statuses)
    return lost


def _tidy(statuses: dict[str, int]) -> None:
    for k in [k for k, v in statuses.items() if v <= 0]:
        del statuses[k]


def describe(statuses: dict[str, Any]) -> list[dict[str, Any]]:
    """For the UI: name, stacks and what it does."""
    return [
        {"name": k, "stacks": v, "text": STATUSES.get(k, "")}
        for k, v in statuses.items()
    ]
