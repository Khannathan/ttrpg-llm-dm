"""Game-wide vocabulary shared by world generation and (later) play: abilities,
alignments, rulesets. The code owns these; the LLM only picks from them."""

from __future__ import annotations

from enum import Enum
from typing import Annotated

from pydantic import BeforeValidator, Field


class Ability(str, Enum):
    STR = "STR"
    DEX = "DEX"
    CON = "CON"
    INT = "INT"
    WIS = "WIS"
    CHA = "CHA"


class Alignment(str, Enum):
    LG = "lawful good"
    NG = "neutral good"
    CG = "chaotic good"
    LN = "lawful neutral"
    N = "true neutral"
    CN = "chaotic neutral"
    LE = "lawful evil"
    NE = "neutral evil"
    CE = "chaotic evil"
    UNALIGNED = "unaligned"


class Ruleset(str, Enum):
    """One base ruleset: six abilities, levels and checks, played on cards (the old simplified
    and story-first rulesets are gone; add-on rulesets sit on top of this one)."""

    FIVE_E = "5e_like"


def clamp(lo: int, hi: int):
    """Validator that coerces to int and clamps into [lo, hi] instead of rejecting.

    A model that writes "speed": 45 shouldn't cost a whole retry; the code just fixes it.
    """

    def _fix(v):
        try:
            v = int(round(float(v)))
        except (TypeError, ValueError):
            return v
        return max(lo, min(hi, v))

    return BeforeValidator(_fix)


def ClampedInt(lo: int, hi: int, description: str = ""):  # noqa: N802 - type factory
    # Field must come before the validator or Pydantic drops min/max from the JSON schema.
    field = Field(ge=lo, le=hi, description=description) if description else Field(ge=lo, le=hi)
    return Annotated[int, field, clamp(lo, hi)]
