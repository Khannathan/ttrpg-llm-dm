"""The mechanic library (cards/blocks.py) and the neutral recipes (cards/recipes.py): every
recipe sits on the value curve at every level, and every block does what its text says."""

import copy
import json
import random

import pytest

from app.play.cards import blocks as blk
from app.play.cards import catalog as cat
from app.play.cards import engine as eng
from app.play.cards import policy
from app.play.cards import recipes as rcp
from app.play.cards import statuses as st

RARITIES = cat.RARITY_ORDER


# ---- the library is on the curve -------------------------------------------------------------


def test_there_are_well_over_a_hundred_neutral_recipes_with_unique_keys():
    keys = [r["key"] for r in rcp.NEUTRAL]
    assert len(keys) >= 120
    assert len(set(keys)) == len(keys)
    assert {r["rarity"] for r in rcp.NEUTRAL} == {"common", "uncommon", "rare"}


@pytest.mark.parametrize("level", [1, 2, 5, 11, 25, 37, 50, 75, 100])
def test_every_recipe_sits_on_the_curve_at_every_level_and_rarity(level):
    for r in rcp.NEUTRAL:
        for rarity in RARITIES[RARITIES.index(r["rarity"]):]:
            c = rcp.build(r, level, rarity)
            assert cat.check(c, level) == [], (r["key"], level, rarity, cat.card_text(c))


def test_every_recipe_reads_cleanly_and_saves_as_json():
    for r in rcp.NEUTRAL:
        c = rcp.build(r, 10)
        text = cat.card_text(c)
        assert text and "{" not in text and "None" not in text, (r["key"], text)
        assert json.loads(json.dumps(c)) == c


def test_rarer_copies_hit_harder_and_cards_grow_with_level():
    def dmg(c):
        return sum(e["amount"] for e in c["effects"] if e["do"] == "damage")

    assert dmg(rcp.build("n.heavy-swing", 10, "epic")) > dmg(rcp.build("n.heavy-swing", 10, "common"))
    assert dmg(rcp.build("n.heavy-swing", 50)) > dmg(rcp.build("n.heavy-swing", 1))
    hp1 = rcp.build("n.reckless-charge", 1)["hp_cost"]
    assert rcp.build("n.reckless-charge", 50)["hp_cost"] > hp1


def test_the_checker_catches_misused_blocks():
    bad = cat.card("t", "T", "attack", 1, "foe", [{"do": "damage", "amount": 4, "if": "whenever"}])
    assert any("condition" in p for p in cat.check(bad))
    bad = cat.card("t", "T", "gambit", 1, "self", [{"do": "create", "card": "dragon", "n": 1}])
    assert any("token" in p for p in cat.check(bad))
    bad = cat.card("t", "T", "attack", 1, "foe", [{"do": "damage", "amount": 4}], ["unplayable"])
    assert any("Unplayable" in p for p in cat.check(bad))
    bad = cat.card("t", "T", "gambit", 1, "self", [{"do": "next_turn", "effects": [{"do": "discard", "n": 1}]}])
    assert any("next turn" in p for p in cat.check(bad))
    big = cat.card("t", "T", "attack", 0, "foe", [{"do": "damage", "amount": 6}])
    big["x"] = True
    assert cat.check(big) == []  # 6 damage a point of X is fair
    big["effects"][0]["amount"] = 15
    assert any("too strong" in p for p in cat.check(big))


def test_conditions_and_prices_count():
    plain = cat.card("t", "T", "attack", 1, "foe", [{"do": "damage", "amount": 6}])
    cond = cat.card("t", "T", "attack", 1, "foe", [{"do": "damage", "amount": 6, "if": "wounded"}])
    assert cat.value(cond) < cat.value(plain)
    hp = copy.deepcopy(plain)
    hp["hp_cost"] = 3
    assert cat.value(hp) < cat.value(plain)
    pierce = copy.deepcopy(plain)
    pierce["keywords"] = ["pierce"]
    assert cat.value(pierce) > cat.value(plain)


# ---- the blocks in a fight ------------------------------------------------------------------


def card(effects, target="self", cost=1, kws=(), **extra):
    c = cat.card("t:x", "Test", "gambit", cost, target, effects, list(kws))
    c.update(extra)
    return c


def strike(n=6, **kw):
    return cat.card("t:strike", "Strike", "attack", 1, "foe", [{"do": "damage", "amount": n}], **kw)


