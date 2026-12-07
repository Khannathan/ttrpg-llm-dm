"""Balance guard rails for card fights (stage 1 windows; the cards-and-balance pass tightens
them): ordinary fights are usually won in a handful of rounds at every level, a lone boss
is a real threat, difficulty moves the odds, and saving slots and pool points pays off."""

import pytest

from tests.balance import BOSS, ORDINARY
from tests.card_balance import fights

ROLES = ["martial", "skirmisher", "caster", "support", "hybrid"]


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("level", [1, 4, 7, 10])
def test_ordinary_fights_are_won_in_a_handful_of_rounds(role, level):
    r = fights(role, level, n=60, encounters=ORDINARY)
    assert r["win"] >= 0.85, f"{role} L{level} wins only {r['win']:.0%}"
    assert 2 <= r["rounds"] <= 8, (
        f"{role} L{level} fights last {r['rounds']:.1f} rounds"
    )
    assert r["hp_left"] <= 0.95, f"{role} L{level} barely gets scratched"


@pytest.mark.parametrize("role", ROLES)
def test_a_lone_boss_is_dangerous_but_beatable(role):
    r = fights(role, 5, n=60, encounters=BOSS)
    assert 0.1 <= r["win"] <= 0.97, f"{role} beats the boss {r['win']:.0%} of the time"


def test_difficulty_moves_the_odds():
    story = fights("skirmisher", 4, n=60, difficulty="story")
    normal = fights("skirmisher", 4, n=60)
    hard = fights("skirmisher", 4, n=60, difficulty="hard")
    assert story["win"] >= normal["win"] > hard["win"]


@pytest.mark.parametrize("role", ["martial", "caster", "hybrid"])
def test_running_dry_still_wins_ordinary_fights(role):
    r = fights(role, 5, n=60, encounters=ORDINARY, pool_left=0)
    assert r["win"] >= 0.8, f"{role} with nothing left wins only {r['win']:.0%}"


@pytest.mark.parametrize("role", ["martial", "caster", "hybrid"])
def test_saving_slots_and_pool_for_a_boss_pays_off(role):
    full = fights(role, 7, n=60, encounters=BOSS)
    empty = fights(role, 7, n=60, encounters=BOSS, pool_left=0)
    assert full["win"] >= empty["win"] + 0.15, (
        f"{role}: full {full['win']:.0%} vs empty {empty['win']:.0%}"
    )


@pytest.mark.parametrize("size", [2, 4])
def test_a_bigger_party_meets_tougher_foes(size):
    solo = fights("martial", 4, n=40, encounters=ORDINARY)
    party = fights("martial", 4, n=40, encounters=ORDINARY, party=size)
    assert party["win"] >= 0.85
    assert party["rounds"] >= 0.6 * solo["rounds"], "foes should grow with the party"
