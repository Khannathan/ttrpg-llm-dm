"""Card fights (stage 1): the card curve, the round loop, foes' intents, statuses, rows,
resources, morale, fleeing, and several heroes at once."""

import copy
import json
import random

import pytest

from app.play.cards import catalog as cat
from app.play.cards import decks
from app.play.cards import engine as eng
from app.play.cards import foes as foe_
from app.play.cards import statuses as st
from app.rules import abilities as abl
from app.rules.items import BASES, make_item
from tests.balance import hero as sim_hero

ROLES = ["martial", "skirmisher", "caster", "support", "hybrid"]


def strike(amount=6, cost=1, **kw):
    return cat.card(
        "t:strike",
        "Strike",
        "attack",
        cost,
        "foe",
        [{"do": "damage", "amount": amount}],
        **kw,
    )


def brace(amount=5):
    return cat.card(
        "t:brace", "Brace", "guard", 1, "self", [{"do": "guard", "amount": amount}]
    )


def fight(deck=None, specs=None, hp=40, seed=1, **kw):
    rng = random.Random(seed)
    h = eng.hero("Mira", hp, hp, deck or [strike() for _ in range(10)], **kw)
    b = eng.start_battle(rng, [h], specs or [{"name": "Bandit", "threat": "standard"}])
    return b, rng, eng.get(b, "pc")


def foe(b, i=0):
    return eng.foes(b)[i]


# ---- the curve ------------------------------------------------------------------------


@pytest.mark.parametrize("level", [1, 3, 5, 8, 10])
@pytest.mark.parametrize("role", ROLES)
def test_every_starting_card_sits_on_the_curve(role, level):
    prog = abl.default_progression(role)
    weapons = [b for b, v in BASES.items() if v["kind"] == "weapon"] + [None]
    for w in weapons:
        for armor in ("leather", "hide", "chain_mail", None):
            for rarity in ("common", "rare", "legendary", "unique"):
                deck = cat.starter_deck(
                    role,
                    make_item(w, rarity=rarity) if w else None,
                    make_item(armor, rarity=rarity) if armor else None,
                    make_item("shield"),
                    abl.known({"level": level}, prog),
                    level,
                )
                for c in deck:
                    assert cat.check(c, level) == [], (c["name"], c)


def test_the_curve_refuses_cards_that_are_too_strong_or_break_the_rules():
    assert cat.check(strike(30)) and "too strong" in cat.check(strike(30))[0]
    assert "too weak" in cat.check(strike(1))[0]
    stun = cat.card(
        "x",
        "Daze",
        "spell",
        1,
        "foe",
        [{"do": "status", "status": "stunned", "stacks": 1}],
    )
    assert "stunning needs tier 2 or more" in cat.check(stun)
    rush = cat.card("x", "Rush", "gambit", 0, "self", [{"do": "action", "n": 1}])
    assert "a card that gains Action must Fade" in cat.check(rush)


def test_cards_grow_with_level_and_upgrades():
    lo = cat.weapon_cards(make_item("longsword"), 1)[0]
    hi = cat.weapon_cards(make_item("longsword"), 46)[0]  # rank 10
    assert cat.power(2) > cat.power(1)  # a small step every level
    assert hi["effects"][0]["amount"] > 2 * lo["effects"][0]["amount"]
    up = cat.upgrade(lo)
    assert (
        up["name"].endswith("+")
        and up["effects"][0]["amount"] > lo["effects"][0]["amount"]
    )
    assert cat.upgrade(up) is up  # only once


def test_weapons_shape_the_deck():
    dagger = cat.weapon_cards(make_item("dagger"))
    assert sorted(c["cost"] for c in dagger) == [0, 0, 1, 1]
    bow = cat.weapon_cards(make_item("longbow"))
    assert all("reach" in c["keywords"] for c in bow)
    great = cat.weapon_cards(make_item("greatsword"))
    assert any(c["cost"] == 2 for c in great)
    common = cat.weapon_cards(make_item("longsword"))[0]
    rare = cat.weapon_cards(make_item("longsword", rarity="rare"))[0]
    assert rare["rarity"] == "rare" and len(rare["effects"]) + len(rare["keywords"]) > 1  # an extra
    assert rare["effects"][0]["amount"] > common["effects"][0]["amount"]