def fight(hand, deck=None, specs=None, hp=40, seed=3):
    rng = random.Random(seed)
    h = eng.hero("Mira", hp, hp, deck or [strike() for _ in range(10)])
    b = eng.start_battle(rng, [h], specs or [{"name": "Bandit", "threat": "standard"}])
    h = eng.get(b, "pc")
    h["hand"] = [cat.copy_card(c) for c in hand]
    return b, rng, h


def play(b, rng, h, i=0, target=None):
    c = h["hand"][i]
    if target is None and c["target"] in ("foe", "row"):
        target = eng.foes(b)[0]["id"]
    return eng.play_card(b, rng, h["id"], c["uid"], target)


def test_conditions_only_fire_when_true():
    c = card([{"do": "damage", "amount": 5}, {"do": "damage", "amount": 50, "if": "foe_has", "if_status": "poisoned"}], "foe")
    b, rng, h = fight([c, copy.deepcopy(c)])
    f = eng.foes(b)[0]
    f["guard"] = 0
    before = f["hp"]
    play(b, rng, h)
    assert before - f["hp"] == 5
    f["statuses"]["poisoned"] = 2
    play(b, rng, h)
    assert f["hp"] <= 0 or before - f["hp"] >= 55


def test_first_and_third_card_conditions_and_scaling_with_cards_played():
    first = card([{"do": "damage", "amount": 3, "if": "first"}], "foe", cost=0)
    scaled = card([{"do": "damage", "amount": 1, "scale": {"of": "played", "per": 4}}], "foe", cost=0)
    b, rng, h = fight([first, scaled, copy.deepcopy(first)], specs=[{"name": "Ogre", "threat": "boss"}])
    f = eng.foes(b)[0]
    f["guard"] = 0
    hp = f["hp"]
    play(b, rng, h)  # first card: 3
    assert hp - f["hp"] == 3
    hp = f["hp"]
    play(b, rng, h)  # 1 + 4 x 1 card played before it
    assert hp - f["hp"] == 5
    hp = f["hp"]
    play(b, rng, h)  # not first any more: nothing
    assert hp == f["hp"]


def test_guard_scaling_pierce_and_drain():
    slam = card([{"do": "damage", "amount": 0, "scale": {"of": "guard", "per": 1}}], "foe")
    b, rng, h = fight([slam])
    h["guard"] = 9
    f = eng.foes(b)[0]
    f["guard"] = 0
    hp = f["hp"]
    play(b, rng, h)
    assert hp - f["hp"] == 9
    pierce = strike(8, keywords=["pierce", "drain"])
    b, rng, h = fight([pierce], hp=40)
    h["hp"] = 20
    f = eng.foes(b)[0]
    f["guard"] = 50
    hp = f["hp"]
    play(b, rng, h)
    assert hp - f["hp"] == 8 and f["guard"] == 50
    assert h["hp"] == 24


def test_x_cards_spend_every_action_and_multiply():
    x = card([{"do": "damage", "amount": 4}], "foe", cost=0, x=True)
    b, rng, h = fight([x], specs=[{"name": "Ogre", "threat": "boss"}])
    f = eng.foes(b)[0]
    f["guard"] = 0
    hp = f["hp"]
    assert eng.cost_of(h, h["hand"][0]) == 3
    play(b, rng, h)
    assert h["actions"] == 0 and hp - f["hp"] == 12


def test_hp_cost_is_paid_and_blocks_play_when_too_low():
    c = strike(10)
    c["hp_cost"] = 5
    b, rng, h = fight([c, copy.deepcopy(c)])
    play(b, rng, h)
    assert h["hp"] == 35
    h["hp"] = 5
    assert eng.playable(b, h, h["hand"][0]) == (False, "Not enough HP to pay for it")


