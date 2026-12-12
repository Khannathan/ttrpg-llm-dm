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


# ---- gimmicks 17 to 28 ------------------------------------------------------------------------


def test_hidden_heroes_are_passed_over_soften_blows_and_strike_harder():
    b, rng, h = fight("shadow", [strike(), "shadow.slip-away", strike()])
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "t:strike")
    seen = hp - f["hp"]
    play(b, rng, h, "shadow.slip-away")
    assert gm.get("shadow").hidden(h)
    assert gm.get("shadow").incoming(b, h, f, 10) == 7
    f["guard"], hp = 0, f["hp"]
    play(b, rng, h, "t:strike")
    assert hp - f["hp"] >= 1.6 * seen - 1 and not gm.get("shadow").hidden(h)


def test_elements_react_when_they_follow_the_right_one():
    b, rng, h = fight("elements", ["elements.frost-shard", "elements.firebolt"])
    f = foe(b)
    play(b, rng, h, "elements.frost-shard")
    assert gm.state(h)["reactions"] == 0
    play(b, rng, h, "elements.firebolt")
    assert gm.state(h)["reactions"] == 1
    assert any(e["type"] == "reaction" and e["reaction"] == "Shatter" for e in b["log"])
    assert f["hp"] < f["max_hp"]


def test_debt_is_paid_in_hp_and_default_turns_it_into_damage():
    b, rng, h = fight("pact", ["pact.dark-loan", "pact.foreclose"])
    actions = h["actions"]
    play(b, rng, h, "pact.dark-loan")
    assert h["actions"] == actions + 1 and gm.state(h)["debt"] == 3  # a free card that gains an Action
    gm.state(h)["debt"] = 6
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "pact.foreclose")
    assert f["hp"] < hp and gm.state(h)["debt"] == 0
    assert any(c["key"] == "junk:regret" for c in h["discard"])
    gm.state(h)["debt"], before = 5, h["hp"]
    gm.get("pact").end_turn(b, h, rng)
    assert before - h["hp"] == 3 and gm.state(h)["debt"] == 2


def test_echoes_come_back_stronger_and_are_counted():
    b, rng, h = fight("echoes", ["echoes.resound"])
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "echoes.resound")
    first = hp - f["hp"]
    echo = h["next_hand"][0]
    h["hand"].append(h["next_hand"].pop())
    f["guard"], hp = 0, f["hp"]
    play(b, rng, h, echo["key"])
    assert hp - f["hp"] > first // 2  # more than a plain half-strength echo
    assert gm.state(h)["echoes"] == 1


def test_a_quarry_takes_more_and_its_fall_moves_the_mark_and_refunds_an_action():
    b, rng, h = fight("quarry", [strike(), strike(), "quarry.mark-the-prey"], specs=[{"name": "Ogre", "threat": "boss"}, {"name": "Rat", "threat": "minion"}])
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "t:strike")
    plain = hp - f["hp"]
    play(b, rng, h, "quarry.mark-the-prey")
    assert gm.state(h)["quarry"] == f["id"]
    f["guard"], hp = 0, f["hp"]
    play(b, rng, h, "t:strike")
    assert hp - f["hp"] > plain
    actions = h["actions"]
    f["hp"] = 0
    eng._down(b, f)
    assert h["actions"] == actions + 1 and gm.state(h)["quarry"] != f["id"]


def test_devices_work_each_turn_end_and_overcharge_works_them_now():
    b, rng, h = fight("constructs", ["constructs.deploy-turret", "constructs.deploy-bulwark", "constructs.power-surge"])
    play(b, rng, h, "constructs.deploy-turret")
    play(b, rng, h, "constructs.deploy-bulwark")
    f = foe(b)
    hp = f["hp"]
    h["guard"] = 0
    play(b, rng, h, "constructs.power-surge")
    assert f["hp"] < hp and h["guard"] > 0
    f["guard"], hp = 0, f["hp"]
    gm.get("constructs").end_turn(b, h, rng)
    assert f["hp"] < hp and len(gm.state(h)["devices"]) == 2


def test_verses_build_the_chorus_which_guards_everyone_and_a_finale_spends_it():
    b, rng, h = fight("verses", ["verses.opening-verse", "verses.quick-refrain", "verses.grand-finale"])
    play(b, rng, h, "verses.opening-verse")
    play(b, rng, h, "verses.quick-refrain")
    assert gm.state(h)["chorus"] == 3  # 1, then 2 for a second Verse in a row
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "verses.grand-finale")
    assert f["hp"] < hp and gm.state(h)["chorus"] == 0
    gm.state(h)["chorus"], h["guard"] = 2, 0
    gm.get("verses").end_turn(b, h, rng)
    assert h["guard"] > 0


def test_a_banner_bearer_joins_and_orders_send_it_to_strike():
    b, rng, h = fight("command", ["command.charge", "command.fall-back"])
    m = eng.get(b, gm.state(h)["squire"])
    assert m["minion"] == "pc"
    f = foe(b)
    hp = f["hp"]
    play(b, rng, h, "command.charge")
    assert f["hp"] < hp
    play(b, rng, h, "command.fall-back")
    assert "taunting" in m["statuses"]


def test_coin_is_spent_earned_from_falling_foes_and_invested():
    b, rng, h = fight("coin", ["coin.hired-blade", "coin.venture"], specs=[{"name": "Ogre", "threat": "boss"}, {"name": "Rat", "threat": "minion"}])
    s = gm.state(h)
    assert s["coin"] == 3
    play(b, rng, h, "coin.hired-blade")
    assert s["coin"] == 1
    rat = eng.foes(b)[1]
    rat["hp"] = 0
    eng._down(b, rat)
    assert s["coin"] == 4
    play(b, rng, h, "coin.venture")
    assert s["coin"] == 1 and s["invested"] == 6
    gm.get("coin").start_turn(b, h, rng)
    assert s["coin"] == 7
    assert "Also costs 2 Coin." in cat.card_text(rcp.build("coin.hired-blade", 5))


def test_momentum_grows_with_same_type_cards_and_resets_on_another():
    b, rng, h = fight("momentum", [strike(), strike(), strike(), "momentum.braced-step"])
    f = foe(b)
    hits = []
    for _ in range(3):
        f["guard"], hp = 0, f["hp"]
        play(b, rng, h, "t:strike")
        hits.append(hp - f["hp"])
    assert hits[2] > hits[0] and gm.state(h)["chain"] == 2
    play(b, rng, h, "momentum.braced-step")
    assert gm.state(h)["chain"] == 0


def test_bulwark_keeps_half_its_guard_and_reflects_blows():
    b, rng, h = fight("bulwark", ["bulwark.mirror-shield"])
    h["guard"] = 20
    eng._start_turn(b, h, rng)
    assert h["guard"] == 10
    play(b, rng, h, "bulwark.mirror-shield")
    f = foe(b)
    hp = f["hp"]
    eng._hit(b, f, h, 5)
    assert f["hp"] < hp


def test_siphon_heals_from_damage_and_overflow_becomes_vigor_for_the_next_blow():
    b, rng, h = fight("siphon", [strike(20), strike(5)])
    f = foe(b)
    h["hp"] = h["max_hp"] - 1
    play(b, rng, h, "t:strike")
    assert h["hp"] == h["max_hp"] and gm.state(h)["vigor"] > 0
    v = gm.state(h)["vigor"]
    f["guard"], hp = 0, f["hp"]
    play(b, rng, h, "t:strike")
    assert hp - f["hp"] >= 5 + v - 1
