"""Balance guard rails: a lone hero should usually win ordinary fights at every level, a
boss should be a real threat, and the difficulty setting should move the odds."""

import pytest

from tests.balance import BOSS, ORDINARY, win_rate

ROLES = ["martial", "skirmisher", "caster", "support", "hybrid"]


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("level", [1, 4, 7, 10])
def test_ordinary_fights_are_usually_won(role, level):
    rate = win_rate(role, level, fights=120, encounters=ORDINARY)
    assert rate >= 0.65, f"{role} L{level} wins only {rate:.0%}"


@pytest.mark.parametrize("role", ["martial", "skirmisher", "caster"])
def test_a_lone_boss_is_dangerous_but_beatable(role):
    rate = win_rate(role, 10, fights=120, encounters=BOSS)
    assert 0.15 <= rate <= 0.9, f"{role} beats the boss {rate:.0%} of the time"


def test_difficulty_moves_the_odds():
    story = win_rate("skirmisher", 4, fights=90, difficulty="story")
    normal = win_rate("skirmisher", 4, fights=90)
    hard = win_rate("skirmisher", 4, fights=90, difficulty="hard")
    assert story >= normal > hard


@pytest.mark.parametrize("role", ["martial", "skirmisher", "hybrid"])
@pytest.mark.parametrize("level", [3, 7])
def test_an_empty_pool_still_wins_ordinary_fights(role, level):
    """Technique points are for the hard fights; running dry shouldn't doom an easy one."""
    rate = win_rate(role, level, fights=90, encounters=ORDINARY, pool_left=0)
    assert rate >= 0.65, f"{role} L{level} with no pool wins only {rate:.0%}"


@pytest.mark.parametrize("role", ["martial", "skirmisher"])
def test_saving_the_pool_for_a_boss_pays_off(role):
    full = win_rate(role, 10, fights=120, encounters=BOSS)
    empty = win_rate(role, 10, fights=120, encounters=BOSS, pool_left=0)
    assert full >= empty + 0.1, f"{role}: a full pool ({full:.0%}) should beat an empty one ({empty:.0%})"