def test_utility_abilities_are_not_cards_and_tier_one_spends():
    assert (
        cat.ability_card({"name": "Second Sight", "effect": "utility", "tier": 1})
        is None
    )
    c = cat.ability_card(
        {
            "id": "burst",
            "name": "Searing Burst",
            "effect": "blast",
            "tier": 1,
            "area": True,
            "condition": "burning",
            "kind": "spell",
        }
    )
    assert c["target"] == "row" and c["spend"] == {
        "kind": "spell",
        "tier": 1,
        "id": "burst",
    }
    assert c["fallback"] and c["fallback"][0]["amount"] < c["effects"][0]["amount"]


def test_a_sheet_becomes_a_deck_and_a_fighter():
    for role in ROLES:
        sheet = sim_hero(role, 3)
        f = decks.fighter(sheet)
        assert f["max_hp"] == sheet["max_hp"]  # heroes are made on the card scale
        assert 10 <= len(f["deck"]) <= 25
        assert f["row"] == ("back" if role in ("caster", "support") else "front")
        names = {c["name"] for c in f["deck"]}
        assert any(
            p["name"] in names for p in sheet["powers"] if p["effect"] != "utility"
        )


# ---- a round ----------------------------------------------------------------------------


def test_a_round_starts_with_a_hand_actions_and_foe_intents():
    b, _, h = fight()
    assert b["round"] == 1 and b["status"] == "active"
    assert len(h["hand"]) == eng.HAND_SIZE and h["actions"] == eng.ACTIONS
    i = foe(b)["intent"]
    assert i["kind"] == "attack" and i["target"] == "pc"
    assert "Attack" in eng.describe_intent(foe(b), b)


def test_playing_cards_and_ending_the_turn():
    b, rng, h = fight()
    f = foe(b)
    hp = f["hp"]
    eng.play_card(b, rng, "pc", h["hand"][0]["uid"], f["id"])
    assert f["hp"] == hp - 6 and h["actions"] == 2 and len(h["discard"]) == 1
    with pytest.raises(eng.CardError):
        eng.play_card(b, rng, "pc", "nope", f["id"])
    eng.end_turn(b, rng, "pc")
    assert b["round"] == 2
    assert h["hp"] < 40  # the bandit hit back
    assert len(h["hand"]) == eng.HAND_SIZE and h["actions"] == eng.ACTIONS


def test_guard_soaks_a_blow_and_is_gone_next_round():
    b, rng, h = fight(deck=[brace(50) for _ in range(10)])
    eng.play_card(b, rng, "pc", h["hand"][0]["uid"])
    assert h["guard"] == 50
    eng.end_turn(b, rng, "pc")
    assert h["hp"] == 40
    assert h["guard"] == 0  # cleared when the new round began


def test_not_enough_actions():
    b, rng, h = fight(deck=[strike(13, cost=2) for _ in range(10)])
    eng.play_card(b, rng, "pc", h["hand"][0]["uid"], foe(b)["id"])
    with pytest.raises(eng.CardError, match="Needs 2"):
        eng.play_card(b, rng, "pc", h["hand"][0]["uid"], foe(b)["id"])


def test_melee_cant_reach_the_back_row_while_the_front_holds():
    specs = [
        {"name": "Thug", "threat": "minion"},
        {"name": "Archer", "threat": "minion", "ranged": True},
    ]
    deck = [strike() for _ in range(5)] + [strike(keywords=["reach"]) for _ in range(5)]
    b, rng, h = fight(deck=deck, specs=specs)
    archer = next(f for f in eng.foes(b) if f["row"] == "back")
    melee = (
        next(c for c in h["hand"] if "reach" not in c["keywords"])
        if any("reach" not in c["keywords"] for c in h["hand"])
        else None
    )
    if melee:
        with pytest.raises(eng.CardError):
            eng.play_card(b, rng, "pc", melee["uid"], archer["id"])
    reach = next((c for c in h["hand"] if "reach" in c["keywords"]), None)
    if reach:
        eng.play_card(b, rng, "pc", reach["uid"], archer["id"])
        assert archer["hp"] < archer["max_hp"]


def test_spend_cards_use_focus_then_play_weaker():
    c = cat.ability_card(
        {"id": "ray", "name": "Ray", "effect": "attack", "tier": 1, "kind": "spell"}
    )
    b, rng, h = fight(
        deck=[cat.copy_card(c) for _ in range(10)],
        resources={"focus": {"name": "Focus", "points": 1, "max": 1}, "uses": {}},
        specs=[{"name": "Ogre", "threat": "elite"}],
    )
    f = foe(b)
    eng.play_card(b, rng, "pc", h["hand"][0]["uid"], f["id"])
    full = f["max_hp"] - f["hp"]
    assert h["resources"]["focus"]["points"] == 0
    entry = eng.play_card(b, rng, "pc", h["hand"][0]["uid"], f["id"])
    assert "weakened" in entry["spent"]
    assert (f["max_hp"] - f["hp"]) - full < full


