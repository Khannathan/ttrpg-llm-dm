"""Code-driven dice. The LLM never rolls: it asks the engine, and every roll is shown.

Supports expressions like ``d20``, ``2d6+3``, ``4d6kh3`` (keep highest 3), ``1d8-1``,
and d20 rolls with advantage or disadvantage.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

_EXPR = re.compile(r"^\s*(\d*)d(\d+)(?:(kh|kl)(\d+))?\s*([+-]\s*\d+)?\s*$", re.IGNORECASE)
MAX_DICE = 100
MAX_SIDES = 1000


@dataclass
class Roll:
    expression: str
    rolls: list[int]
    kept: list[int]
    modifier: int
    total: int
    detail: str = field(default="")

    def to_dict(self) -> dict:
        return {
            "expression": self.expression,
            "rolls": self.rolls,
            "kept": self.kept,
            "modifier": self.modifier,
            "total": self.total,
            "detail": self.detail,
        }


class DiceError(ValueError):
    pass


class Dice:
    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.SystemRandom()

    def roll(self, expression: str) -> Roll:
        m = _EXPR.match(expression)
        if not m:
            raise DiceError(f"Not a dice expression: {expression!r}")
        count = int(m.group(1) or 1)
        sides = int(m.group(2))
        keep_mode, keep_n = m.group(3), m.group(4)
        modifier = int(m.group(5).replace(" ", "")) if m.group(5) else 0
        if not (1 <= count <= MAX_DICE) or not (2 <= sides <= MAX_SIDES):
            raise DiceError(f"Dice out of range: {expression!r}")
        rolls = [self.rng.randint(1, sides) for _ in range(count)]
        kept = list(rolls)
        if keep_mode:
            n = int(keep_n)
            if not 1 <= n <= count:
                raise DiceError(f"Can't keep {n} of {count} dice")
            ordered = sorted(rolls, reverse=keep_mode.lower() == "kh")[:n]
            # Keep the chosen dice in their original order for display.
            remaining = list(ordered)
            kept = []
            for r in rolls:
                if r in remaining:
                    kept.append(r)
                    remaining.remove(r)
        total = sum(kept) + modifier
        mod_txt = f" {'+' if modifier >= 0 else '-'} {abs(modifier)}" if modifier else ""
        detail = f"[{', '.join(str(r) for r in rolls)}]"
        if keep_mode:
            detail += f" keep {', '.join(str(k) for k in kept)}"
        detail += f"{mod_txt} = {total}"
        return Roll(expression.strip(), rolls, kept, modifier, total, detail)

    def d20(self, modifier: int = 0, advantage: bool = False, disadvantage: bool = False) -> Roll:
        if advantage and not disadvantage:
            return self.roll(f"2d20kh1{modifier:+d}")
        if disadvantage and not advantage:
            return self.roll(f"2d20kl1{modifier:+d}")
        return self.roll(f"1d20{modifier:+d}")
