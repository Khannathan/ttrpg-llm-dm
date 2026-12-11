"""Gimmicks 5 to 16 (Stances through Devotion) each do what their text says in a fight."""

import random

from app.play.cards import catalog as cat
from app.play.cards import engine as eng
from app.play.cards import gimmicks as gm
from app.play.cards import recipes as rcp


def fight(gid, hand, specs=None, hp=80, level=5, seed=4):
    rng = random.Random(seed)
    h = eng.hero("Mira Vale", hp, hp, [rcp.build("n.heavy-swing", level) for _ in range(10)], level=level, gimmick=gid)
    b = eng.start_battle(rng, [h], specs or [{"name": "Ogre", "threat": "boss"}])
    h = eng.get(b, "pc")
    h["hand"] = [cat.copy_card(rcp.build(k, level) if isinstance(k, str) else k) for k in hand]
    h["actions"] = 10
    for f in eng.foes(b):
        f["guard"] = 0
    return b, rng, h


def play(b, rng, h, key, target=None):
    c = next(c for c in h["hand"] if c["key"] == key)
    if target is None and c["target"] in ("foe", "row"):
        target = eng.foes(b)[0]["id"]
    return eng.play_card(b, rng, h["id"], c["uid"], target)


def foe(b):
    f = eng.foes(b)[0]
    f["guard"] = 0
    return f


def strike(n=10):
    return cat.card("t:strike", "Strike", "attack", 1, "foe", [{"do": "damage", "amount": n}])


def me(b):
    return next(v for v in eng.view(b, "pc")["fighters"] if v["id"] == "pc")


def test_fury_stance_hits_harder_than_calm_and_switching_pays():
    b, rng, h = fight("stances", [strike(), strike(), "stances.fierce-step", "stances.centering-breath"])
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "t:strike")
    calm = hp - f["hp"]
    hand = len(h["hand"])
    play(b, rng, h, "stances.fierce-step")
    assert gm.state(h)["stance"] == "fury" and len(h["hand"]) >= hand - 1  # drew a card on the switch
    f["guard"], hp = 0, f["hp"]
    play(b, rng, h, "t:strike")
    assert hp - f["hp"] > calm
    h["guard"] = 0
    play(b, rng, h, "stances.centering-breath")
    assert gm.state(h)["stance"] == "calm" and h["guard"] > 0
    assert me(b)["gimmick"]["kind"] == "toggle"


def test_heat_builds_hits_harder_when_hot_vents_and_overheats_without_killing():
    b, rng, h = fight("heat", [strike(), strike(), "heat.blowout"])
    s = gm.state(h)
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "t:strike")
    cold = hp - f["hp"]
    assert s["heat"] == 1
    s["heat"] = 6
    f["guard"], hp = 0, f["hp"]
    play(b, rng, h, "t:strike")
    assert hp - f["hp"] > cold
    f["guard"], hp = 0, f["hp"]
    play(b, rng, h, "heat.blowout")
    assert hp - f["hp"] > 0 and s["heat"] <= 1
    s["heat"], h["hp"] = 10, 2
    gm.get("heat").end_turn(b, h, rng)
    assert s["heat"] == 0 and h["hp"] >= 1


def test_blood_price_counts_hp_paid_and_hits_harder_when_low():
    b, rng, h = fight("blood", [strike(), strike(), "blood.blood-edge"])
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "t:strike")
    healthy = hp - f["hp"]
    h["hp"] = h["max_hp"] // 3
    f["guard"], hp = 0, f["hp"]
    play(b, rng, h, "t:strike")
    assert hp - f["hp"] > healthy
    before = h["hp"]
    play(b, rng, h, "blood.blood-edge")
    assert h["hp"] < before and gm.state(h)["paid"] > 0


def test_fury_grows_when_hurt_and_rampage_spends_it():
    b, rng, h = fight("fury", ["fury.rampage"])
    f = foe(b)
    h["guard"] = 2
    eng._hit(b, f, h, 10)
    assert gm.state(h)["fury"] == 3  # hurt, and the Guard broke
    hp = f["hp"]
    play(b, rng, h, "fury.rampage")
    assert f["hp"] < hp and gm.state(h)["fury"] == 0


