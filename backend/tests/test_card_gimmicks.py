"""Class deck gimmicks (cards/gimmicks): every gimmick card sits on the value curve, and each
gimmick does what its text says in a fight and grows between fights."""

import json
import random

import pytest

from app.play.cards import catalog as cat
from app.play.cards import decks
from app.play.cards import engine as eng
from app.play.cards import gimmicks as gm
from app.play.cards import policy
from app.play.cards import recipes as rcp
from app.play.cards.gimmicks import flow as gflow
from app.play.cards.gimmicks import thrall as gthrall
from app.play.cards.gimmicks import tribute as gtribute
from app.rules import sim

RARITIES = cat.RARITY_ORDER
FIRST_FOUR = ("thrall", "tribute", "reckoning", "flow")
ALL = tuple(sorted(gm.REGISTRY))


# ---- the cards are on the curve ------------------------------------------------------------


def test_sixteen_gimmicks_are_registered_with_their_cards():
    assert len(ALL) >= 16
    for gid in ALL:
        g = gm.get(gid)
        assert g and len(g.recipes) >= 12, gid
        assert len(g.starters) == 2 and all(gm.recipe(k) for k in g.starters)
        assert len(g.lanes) >= 2
        assert {r["lane"] for r in g.recipes if r.get("lane")} <= set(g.lanes), gid
    keys = [r["key"] for r in gm.all_recipes()]
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize("level", [1, 5, 25, 50, 100])
def test_every_gimmick_card_sits_on_the_curve(level):
    for r in gm.all_recipes():
        for rarity in RARITIES[RARITIES.index(r["rarity"]):]:
            c = rcp.build(r, level, rarity)
            assert cat.check(c, level) == [], (r["key"], level, rarity, cat.card_text(c))


def test_every_gimmick_card_reads_cleanly_and_saves_as_json():
    for r in gm.all_recipes():
        c = rcp.build(r["key"], 10)
        assert c["gimmick"] == r["gimmick"]
        text = cat.card_text(c)
        assert text and "{" not in text and "None" not in text, (r["key"], text)
        assert json.loads(json.dumps(c)) == c


# ---- fights ----------------------------------------------------------------------------------


def fight(gid, hand, growth=None, specs=None, hp=60, level=5, seed=4):
    rng = random.Random(seed)
    h = eng.hero("Mira Vale", hp, hp, [rcp.build("n.heavy-swing", level) for _ in range(10)], level=level,
                 gimmick=gid, growth=growth)  # fmt: skip
    b = eng.start_battle(rng, [h], specs or [{"name": "Ogre", "threat": "boss"}])
    h = eng.get(b, "pc")
    h["hand"] = [cat.copy_card(rcp.build(k, level) if isinstance(k, str) else k) for k in hand]
    for f in eng.foes(b):
        f["guard"] = 0
    return b, rng, h


def play(b, rng, h, key, target=None):
    c = next(c for c in h["hand"] if c["key"] == key)
    if target is None and c["target"] in ("foe", "row"):
        target = eng.foes(b)[0]["id"]
    return eng.play_card(b, rng, h["id"], c["uid"], target)


def thrall_of(b, h):
    return eng.get(b, gm.state(h)["thrall"])


def test_a_thrall_joins_the_fight_strikes_on_command_and_does_not_lose_it():
    b, rng, h = fight("thrall", ["thrall.rise-and-rend"])
    m = thrall_of(b, h)
    assert m["minion"] == "pc" and m["side"] == "party" and m["max_actions"] == 1
    assert b["fighters"].index(m) == b["fighters"].index(h) + 1
    f = eng.foes(b)[0]
    before = f["hp"]
    play(b, rng, h, "thrall.rise-and-rend")
    assert f["hp"] < before
    m["hp"] = 0
    eng._down(b, m)
    assert b["status"] == "active"  # a fallen thrall is no defeat
    me = next(v for v in eng.view(b, "pc")["fighters"] if v["id"] == "pc")
    assert me["gimmick"]["kind"] == "minion" and me["gimmick"]["fallen"]


