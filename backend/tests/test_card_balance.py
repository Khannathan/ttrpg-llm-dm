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


@pytest.mark.parametrize("role,level", [("caster", 7), ("support", 7), ("martial", 9)])
def test_saving_limited_uses_for_a_boss_pays_off(role, level):
    full = fights(role, level, n=60, encounters=BOSS)
    empty = fights(role, level, n=60, encounters=BOSS, pool_left=0)
    assert full["win"] >= empty["win"] + 0.15, (
        f"{role}: full {full['win']:.0%} vs empty {empty['win']:.0%}"
    )


@pytest.mark.parametrize("size", [2, 4])
def test_a_bigger_party_meets_tougher_foes(size):
    solo = fights("martial", 4, n=40, encounters=ORDINARY)
    party = fights("martial", 4, n=40, encounters=ORDINARY, party=size)
    assert party["win"] >= 0.85
    assert party["rounds"] >= 0.6 * solo["rounds"], "foes should grow with the party"


# ---- the card power pass: levels 1-50, party sizes, rarity, grind spots ---------------


@pytest.mark.parametrize("rank", [1, 5, 10])
@pytest.mark.parametrize("size", [1, 2, 3, 4])
def test_parties_of_every_size_win_ordinary_fights_at_every_level(rank, size):
    r = fights("hybrid", rank, n=24, encounters=ORDINARY, party=size)
    assert r["win"] >= 0.85 and r["rounds"] <= 9, f"party of {size} at rank {rank}: {r}"


@pytest.mark.parametrize("rank", [5, 8])
def test_better_gear_helps_against_a_boss(rank):
    from tests.balance import hero
    from tests.card_balance import geared, run_sheet

    common = run_sheet(geared(hero("martial", rank), "common"), BOSS, n=40)
    rare = run_sheet(geared(hero("martial", rank), "rare"), BOSS, n=40)
    assert rare >= common + 0.1, f"rare {rare:.0%} vs common {common:.0%}"


@pytest.mark.parametrize("role", ["martial", "hybrid"])
@pytest.mark.parametrize("danger", [1, 3, 5])
def test_a_hero_at_a_spots_level_can_grind_it(role, danger):
    from app.play import grind as grd
    from app.rules import levels as lv
    from tests.balance import hero
    from tests.card_balance import grind_run

    rank = lv.rank(grd.band(danger)[1])  # the top of the region's levels
    level = lv.first_level(rank)  # a spot there whose fights match the hero's level
    runs = [grind_run(hero(role, rank), level, fights_max=15, seed=s)[0] for s in range(4)]
    assert sorted(runs)[1] >= 10, f"{role} at a danger {danger} spot: {runs}"


def test_card_power_counts_what_a_deck_does_fight_after_fight():
    """Spell-heavy decks run dry over a run of fights, so their card power mustn't run far
    ahead of the weapon roles' (it did before the balance pass: 482 against 314 at level 41)."""
    from app.play.cards import decks
    from tests.balance import hero

    caster, martial = decks.card_power(hero("caster", 9)), decks.card_power(hero("martial", 9))
    assert caster <= martial * 1.4, (caster, martial)
