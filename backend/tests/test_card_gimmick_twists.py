"""Subclass twists (stage 5b): a hero's subclass bends their gimmick one of three ways."""

import random

import pytest

from app.play.cards import catalog as cat
from app.play.cards import decks
from app.play.cards import engine as eng
from app.play.cards import gimmicks as gm
from app.play.cards import recipes as rcp
from app.rules import sim
from tests.test_characters import world  # noqa: F401  (fixture)

TWISTS = [(gid, t) for gid in sorted(gm.REGISTRY) for t in sorted(gm.get(gid).twists)]


def test_every_gimmick_has_three_twists():
    for gid, g in gm.REGISTRY.items():
        assert len(g.twists) == 3, gid


def test_a_twist_comes_from_the_subclass():
    sheet = sim.hero("skirmisher", 3, gimmick="flow")
    assert gm.twist_of(sheet, "flow") == ""  # no subclass yet
    sheet["subclass"] = {"id": "s1", "name": "Way of the Tide"}
    picked = gm.twist_of(sheet, "flow")
    assert picked in gm.get("flow").twists and picked == gm.twist_of(sheet, "flow")  # stable
    sheet["subclass"]["twists"] = {"flow": "eddy"}
    assert gm.twist_of(sheet, "flow") == "eddy"
    assert decks.fighter(sheet)["gimmick"]["twist"] == "eddy"
    assert decks.gimmick_info(sheet)["twist"] == {"id": "eddy", "text": gm.get("flow").twists["eddy"]}


@pytest.mark.parametrize("gid,twist", TWISTS)
def test_every_twist_plays_out_whole_fights(gid, twist):
    role = gm.get(gid).roles[0]
    out = sim.fights(role, 10, n=2, seed=7, gimmick=gid, twist=twist)
    assert 0.0 <= out["win"] <= 1.0


# ---- a few twists doing what they say ----------------------------------------------------------


def fight(gid, twist, hand, hp=60, level=5, seed=4):
    rng = random.Random(seed)
    h = eng.hero("Mira Vale", hp, hp, [rcp.build("n.heavy-swing", level) for _ in range(10)], level=level, gimmick=gid)
    h["gimmick"]["twist"] = twist
    b = eng.start_battle(rng, [h], [{"name": "Ogre", "threat": "boss"}])
    h = eng.get(b, "pc")
    h["hand"] = [cat.copy_card(rcp.build(k, level)) for k in hand]
    for f in eng.foes(b):
        f["guard"] = 0
    return b, rng, h


def test_eddy_starts_each_turn_with_flow_and_current_keeps_it():
    b, rng, h = fight("flow", "eddy", [])
    gm.get("flow").start_turn(b, h, rng)
    assert gm.state(h)["flow"] >= 1
    b, rng, h = fight("flow", "current", [])
    gm.state(h)["flow"] = 6
    gm.get("flow").end_turn(b, h, rng)
    assert gm.state(h)["flow"] == 6


def test_twin_thralls_and_a_warden():
    b, rng, h = fight("thrall", "twin", [])
    minions = {f["id"]: f for f in b["fighters"] if f.get("minion") == "pc"}
    assert set(minions) == {"pc-thrall", "pc-twin"} and minions["pc-twin"]["max_hp"] < minions["pc-thrall"]["max_hp"]
    b, rng, h = fight("thrall", "warden", [])
    h["guard"] = 0
    gm.get("thrall").start_turn(b, h, rng)
    assert h["guard"] > 0


def test_crown_and_miser_start_rich():
    b, rng, h = fight("tribute", "crown", [])
    assert gm.state(h)["tribute"] == 3
    b, rng, h = fight("coin", "miser", [])
    assert gm.state(h)["coin"] == 8


def test_toll_marks_every_foe_and_harvest_heals():
    b, rng, h = fight("reckoning", "toll", [])
    gm.get("reckoning").start_turn(b, h, rng)
    assert all(f["statuses"].get("reckoning") for f in eng.foes(b))
    b, rng, h = fight("reckoning", "harvest", [])
    h["hp"] = 30
    foe = eng.foes(b)[0]
    foe["claimed"] = True
    gm.get("reckoning").foe_down(b, h, foe)
    assert h["hp"] > 30


def test_fourth_slots_and_weighted_dice():
    b, rng, h = fight("dice", "fourth", [])
    gm.get("dice").start_turn(b, h, rng)
    assert len(gm.state(h)["dice"]) == 4
    b, rng, h = fight("dice", "weighted", [])
    for _ in range(30):
        gm.get("dice").start_turn(b, h, rng)
        assert min(gm.state(h)["dice"]) >= 2


def test_keep_all_guard_and_spikes():
    b, rng, h = fight("bulwark", "keep-all", [])
    h["guard"] = 10
    assert gm.get("bulwark").keep_guard(b, h) == 10
    b, rng, h = fight("bulwark", "spikes", [])
    foe = eng.foes(b)[0]
    before = foe["hp"]
    gm.get("bulwark").hit_taken(b, h, foe, 3, False)
    assert foe["hp"] < before


def test_the_codex_names_the_twists():
    assert "Subclasses twist it" in gm.how_it_plays("flow")


# ---- the class's own card names ----------------------------------------------------------------


def test_names_that_fit_are_kept_in_order():
    from app.characters import card_names as cn

    cards = [{"key": "a", "name": "Flowing Jab"}, {"key": "b", "name": "Crescendo"}, {"key": "c", "name": "Fluid Step"}]
    got = cn.fit(cards, ["Tidal Slap", "", "tidal slap", "Extra"])
    assert got == {"a": "Tidal Slap"}  # empty and repeated names keep the card's own
    assert cn.fit(cards, ["x" * 40, "Undertow", "Crescendo"]) == {"b": "Undertow"}


def test_a_class_names_its_cards_once_and_heroes_carry_them(world):  # noqa: F811
    from app.characters import card_names as cn
    from tests.test_characters import base_choices

    client, wid = world
    opts = client.get(f"/api/worlds/{wid}/character-options").json()
    klass = opts["classes"][0]
    assert "card_names" not in klass["data"]
    hero = client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts)).json()
    after = client.get(f"/api/worlds/{wid}/entities/{klass['id']}").json()
    assert "card_names" in after["data"]
    names = after["data"]["card_names"]
    assert hero["class"].get("card_names", {}) == names
    if names:  # the stand-in model's names, when they fit, show on the hero's cards
        cards = decks.given(hero)
        own = [c for c in cards if c.get("source") == "gimmick" and c["key"] in names]
        assert all(c["name"] == names[c["key"]] for c in own)
    assert cn.fit([], []) == {}