def test_feeding_heals_then_grows_the_thrall_and_counts_toward_bond():
    b, rng, h = fight("thrall", ["thrall.feed-the-bond"])
    m = thrall_of(b, h)
    top = m["max_hp"]
    play(b, rng, h, "thrall.feed-the-bond")
    assert m["max_hp"] > top and m["statuses"].get("might") == 1
    assert gm.state(h)["fed"] == 1


def test_a_sacrificed_thrall_hits_through_guard_then_reforms_weaker():
    b, rng, h = fight("thrall", ["thrall.dark-offering"])
    m = thrall_of(b, h)
    f = eng.foes(b)[0]
    f["guard"] = 50
    before, top = f["hp"], m["max_hp"]
    play(b, rng, h, "thrall.dark-offering")
    assert f["hp"] < before and m["hp"] <= 0
    gthrall.Thrall().start_turn(b, h, rng)
    assert m["hp"] == m["max_hp"] == max(1, round(top * gthrall.REFORM_SHARE))


def test_bond_grows_after_fights_up_to_a_cap_set_by_level():
    g = gm.get("thrall")
    sheet = {"level": 10}
    b, rng, h = fight("thrall", ["thrall.feed-the-bond"], level=10)
    gm.state(h)["fed"] = 3
    b["status"] = "victory"
    lines = g.after_fight(sheet, h, b)
    pts = sheet["gimmick_growth"]["thrall"]["points"]
    assert pts == 1 + 3 + gthrall.BIG_FIGHT_POINTS  # standing + fed + a boss
    assert lines and "rank 1" in lines[0]
    sheet["gimmick_growth"]["thrall"]["points"] = 10_000
    assert g.rank(sheet["gimmick_growth"]["thrall"], 10) == 2  # level 10: rank 2 at most
    assert g.rank(sheet["gimmick_growth"]["thrall"], 100) == gm.MAX_RANK
    grown, _, _ = fight("thrall", [], growth={"points": 10_000}, level=50)
    plain, _, _ = fight("thrall", [], level=50)
    assert thrall_of(grown, eng.get(grown, "pc"))["max_hp"] > thrall_of(plain, eng.get(plain, "pc"))["max_hp"]
    assert any(c["key"] == "thrall:interpose" for c in thrall_of(grown, eng.get(grown, "pc"))["deck"])


def test_rank_needs_more_points_each_step():
    assert [gm.rank_of(gm.points_for(n, 6), 6, 10) for n in range(11)] == list(range(11))
    assert gm.rank_of(gm.points_for(3, 6) - 1, 6, 10) == 2


def test_tribute_is_earned_and_spent_and_the_regalia_grows_with_what_was_spent():
    b, rng, h = fight("tribute", ["tribute.levy", "tribute.regalia", "tribute.regalia", "tribute.royal-guard"])
    s = gm.state(h)
    play(b, rng, h, "tribute.levy")
    earned = s["tribute"]
    assert earned > 0
    f = eng.foes(b)[0]
    before = f["hp"]
    play(b, rng, h, "tribute.regalia")
    first = before - f["hp"]
    guard = next(c for c in h["hand"] if c["key"] == "tribute.royal-guard")
    ok, why = gm.get("tribute").can_pay(h, guard)
    if earned < guard["tribute"]:
        assert not ok and "Tribute" in why
    s["tribute"] = 10
    h["actions"] = 3
    play(b, rng, h, "tribute.royal-guard")
    assert s["tribute"] == 10 - guard["tribute"] and s["spent"] == guard["tribute"]
    f["guard"] = 0
    before = f["hp"]
    play(b, rng, h, "tribute.regalia")
    assert before - f["hp"] > first


def test_spending_tribute_is_priced_as_a_cost():
    c = rcp.build("tribute.hammer-of-state", 10)
    assert c["tribute"] == 2
    assert gm.get("tribute").card_value(c, 10) < 0
    assert "Also costs 2 Tribute." in cat.card_text(c)