def test_technique_cards_spend_focus_and_big_ones_limited_uses():
    c = cat.ability_card(
        {
            "id": "cleave",
            "name": "Cleave",
            "effect": "strike",
            "tier": 1,
            "kind": "technique",
        }
    )
    b, rng, h = fight(
        deck=[cat.copy_card(c) for _ in range(10)],
        resources={"focus": {"name": "Focus", "points": 2, "max": 2}, "uses": {}},
    )
    eng.play_card(b, rng, "pc", h["hand"][0]["uid"], foe(b)["id"])
    assert h["resources"]["focus"]["points"] == 1
    big = cat.ability_card({"id": "quake", "name": "Quake", "effect": "strike", "tier": 3, "kind": "technique"})
    b, rng, h = fight(
        deck=[cat.copy_card(big) for _ in range(10)],
        resources={"focus": {"name": "Focus", "points": 9, "max": 9}, "uses": {"quake": 1}},
    )
    eng.play_card(b, rng, "pc", h["hand"][0]["uid"], foe(b)["id"])
    assert h["resources"]["uses"]["quake"] == 0 and h["resources"]["focus"]["points"] == 9


def test_fade_and_keep():
    fade = strike(keywords=["fade"])
    keep = strike(keywords=["keep"])
    b, rng, h = fight(deck=[fade] + [cat.copy_card(keep) for _ in range(9)])
    first = (
        next(c for c in h["hand"] if "fade" in c["keywords"])
        if any("fade" in c["keywords"] for c in h["hand"])
        else None
    )
    if first:
        eng.play_card(b, rng, "pc", first["uid"], foe(b)["id"])
        assert h["faded"] and first not in h["discard"]
    kept = [c["uid"] for c in h["hand"]]
    eng.end_turn(b, rng, "pc")
    if b["status"] == "active":
        assert all(u in [c["uid"] for c in h["hand"]] for u in kept)


def test_the_draw_pile_reshuffles_the_discards():
    b, rng, h = fight(deck=[brace(99) for _ in range(6)])
    for _ in range(3):
        eng.end_turn(b, rng, "pc")
    assert (
        len(h["hand"]) == 5 and len(h["draw"]) + len(h["discard"]) + len(h["hand"]) == 6
    )


# ---- statuses ---------------------------------------------------------------------------


def test_status_rules():
    s = {}
    st.add(s, "poisoned", 3)
    assert st.lost_total(st.start_of_turn(s)) == 3 and s["poisoned"] == 2
    s = {"burning": 5}
    assert st.lost_total(st.end_of_turn(s)) == 5 and s["burning"] == 2
    assert st.attack_damage(10, {"frightened": 1}, {}) == 7
    assert st.attack_damage(10, {}, {"prone": 1}) == 15
    assert st.attack_damage(10, {"might": 2}, {}) == 12
    s = {"prone": 1, "taunting": 1}
    st.start_of_turn(s)
    assert s == {}


def test_poison_on_a_foe_ticks_on_its_turn():
    poison = cat.card(
        "t:p",
        "Venom",
        "spell",
        1,
        "foe",
        [{"do": "status", "status": "poisoned", "stacks": 4}],
    )
    b, rng, h = fight(deck=[poison] * 10)
    f = foe(b)
    eng.play_card(b, rng, "pc", h["hand"][0]["uid"], f["id"])
    eng.end_turn(b, rng, "pc")
    assert f["hp"] == f["max_hp"] - 4 and f["statuses"]["poisoned"] == 3


def test_taunt_draws_every_attack():
    taunt = cat.card(
        "t:t",
        "Challenge",
        "guard",
        1,
        "self",
        [{"do": "guard", "amount": 4}],
        ["taunt"],
    )
    rng = random.Random(3)
    a = eng.hero("Ash", 40, 40, [taunt] * 10, uid="pc")
    m = eng.hero("Bo", 40, 40, [strike()] * 10, uid="pc2")
    b = eng.start_battle(
        rng, [a, m], [{"name": "Wolf", "threat": "minion", "count": 3}]
    )
    eng.play_card(b, rng, "pc", a["hand"][0]["uid"])
    assert all(
        f["intent"].get("target") == "pc"
        for f in eng.foes(b)
        if f["intent"]["kind"] == "attack"
    )


