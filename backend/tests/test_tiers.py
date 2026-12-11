"""Continent levels and Endgame (app/play/tiers.py)."""

from app.play import grind as grd
from app.play import tiers
from app.play.cards import catalog as cat
from app.rules import items as itm


def test_levels_are_split_over_the_continents():
    assert tiers.ranges(1) == [(1, 100)]
    assert tiers.ranges(3) == [(1, 33), (34, 67), (68, 100)]
    assert tiers.ranges(2, endgame=1) == [(1, 100), (101, 150)]  # one normal continent keeps 1-100
    assert tiers.ranges(4, endgame=2) == [(1, 50), (51, 100), (101, 125), (126, 150)]
    assert tiers.ranges(1, endgame=2) == [(1, 100)]  # never every continent Endgame
    for n in range(1, 7):
        for e in range(3):
            rows = tiers.ranges(n, e)
            assert len(rows) == n and rows[0][0] == 1
            assert all(a[1] + 1 == b[0] for a, b in zip(rows, rows[1:]))  # no gaps, no overlaps


def test_a_region_gets_its_dangers_share():
    assert tiers.split(1, 100, 1) == (1, 20) and tiers.split(1, 100, 5) == (81, 100)
    assert tiers.split(34, 67, 1)[0] == 34 and tiers.split(34, 67, 5)[1] == 67
    assert tiers.split(101, 150, 3) == (121, 130)
    bands = grd.spot_bands(34, 40, 3, [7, 6, 5])
    assert all(34 <= a <= b <= 40 for a, b in bands)  # narrow regions get narrower spots


def test_endgame_foes_and_gear_keep_growing():
    assert grd.recommended_cp(125) > grd.recommended_cp(100) > grd.recommended_cp(99)
    assert grd.recommended_cp(150) > grd.recommended_cp(125)
    assert grd.reference_hp(150) > grd.reference_hp(100)
    assert cat.power(150) > cat.power(100)
    item = itm.make_item("longsword", "Starfall", "epic", level=140)
    assert item["level"] == 100 and item["power"] == 140  # worn at 100, stronger than level-100 gear
    plain = itm.make_item("longsword", "Steel", "epic", level=100)
    assert "power" not in plain and cat.rarity_factor(item) > cat.rarity_factor(plain)


class _Store:
    def __init__(self, n, e, cont):
        self.meta = {"settings": {"continents": n, "endgame_continents": e}}
        self.cont = cont

    def get_meta(self, k):
        return self.meta.get(k)

    def get_hexes(self, cells):
        return [{"region_id": "r"}]

    def get_entity(self, _):
        return {"data": {"continent": self.cont, "danger_level": 2}}


def test_travel_foes_stay_inside_the_continents_levels():
    assert tiers.travel_level(_Store(1, 0, 0), 40, [0, 0]) is None  # one continent: the party's level
    assert tiers.travel_level(_Store(3, 0, 0), 60, [0, 0]) == 33
    assert tiers.travel_level(_Store(3, 0, 2), 20, [0, 0]) == 68
    assert tiers.travel_level(_Store(2, 1, 1), 100, [0, 0]) == 101
    assert tiers.is_endgame(_Store(2, 1, 1), 1) and not tiers.is_endgame(_Store(2, 1, 1), 0)