def test_create_retrieve_scry_and_discard():
    b, rng, h = fight([card([{"do": "create", "card": "spark", "n": 2, "to": "hand"}], cost=0)])
    play(b, rng, h)
    assert [c["name"] for c in h["hand"]] == ["Spark", "Spark"]
    assert all(c["cost"] == 0 and "fade" in c["keywords"] for c in h["hand"])

    b, rng, h = fight([card([{"do": "retrieve", "n": 1}], cost=0)])
    big = strike(20)
    big["cost"] = 2
    h["discard"] = [strike(), big]
    play(b, rng, h)
    assert h["hand"][0]["uid"] == big["uid"]

    b, rng, h = fight([card([{"do": "scry", "n": 3}], cost=0)])
    h["draw"] = [cat.junk("wound"), strike(), cat.junk("daze"), strike()]
    play(b, rng, h)
    assert [c["type"] for c in h["draw"]] == ["attack", "attack"]
    assert len([c for c in h["discard"] if c["type"] == "junk"]) == 2

    sly = strike(7, keywords=["sly"])
    b, rng, h = fight([card([{"do": "discard", "n": 1}], cost=0), sly])
    f = eng.foes(b)[0]
    f["guard"] = 0
    hp = f["hp"]
    sly_uid = h["hand"][1]["uid"]
    play(b, rng, h)
    assert sly_uid in [c["uid"] for c in h["discard"]]
    assert hp - f["hp"] == 7  # it played itself


def test_cost_down_next_turn_keep_hand_and_replay():
    b, rng, h = fight([card([{"do": "cost_down", "n": 1}], cost=0), strike()])
    play(b, rng, h)
    assert eng.cost_of(h, h["hand"][0]) == 0
    eng.end_turn(b, rng, h["id"])
    assert all("_discount" not in c for c in h["hand"] + h["discard"] + h["draw"])

    b, rng, h = fight([card([{"do": "next_turn", "effects": [{"do": "guard", "amount": 7}, {"do": "draw", "n": 1}]}])])
    play(b, rng, h)
    h["hp"] = h["max_hp"] = 999
    eng.end_turn(b, rng, h["id"])
    assert b["status"] == "active" and h["guard"] >= 7 and len(h["hand"]) == 6

    b, rng, h = fight([card([{"do": "keep_hand"}], cost=0), strike(), strike()])
    play(b, rng, h)
    kept = {c["uid"] for c in h["hand"]}
    eng.end_turn(b, rng, h["id"])
    assert kept <= {c["uid"] for c in h["hand"]}

    b, rng, h = fight([strike(), card([{"do": "replay"}])])
    play(b, rng, h)
    play(b, rng, h)
    assert h["hand"][-1]["name"] == "Strike" and h["hand"][-1]["cost"] == 0 and "fade" in h["hand"][-1]["keywords"]


def test_detonate_multiply_spread_strip_and_shove():
    specs = [{"name": "Wolf", "threat": "standard"}, {"name": "Wolf", "threat": "standard"}]
    b, rng, h = fight([card([{"do": "multiply", "status": "poisoned", "times": 2}], "foe"),
                       card([{"do": "spread", "status": "poisoned"}], "foe"),
                       card([{"do": "detonate", "status": "poisoned", "per": 2}], "foe", cost=0)], specs=specs)  # fmt: skip
    a, other = eng.foes(b)
    a["statuses"]["poisoned"] = 3
    play(b, rng, h, target=a["id"])
    assert a["statuses"]["poisoned"] == 6
    play(b, rng, h, target=a["id"])
    assert other["statuses"]["poisoned"] == 6
    a["guard"] = 100
    hp = a["hp"]
    play(b, rng, h, target=a["id"])
    assert "poisoned" not in a["statuses"] and hp - a["hp"] == min(hp, 12)

    b, rng, h = fight([card([{"do": "strip_guard"}, {"do": "shove"}], "foe")])
    f = eng.foes(b)[0]
    f["guard"], row = 9, f["row"]
    play(b, rng, h)
    assert f["guard"] == 0 and f["row"] != row


def test_echo_recycle_volatile_and_charge():
    echo = strike(8, keywords=["echo"])
    b, rng, h = fight([echo])
    play(b, rng, h)
    h["hp"] = h["max_hp"] = 999
    eng.end_turn(b, rng, h["id"])
    copy_ = next(c for c in h["hand"] if c["name"].endswith("(echo)"))
    assert copy_["effects"][0]["amount"] == 4 and "fade" in copy_["keywords"]

    rec = strike(keywords=["recycle"])
    b, rng, h = fight([rec])
    uid = h["hand"][0]["uid"]
    play(b, rng, h)
    assert h["draw"][0]["uid"] == uid

    vol = strike(keywords=["volatile"])
    b, rng, h = fight([vol])
    uid = h["hand"][0]["uid"]
    h["hp"] = h["max_hp"] = 999
    eng.end_turn(b, rng, h["id"])
    assert uid in [c["uid"] for c in h["faded"]]

    ch = strike(5, keywords=["charge"])
    b, rng, h = fight([ch])
    uid = h["hand"][0]["uid"]
    h["hp"] = h["max_hp"] = 999
    eng.end_turn(b, rng, h["id"])
    held = next(c for c in h["hand"] if c["uid"] == uid)
    assert held["effects"][0]["amount"] > 5
    play(b, rng, h, i=h["hand"].index(held))
    assert next(c for c in h["discard"] if c["uid"] == uid)["effects"][0]["amount"] == 5