def test_rot_creeps_from_a_fallen_foe_onto_another():
    b, rng, h = fight("rot", [], specs=[{"name": "Rat", "threat": "standard"}, {"name": "Rat", "threat": "standard"}])
    a, other = eng.foes(b)[:2]
    a["statuses"]["poisoned"] = 6
    a["hp"] = 0
    eng._down(b, a)
    assert other["statuses"].get("poisoned", 0) == 3


def test_blades_are_made_sharpened_and_counted():
    b, rng, h = fight("blades", ["blades.draw-steel", "blades.whetstone", "blades.fan-of-knives"])
    play(b, rng, h, "blades.draw-steel")
    blades = [c for c in h["hand"] if c["key"] == "token:blade"]
    assert len(blades) == 2 and blades[0]["cost"] == 0
    play(b, rng, h, "blades.whetstone")
    assert gm.state(h)["sharp"] > 0
    assert gm.get("blades").count(b, h, "blades") == 3
    f = foe(b)
    hp = f["hp"]
    base = blades[0]["effects"][0]["amount"]
    play(b, rng, h, "token:blade")
    assert hp - f["hp"] >= base + gm.state(h)["sharp"] - 1


def test_a_rite_finishes_later_and_hasten_brings_it_closer():
    b, rng, h = fight("rituals", ["rituals.rite-of-ruin", "rituals.quickening"])
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "rituals.rite-of-ruin")
    assert f["hp"] == hp and gm.state(h)["rites"][0]["left"] == 2
    play(b, rng, h, "rituals.quickening")
    assert gm.state(h)["rites"][0]["left"] == 1
    gm.get("rituals").start_turn(b, h, rng)
    assert f["hp"] < hp and not gm.state(h)["rites"]


def test_glyphs_act_each_turn_end_and_unleash_fires_them_now():
    b, rng, h = fight("glyphs", ["glyphs.spark-glyph", "glyphs.unleash"])
    f = foe(b)
    play(b, rng, h, "glyphs.spark-glyph")
    hp = f["hp"]
    play(b, rng, h, "glyphs.unleash")
    assert f["hp"] < hp
    f["guard"], hp = 0, f["hp"]
    gm.get("glyphs").end_turn(b, h, rng)
    assert f["hp"] < hp and gm.state(h)["glyphs"][0]["left"] == 2
    assert me(b)["gimmick"]["kind"] == "slots"


def test_fate_dice_are_rolled_spent_and_rerolled():
    b, rng, h = fight("dice", ["dice.loaded-strike", "dice.roll-again"])
    gm.state(h)["dice"] = [1, 2, 6]
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "dice.loaded-strike")
    assert f["hp"] < hp and gm.state(h)["dice"] == [1, 2]
    play(b, rng, h, "dice.roll-again")
    assert len(gm.state(h)["dice"]) == 2
    gm.get("dice").start_turn(b, h, rng)
    assert len(gm.state(h)["dice"]) == 3 and me(b)["gimmick"]["kind"] == "dice"


def test_foretold_cards_hit_harder():
    b, rng, h = fight("omens", [strike(), "omens.glimpse"])
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "t:strike")
    plain = hp - f["hp"]
    h["draw"].insert(0, strike())
    play(b, rng, h, "omens.glimpse")
    assert h["draw"][0].get("_foretold")
    h["hand"].append(h["draw"].pop(0))
    f["guard"], hp = 0, f["hp"]
    play(b, rng, h, "t:strike")
    assert hp - f["hp"] > plain
    assert me(b)["gimmick"]["kind"] == "peek"


def test_a_full_wild_gauge_changes_shape_and_adds_a_maul():
    b, rng, h = fight("wild", ["wild.call-of-the-wild", "wild.call-of-the-wild", "wild.call-of-the-wild"])
    for _ in range(3):
        play(b, rng, h, "wild.call-of-the-wild")
    s = gm.state(h)
    assert s["form"] == 2 and s["wild"] == 0
    assert any(c["key"] == "token:maul" for c in h["hand"])
    gm.get("wild").end_turn(b, h, rng)
    gm.get("wild").end_turn(b, h, rng)
    assert not s["form"]


def test_radiance_makes_cards_happen_twice():
    b, rng, h = fight("devotion", [strike(), strike()])
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "t:strike")
    once = hp - f["hp"]
    gm.state(h)["radiant"] = 1
    f["guard"], hp = 0, f["hp"]
    play(b, rng, h, "t:strike")
    assert hp - f["hp"] >= 2 * once - 1
    assert gm.state(h)["radiant"] == 0
