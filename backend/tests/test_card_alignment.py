"""Rework stage 8: alignment as card tags, one base ruleset, HP on the card scale."""

import random

from app.play.cards import alignment as algn
from app.play.cards import recipes as rcp
from app.play.cards import rewards
from app.rules.character import CARD_HP_SCALE
from app.worldgen.settings import WorldSettings
from tests.balance import hero


def test_cards_lean_by_what_they_do():
    heal = {"target": "ally", "effects": [{"do": "heal", "amount": 5}]}
    pay = {"target": "foe", "hp_cost": 3, "effects": [{"do": "damage", "amount": 9}]}
    wall = {"target": "self", "keywords": ["keep"], "effects": [{"do": "guard", "amount": 5}]}
    wild = {"target": "all_foes", "x": True, "keywords": ["risky"], "effects": [{"do": "damage", "amount": 3}]}
    assert algn.leans(heal) == ["good"]
    assert algn.leans(pay) == ["evil"]
    assert algn.leans(wall) == ["lawful"]
    assert algn.leans(wild) == ["chaotic"]
    assert algn.leans({"target": "foe", "effects": [{"do": "damage", "amount": 4}]}) == []
    leaning = [r for r in rcp.NEUTRAL if algn.leans(r)]
    assert len(leaning) >= len(rcp.NEUTRAL) // 2  # most cards say something


def test_offers_favour_cards_that_match_the_hero():
    def share(alignment):
        sheet = hero("martial", 3)
        sheet["alignment"] = alignment
        rng = random.Random(4)
        got = [c for _ in range(150) for c in rewards.offer(sheet, "fight", rng)["cards"]]
        return sum("chaotic" in (c.get("align") or []) for c in got) / len(got)

    assert share("chaotic neutral") > share("lawful neutral") + 0.05
    assert algn.of_hero({"alignment": "true neutral"}) == set()


def test_one_base_ruleset_and_card_scale_hp_from_creation():
    s = WorldSettings(prompt="a world", ruleset="narrative")  # an older world's setting
    assert s.ruleset.value == "5e_like"
    h = hero("martial", 1)
    assert h["hp_scale"] == CARD_HP_SCALE and h["max_hp"] % CARD_HP_SCALE == 0