# ---- foes ------------------------------------------------------------------------------


def test_foe_patterns_by_threat_and_special():
    rng = random.Random(1)
    breath = {"key": "breath", "kind": "active", "label": "a blast"}
    moves = foe_.pattern("elite", 10, breath)
    assert [m["kind"] for m in moves] == ["attack", "charge", "area", "attack"]
    venom = {"key": "venom", "kind": "rider", "label": "venom"}
    assert foe_.pattern("minion", 4, venom)[0]["status"] == "poisoned"
    boss = foe_.build(
        {"name": "Wyrm", "threat": "boss", "attack_name": "claws", "traits": []},
        "e1",
        1,
        1.0,
        "normal",
        rng,
    )
    assert boss["hp"] == foe_.FOE_STATS["boss"]["hp"] and len(boss["pattern"]) >= 4


def test_the_budget_downgrades_big_fights():
    out = foe_.fit([{"name": "Bandit", "threat": "elite", "count": 5}])
    assert (
        sum(foe_.THREAT_POINTS[e["threat"]] for e in out) + foe_.CROWD * (len(out) - 1)
        <= foe_.POINTS_PER_HERO
    )
    assert foe_.fit([{"name": "Wyrm", "threat": "boss"}])[0]["threat"] == "boss"


def test_a_web_entangles_with_junk_cards():
    b, rng, h = fight(deck=[brace(99)] * 10)
    f = foe(b)
    f["intent"] = {
        "kind": "junk",
        "card": "tangle",
        "n": 2,
        "status": "restrained",
        "stacks": 1,
        "target": "pc",
    }
    eng.end_turn(b, rng, "pc")
    junk = [c for c in h["discard"] + h["hand"] + h["draw"] if c["type"] == "junk"]
    assert len(junk) == 2


def test_a_breath_is_telegraphed_then_hits_everyone():
    rng = random.Random(1)
    a = eng.hero("Ash", 400, 400, [brace(1)] * 10, uid="pc")
    m = eng.hero("Bo", 400, 400, [brace(1)] * 10, uid="pc2")
    b = eng.start_battle(rng, [a, m], [{"name": "Drake", "threat": "elite"}])
    d = foe(b)
    d["pattern"] = foe_.pattern(
        "elite", 10, {"key": "breath", "kind": "active", "label": "fire"}
    )
    d["step"] = 1
    eng._set_intents(b, rng)
    assert d["intent"]["kind"] == "charge"
    eng.end_turn(b, rng, "pc")
    eng.end_turn(b, rng, "pc2")
    assert d["intent"]["kind"] == "area"
    before = (a["hp"], m["hp"])
    eng.end_turn(b, rng, "pc")
    eng.end_turn(b, rng, "pc2")
    assert a["hp"] < before[0] and m["hp"] < before[1]


def test_a_bloodied_boss_enters_phase_two():
    b, rng, h = fight(
        deck=[strike(6)] * 10, specs=[{"name": "Wyrm", "threat": "boss"}], hp=999
    )
    boss = foe(b)
    boss["hp"] = boss["max_hp"] // 2 + 3
    eng.play_card(b, rng, "pc", h["hand"][0]["uid"], boss["id"])
    assert boss["phase"] == 2 and boss["statuses"]["might"] >= 2


# ---- ending a fight ----------------------------------------------------------------------


def test_victory_and_xp():
    b, rng, h = fight(deck=[strike(99)] * 10)
    eng.play_card(b, rng, "pc", h["hand"][0]["uid"], foe(b)["id"])
    assert (
        b["status"] == "victory" and eng.xp_total(b) == foe_.FOE_STATS["standard"]["xp"]
    )


def test_defeat():
    b, rng, _ = fight(deck=[brace(0)] * 10, hp=1)
    eng.end_turn(b, rng, "pc")
    assert b["status"] == "defeat"


def test_shaken_foes_can_be_talked_into_surrender():
    specs = [{"name": "Bandit", "threat": "minion", "count": 4}]
    b, rng, _ = fight(deck=[strike(99)] * 10, specs=specs, hp=999)
    with pytest.raises(eng.CardError, match="aren't ready"):
        eng.demand_surrender(b, rng, "pc", 0)
    b["shaken"] = True
    assert eng.demand_surrender(b, rng, "pc", 50)
    assert b["status"] == "victory"
    assert all(f["out"] == "surrendered" for f in b["fighters"] if f["side"] == "foe")
    assert eng.xp_total(b) == 4 * foe_.FOE_STATS["minion"]["xp"]


