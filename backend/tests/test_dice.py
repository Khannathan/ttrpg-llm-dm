import random

import pytest

from app.rules.dice import Dice, DiceError


def test_expressions():
    d = Dice(random.Random(1))
    r = d.roll("2d6+3")
    assert len(r.rolls) == 2 and all(1 <= x <= 6 for x in r.rolls)
    assert r.total == sum(r.rolls) + 3 and r.modifier == 3
    assert d.roll("d20").rolls[0] in range(1, 21)
    assert d.roll("1d8-1").modifier == -1


def test_keep_highest_and_lowest():
    d = Dice(random.Random(3))
    for _ in range(200):
        r = d.roll("4d6kh3")
        assert len(r.kept) == 3 and r.total == sum(sorted(r.rolls)[1:])
        low = d.roll("2d20kl1")
        assert low.total == min(low.rolls)


def test_advantage_and_disadvantage():
    d = Dice(random.Random(5))
    adv = d.d20(modifier=2, advantage=True)
    assert len(adv.rolls) == 2 and adv.total == max(adv.rolls) + 2
    dis = d.d20(disadvantage=True)
    assert dis.total == min(dis.rolls)
    both = d.d20(advantage=True, disadvantage=True)
    assert len(both.rolls) == 1


@pytest.mark.parametrize("bad", ["", "d", "2x6", "0d6", "1000d6", "1d1", "3d6kh4", "1d6+", "rm -rf"])
def test_bad_expressions(bad):
    with pytest.raises(DiceError):
        Dice().roll(bad)