def test_the_forge_earns_embers_offers_riders_and_a_trainer_can_reset_them():
    g = gm.get("tribute")
    sheet = {"level": 50}
    b, rng, h = fight("tribute", [], level=50)
    gm.state(h)["spent"] = gtribute.EMBER_EVERY * 100
    g.after_fight(sheet, h, b)
    grown = sheet["gimmick_growth"]["tribute"]
    assert g.level_of(grown, 50) >= 2
    assert len(grown["offer"]) == 2
    pick = grown["offer"][0]
    g.choose(sheet, pick)
    assert pick in grown["riders"]
    with pytest.raises(ValueError):
        g.choose(sheet, "nonsense")
    g.reset(sheet)
    assert grown["riders"] == [] and grown["offer"]


def test_reckoning_claims_a_foe_whose_marks_reach_its_hp_even_a_boss():
    b, rng, h = fight("reckoning", ["reckoning.mark-of-reckoning"])
    f = eng.foes(b)[0]
    play(b, rng, h, "reckoning.mark-of-reckoning")
    assert f["statuses"].get("reckoning", 0) > 0
    f["hp"] = f["statuses"]["reckoning"]
    eng.finish_hero_phase(b, rng)
    assert f["hp"] <= 0


def test_reckoning_does_nothing_while_the_foe_has_more_hp():
    b, rng, h = fight("reckoning", ["reckoning.verdict"])
    f = eng.foes(b)[0]
    play(b, rng, h, "reckoning.verdict")
    assert f["hp"] > 0


def test_flow_builds_with_each_card_and_a_finisher_spends_it():
    b, rng, h = fight("flow", ["n.heavy-swing", "n.heavy-swing", "flow.crescendo"])
    h["actions"] = 10
    play(b, rng, h, "n.heavy-swing")
    play(b, rng, h, "n.heavy-swing")
    s = gm.state(h)
    assert s["flow"] == 2
    f = eng.foes(b)[0]
    f["guard"] = 0
    before = f["hp"]
    play(b, rng, h, "flow.crescendo")
    assert f["hp"] < before
    assert s["flow"] <= 1  # spent (the finisher itself may add one)


def test_flow_halves_at_the_end_of_the_turn():
    b, rng, h = fight("flow", [])
    gm.state(h)["flow"] = 6
    gflow.Flow().end_turn(b, h, rng)
    assert gm.state(h)["flow"] == 3


# ---- decks and companions ---------------------------------------------------------------------


@pytest.mark.parametrize("gid", ALL)
def test_a_gimmick_hero_starts_with_its_starters_and_two_class_cards(gid):
    sheet = sim.hero("caster", 3, gimmick=gid)
    deck = decks.build_deck(sheet)
    mine = [c for c in deck if c.get("source") == "gimmick"]
    assert len(mine) == 4
    assert {c["key"] for c in mine} >= set(gm.get(gid).starters)
    assert all(c.get("gimmick") == gid for c in mine)
    assert not any(str(c.get("key", "")).startswith("role:") for c in deck)
    assert decks.gimmick_of(sheet)[0] == gid


def test_none_means_a_plain_deck_and_classes_get_a_gimmick_by_default():
    assert gm.of_sheet({"gimmick": "none", "class": {"name": "Witch"}}) == ""
    assert gm.of_sheet({"class": {"name": "Witch"}}) in gm.REGISTRY
    assert gm.of_sheet({"class": {"name": "Witch", "gimmick": "flow"}}) == "flow"
    assert gm.of_sheet({"gimmick": "thrall", "class": {"name": "Witch", "gimmick": "flow"}}) == "thrall"


@pytest.mark.parametrize("gid", ALL)
def test_companions_play_gimmick_decks_and_win_ordinary_fights(gid):
    r = sim.fights("hybrid", 3, n=6, gimmick=gid)
    assert r["win"] >= 0.8, (gid, r)


def test_the_companion_ai_plays_gimmick_cards():
    b, rng, h = fight("thrall", ["thrall.rise-and-rend", "thrall.feed-the-bond"])
    h["controlled"] = "ai"
    assert any(p.get("card") == "Rise and Rend" or "Rise and Rend" in str(p) for p in policy.preview(b, "pc"))
    c = next(c for c in h["hand"] if c["key"] == "thrall.rise-and-rend")
    assert policy._damage(c, c["effects"], b, h, eng.foes(b)[0]) > 0
