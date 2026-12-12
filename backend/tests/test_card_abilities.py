"""Card-native abilities: each ability scales its own cards and brings one fight stat;
armour and saving throws are fight stats too."""

import random

from app.play.cards import abilities as cab
from app.play.cards import decks
from app.play.cards import engine as eng
from tests.balance import hero


def _sheet(**mods):
    s = hero("martial", 3)
    s["knacks"] = {}  # level-up knacks would add on top
    for a, m in mods.items():
        s["abilities"][a]["mod"] = m
    return s


def test_each_point_adds_six_percent_and_a_blow_at_least_one():
    s = _sheet(STR=5, CON=0)
    big = {"key": "weapon:heavy:smash", "effects": [{"do": "damage", "amount": 50}], "target": "foe", "source": ""}
    small = {"key": "weapon:heavy:jab", "effects": [{"do": "damage", "amount": 4}], "target": "foe", "source": ""}
    cab.apply(big, s)
    cab.apply(small, s)
    assert big["ability"] == "STR" and big["effects"][0]["amount"] == 65  # 50 * 1.30
    assert small["effects"][0]["amount"] == 9  # at least +1 a point
    again = cab.apply(big, s)  # never twice
    assert again["effects"][0]["amount"] == 65
    weak = cab.apply({"key": "x", "effects": [{"do": "damage", "amount": 50}], "target": "foe"}, _sheet(STR=-2, DEX=-2))
    assert weak["effects"][0]["amount"] == 44


def test_cards_answer_to_the_ability_their_kind_calls_for():
    s = _sheet(STR=1, DEX=4)
    s["class_role"] = "martial"
    assert cab.tag({"key": "guard:armor", "effects": [{"do": "guard", "amount": 5}]}, s) == "CON"
    assert cab.tag({"key": "ability:x", "effects": [{"do": "heal", "amount": 5}], "target": "ally"}, s) == "WIS"
    assert cab.tag({"key": "ability:y", "effects": [{"do": "draw", "n": 2}], "target": "self"}, s) == "INT"
    assert cab.tag({"key": "ability:z", "effects": [{"do": "damage", "amount": 5}], "target": "foe"}, s) == "DEX"
    deck = decks.build_deck(s)
    assert all(c.get("ability") in cab.ABILITIES for c in deck)


def test_armour_saves_and_abilities_become_fight_stats():
    s = _sheet(STR=4, DEX=3, INT=6, WIS=2, CHA=5)
    s["armor_class"] = 20
    s["saving_throws"] = {"STR": 6, "DEX": 3, "CON": 2, "INT": 6, "WIS": 2, "CHA": 5}
    st = cab.stats(s)
    assert st["armor"] == 0.06 and st["brawn"] == 0.04 and st["evasion"] == 0.03
    assert st["insight"] == 1 and st["resolve"] == 0.04 and st["presence"] == 0.2
    f = {"stats": st}
    assert cab.resist_chance(f, "prone") == 0.24  # Strength save
    assert cab.resist_chance(f, "poisoned") == 0.08  # Constitution save
    rows = cab.describe(s)
    assert [r["ability"] for r in rows] == list(cab.ABILITIES) and rows[0]["card_bonus"] == 24


def test_a_save_can_shake_off_a_status_and_the_intent_shows_the_chance():
    s = _sheet(STR=3)
    s["saving_throws"] = {**s["saving_throws"], "CON": 10}
    h = decks.fighter(s)
    b = eng.start_battle(random.Random(3), [h], [{"name": "Adder", "threat": "standard", "count": 1}])
    me = eng.get(b, "pc")
    foe = next(f for f in b["fighters"] if f["side"] == "foe")
    foe["intent"] = {"kind": "attack", "amount": 3, "target": "pc", "status": "poisoned", "stacks": 2}
    view = eng.view(b, "pc")
    shown = next(f for f in view["fighters"] if f["side"] == "foe")
    assert shown["resist"] == {"status": "poisoned", "save": "CON", "chance": 40}
    stuck = [eng._afflict(b, foe, me, "poisoned", 1) for _ in range(60)]
    assert 0 < stuck.count(False) < 60  # shaken off sometimes, not always
    assert any(e["type"] == "resist" for e in b["log"])