def test_morale_breaks_when_half_the_foes_fall():
    specs = [{"name": "Bandit", "threat": "minion", "count": 4}]
    shaken = 0
    for seed in range(20):
        b, rng, h = fight(deck=[strike(99)] * 10, specs=specs, hp=999, seed=seed)
        for f in eng.foes(b)[:2]:
            eng.play_card(b, rng, "pc", h["hand"][0]["uid"], f["id"])
        assert b["morale_checked"]
        shaken += b["shaken"]
    assert 0 < shaken < 20


def test_fleeing():
    b, rng, _ = fight()
    assert eng.flee(b, rng, "pc", 50)
    assert b["status"] == "fled"
    b, rng, _ = fight(hp=999)
    assert not eng.flee(b, rng, "pc", -50)
    assert b["round"] == 2  # the failed attempt cost the turn


def test_the_belt_heals_for_free():
    b, _, h = fight(hp=40, belt=[{"name": "Potion", "heal": 20}])
    h["hp"] = 10
    assert eng.use_belt(b, "pc", 0) == 20 and h["hp"] == 30 and h["belt"] == []
    assert h["actions"] == eng.ACTIONS


def test_an_ambush_lets_the_foes_strike_first():
    rng = random.Random(1)
    h = eng.hero("Mira", 40, 40, [strike()] * 10)
    b = eng.start_battle(
        rng, [h], [{"name": "Bandit", "threat": "standard"}], ambush="party"
    )
    assert h["hp"] < 40 and b["round"] == 1


# ---- several heroes ------------------------------------------------------------------------


def test_foes_wait_until_every_player_is_ready_and_companions_play_themselves():
    rng = random.Random(2)
    a = eng.hero("Ash", 400, 400, [strike()] * 10, uid="pc")
    m = eng.hero("Bo", 400, 400, [strike()] * 10, uid="pc2")
    c = eng.hero("Cal", 400, 400, [strike()] * 10, uid="ally1", controlled="ai")
    b = eng.start_battle(rng, [a, m, c], [{"name": "Ogre", "threat": "boss"}])
    eng.end_turn(b, rng, "pc")
    assert b["round"] == 1  # Bo hasn't finished
    eng.end_turn(b, rng, "pc2")
    assert b["round"] == 2
    assert any(e["type"] == "card" and e["actor"] == "Cal" for e in b["log"])


def test_an_away_player_is_played_by_the_game():
    rng = random.Random(2)
    a = eng.hero("Ash", 400, 400, [strike()] * 10, uid="pc")
    m = eng.hero("Bo", 400, 400, [strike()] * 10, uid="pc2")
    b = eng.start_battle(rng, [a, m], [{"name": "Ogre", "threat": "boss"}])
    m["auto"] = True
    eng.end_turn(b, rng, "pc")
    assert b["round"] == 2
    assert any(e["type"] == "card" and e["actor"] == "Bo" for e in b["log"])


def test_a_fight_with_only_companions_plays_itself_out():
    rng = random.Random(4)
    c = eng.hero("Cal", 80, 80, [strike()] * 10, uid="ally1", controlled="ai")
    b = eng.start_battle(rng, [c], [{"name": "Wolf", "threat": "minion"}])
    assert b["status"] != "active"


def test_each_player_sees_their_own_hand_only_and_it_saves_as_json():
    rng = random.Random(2)
    a = eng.hero("Ash", 40, 40, [strike()] * 10, uid="pc")
    m = eng.hero("Bo", 40, 40, [brace()] * 10, uid="pc2")
    b = eng.start_battle(rng, [a, m], [{"name": "Ogre", "threat": "elite"}])
    v = eng.view(b, "pc")
    mine = next(f for f in v["fighters"] if f["id"] == "pc")
    theirs = next(f for f in v["fighters"] if f["id"] == "pc2")
    assert len(mine["hand"]) == 5 and "hand" not in theirs and theirs["hand_size"] == 5
    assert all(c["playable"] for c in mine["hand"])
    again = json.loads(json.dumps(b))
    assert again == b
    eng.end_turn(again, rng, "pc")  # a saved fight carries on
    assert copy.deepcopy(again)["round"] == 1