def test_triggers_on_draw_fade_and_held_junk():
    burn = cat.junk("burn")
    b, rng, h = fight([burn])
    h["hp"] = 40
    eng.end_turn(b, rng, h["id"])
    assert any(e["type"] == "tick" and e["status"] == "price" for e in b["log"])

    fatigue = cat.junk("fatigue")
    b, rng, h = fight([])
    h["draw"] = [fatigue] + h["draw"]
    eng._draw(h, 1, rng, b)
    assert h["actions"] == 2

    hex_ = cat.junk("hex")
    assert hex_["on"]["draw"][0]["status"] == "frightened"
    b, rng, h = fight([])
    h["draw"] = [hex_] + h["draw"]
    eng._draw(h, 1, rng, b)
    assert h["statuses"].get("frightened")

    last = card([{"do": "guard", "amount": 3}], kws=["fade"], on={"fade": [{"do": "ward", "amount": 4}]})
    b, rng, h = fight([last])
    play(b, rng, h)
    assert h["ward"] == 4

    trail = rcp.build("n.ember-trail", 1)
    b, rng, h = fight([])
    h["draw"] = [trail] + h["draw"]
    eng._draw(h, 1, rng, b)
    assert eng.foes(b)[0]["statuses"].get("burning")


def test_unplayable_junk_and_fade_junk():
    b, rng, h = fight([cat.junk("wound"), card([{"do": "fade_junk"}], cost=0)])
    assert eng.playable(b, h, h["hand"][0])[0] is False
    play(b, rng, h, i=1)
    assert not [c for c in h["hand"] if c["type"] == "junk"]


def test_every_junk_card_reads_and_has_a_name():
    for k in blk.JUNK:
        c = cat.junk(k, 20)
        assert c["type"] == "junk" and c["name"] and cat.card_text(c)


def test_invented_statuses_stand_in_for_library_effects():
    defs = {"rot": {**st.BASE["poisoned"], "id": "rot", "name": "Rot", "word": "rotting", "like": "poisoned", "tags": ["debuff"]}}
    c = rcp.build("n.rupture", 5)
    out = st.localize_card(c, defs)
    assert out["effects"][0]["status"] == "rot"
    c = rcp.build("n.execute", 5)
    assert st.localize_card(c, None) is c


# ---- companions play the library ------------------------------------------------------------


@pytest.mark.parametrize("seed", range(4))
def test_companions_play_whole_fights_with_library_decks(seed):
    rng = random.Random(seed)
    level = rng.choice([1, 10, 30])
    deck = [rcp.build(rng.choice(rcp.NEUTRAL), level) for _ in range(18)]
    deck += [cat.junk("wound", level), cat.junk("burn", level)]
    h = eng.hero("Tam", 60, 60, deck, uid="c1", controlled="ai", level=level)
    b = eng.start_battle(random.Random(seed), [h], [{"name": "Bandit", "threat": "standard"}, {"name": "Wolf", "threat": "minion"}])
    assert b["status"] in ("victory", "defeat", "fled")
    assert json.loads(json.dumps(b))  # the whole fight still saves


def test_a_loot_scroll_teaches_a_library_card():
    from app.play import loot

    rng = random.Random(4)
    for rarity in ("common", "uncommon", "rare", "epic"):
        s = loot.make_scroll(rng, rarity, 12)
        c = s["card"]
        assert c["key"].startswith("scroll:") and c["rarity"] == rarity
        assert cat.check(c, 12) == []


def test_the_policy_values_library_cards():
    b, _rng, h = fight([card([{"do": "fade_junk"}], cost=0), cat.junk("wound")])
    score, _ = policy._score(b, h, h["hand"][0])
    assert score > 0
