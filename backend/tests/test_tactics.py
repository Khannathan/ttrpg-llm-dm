"""The foe tables card fights draw on: specials picked from a foe's words, and morale."""

import random

from app.play import tactics as tac


def test_specials_come_from_the_attack_words():
    rng = random.Random(1)
    assert tac.pick_special(rng, "elite", "a venomous bite", "", 1)["key"] == "venom"
    assert tac.pick_special(rng, "elite", "a sticky web", "", 1)["condition"] == "restrained"
    breath = tac.pick_special(rng, "boss", "fire breath", "", 6)
    assert breath["kind"] == "active" and breath["dice"] == tac.breath_dice("boss", 6)
    assert tac.pick_special(rng, "minion", "a venomous bite", "", 1) is None
    # Elites and bosses always get something, even from plain words.
    assert tac.pick_special(rng, "boss", "a sword", "", 1) is not None


def test_a_fallen_leader_makes_foes_easier_to_break():
    assert tac.morale_dc(True) > tac.morale_dc(False)
