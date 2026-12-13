"""Hero levels 1-100 over twenty "ranks"; classes are written for the first ten.

Classes, abilities, spell tiers, subclasses and resources were designed for ten levels.
Those ten steps are now *ranks*, and each rank spans five levels: rank N starts at level
5×(N−1)+1, so what used to come at level 3 (a subclass) arrives at level 11 and what came
at level 5 (a second attack) at level 21. Levels inside a rank give a fifth of a rank's
hit points each, and card and foe strength grow smoothly with ``span`` (a rank count
with fractions).

XP: hours to reach level L ≈ 100 × ((L−1)/99)², about 100 hours of active play from 1 to
100, so level 50 comes at about 25 hours. With a quadratic curve each fight
is worth about the same XP at every level; fights simply take more of them as you rise.
Levels 51-100 (ranks 11-20) add hit points and card strength; class data stops at rank 10
(``class_rank``).
"""

from __future__ import annotations

LEVELS_PER_RANK = 5
MAX_LEVEL = 100
POWER_MAX = 150  # foes and gear on Endgame continents (app/play/tiers.py) grow past the hero cap
FULL_LEVEL = 100
CLASS_RANKS = 10  # classes, abilities, spell tiers and subclasses are written for ranks 1-10
XP_STEP = 70  # keep the introductory levels intact
HOURS_TO_FULL = 100


def rank(level: int) -> int:
    """The rank of a level: 1-10 for levels 1-50, 11-20 for 51-100."""
    return (max(1, int(level)) - 1) // LEVELS_PER_RANK + 1


def class_rank(level: int) -> int:
    """The rank a class's own data is read at: past level 50 (rank 10) a hero keeps
    growing in hit points and card strength, but their class has nothing new to give."""
    return min(CLASS_RANKS, rank(level))


def span(level: int) -> float:
    """Rank with fractions: 1.0 at level 1, 1.2 at level 2, 20.8 at level 100."""
    return 1 + (max(1, int(level)) - 1) / LEVELS_PER_RANK


def first_level(rank_: int) -> int:
    """The level a rank starts at: rank 3 → level 11."""
    return LEVELS_PER_RANK * (max(1, int(rank_)) - 1) + 1


def xp_for(level: int) -> int:
    """Total XP needed to reach this level."""
    # Preserve early unlocks and taper the remaining cost to two thirds
    # of the original cap. Keep existing earned XP on older saves.
    n = max(0, int(level) - 1)
    discount = XP_STEP * (MAX_LEVEL - 1)**2 / (3 * (MAX_LEVEL - 6)**2)
    return XP_STEP * n**2 - round(discount * max(0, n - 5)**2)


# XP to reach each level, index 0 = level 1.
XP_TABLE = [xp_for(lv) for lv in range(1, MAX_LEVEL + 1)]


def hours_to(level: int) -> float:
    """Roughly how many hours of active play reaching this level takes."""
    return HOURS_TO_FULL * xp_for(level) / xp_for(FULL_LEVEL)


def share_of_rank(total: int, level: int) -> int:
    """A rank's worth of something (hit points) handed out over its five levels: what the
    level-up to ``level`` adds. The five shares add up to ``total`` exactly."""
    step = (max(1, int(level)) - 2) % LEVELS_PER_RANK  # 0..4 within the rank being filled
    base, extra = divmod(int(total), LEVELS_PER_RANK)
    return base + (1 if step < extra else 0)
