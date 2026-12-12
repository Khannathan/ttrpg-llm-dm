"""Stage 7: foe traits do what their text says, and are picked from a foe's words."""

import random

import pytest

from app.play.cards import catalog as cat
from app.play.cards import engine as eng
from app.play.cards import foes as foe_
from app.play.cards import traits as tr
from app.rules import rulebook as rb
from app.rules import sim
from app.worldgen import fr_foes


def fight(traits, threat="elite", n=1, hp=200):
    rng = random.Random(3)
    deck = [cat.card(f"t:{i}", "Strike", "attack", 1, "foe", [{"do": "damage", "amount": 10}]) for i in range(10)]
    h = eng.hero("Mira Vale", hp, hp, deck, level=10)
    specs = [{"name": f"Foe {i}", "threat": threat, "traits": list(traits) if i == 0 else []} for i in range(n)]
    b = eng.start_battle(rng, [h], specs)
    h = eng.get(b, "pc")
    h["actions"] = 10
    for f in eng.foes(b):
        f["guard"] = 0
        f["ward"] = 0 if "spellwarded" not in traits else f["ward"]
    return b, rng, h, eng.foes(b)[0]


def test_twenty_traits_each_with_rules_text():
    assert len(tr.TRAITS) == 20
    assert all(t["text"] and 0 < t["weight"] < 0.3 and t["words"] for t in tr.TRAITS.values())


def test_traits_come_from_a_foes_words_or_its_name():
    assert tr.pick({"name": "Bramble Hound", "description": "a thorny beast"}, "standard", 10) == ["thorns"]
    assert tr.pick({"name": "Bandit", "description": "a cutthroat"}, "standard", 10) == []
    assert tr.pick({"name": "Rat", "description": "thorny"}, "minion", 10) == []
    elite = tr.pick({"name": "Bandit Captain"}, "elite", 10)
    assert elite == ["warlord"] and tr.pick({"name": "Bandit Captain"}, "elite", 10) == elite
    boss = tr.pick({"name": "The Pale Wyrm"}, "boss", 20)
    assert len(boss) == 2 and boss == tr.pick({"name": "The Pale Wyrm"}, "boss", 20)
    assert len(tr.pick({"name": "The Pale Wyrm"}, "boss", 5)) == 1
    assert tr.pick({"name": "Rat", "traits": ["undying", "nonsense", "thorns", "swift"]}, "minion", 1) == ["undying", "thorns"]
    assert tr.pick({"name": "Combat Bat"}, "standard", 10) == ["vampiric"]  # whole words only: not "combat"


def test_traits_cost_the_foe_some_hp_and_show_on_the_battle_screen():
    plain = foe_.build({"name": "X", "threat": "elite", "traits": []}, "e1", 10, 1.0, "normal", random.Random(1))
    thorny = foe_.build({"name": "X", "threat": "elite", "traits": ["thorns"]}, "e1", 10, 1.0, "normal", random.Random(1))
    assert thorny["max_hp"] == round(plain["max_hp"] * (1 - tr.TRAITS["thorns"]["weight"]))
    b, _, _, f = fight(["thorns"])
    v = next(x for x in eng.view(b, "pc")["fighters"] if x["id"] == f["id"])
    assert v["traits"][0]["name"] == "Thorns"


def test_thorns_hurt_the_striker():
    b, _, h, f = fight(["thorns"])
    hp = h["hp"]
    h["_playing"] = {"uid": "c1"}
    eng._hit(b, h, f, 10)
    eng._hit(b, h, f, 10)  # the same card hitting twice: thorns once
    assert h["hp"] == hp - max(1, round(f["hit"] / 12))
    h["_playing"] = {"uid": "c2"}
    eng._hit(b, h, f, 10)
    assert h["hp"] == hp - 2 * max(1, round(f["hit"] / 12))


def test_enrage_at_half_hp():
    b, _, h, f = fight(["enrage"])
    f["hp"] = f["max_hp"] // 2 + 5
    eng._hit(b, h, f, 10)
    assert f["statuses"].get("might") == 3


def test_regenerating_unless_burning():
    b, rng, h, f = fight(["regenerating"])
    f["hp"] -= 50
    hp = f["hp"]
    tr.turn_start(eng, b, f, rng)
    assert f["hp"] == hp + f["max_hp"] // 60
    f["statuses"]["burning"] = 2
    tr.turn_start(eng, b, f, rng)
    assert f["hp"] == hp + f["max_hp"] // 60


def test_armored_and_shield_bearer_give_guard():
    b, rng, h, f = fight(["armored", "shieldbearer"], n=2)
    other = eng.foes(b)[1]
    tr.turn_start(eng, b, f, rng)
    assert f["guard"] == round(f["hit"] / 8) and other["guard"] == round(f["hit"] * 0.5)


def test_summoner_calls_spawn_every_third_round_two_at_most():
    b, rng, h, f = fight(["summoner"])
    for r in (1, 3, 6, 9):
        b["round"] = r
        tr.turn_start(eng, b, f, rng)
    spawns = [o for o in eng.foes(b) if o.get("spawn_of") == f["id"]]
    assert len(spawns) == 2 and all(s["xp"] == 0 and s["hp"] == f["max_hp"] // 8 for s in spawns)
    assert len({o["id"] for o in b["fighters"]}) == len(b["fighters"])


def test_splitting_breaks_in_two_and_the_fight_goes_on():
    b, _, h, f = fight(["splitting"])
    eng._hit(b, h, f, f["hp"] + f["guard"] + 5)
    halves = [o for o in eng.foes(b) if o.get("spawn_of") == f["id"]]
    assert len(halves) == 2 and b["status"] == "active"
    for x in halves:
        eng._hit(b, h, x, 999)
    assert b["status"] == "victory"


def test_bursting_hits_every_hero_when_it_falls():
    b, _, h, f = fight(["bursting"])
    hp = h["hp"]
    eng._hit(b, h, f, 9999)
    assert h["hp"] == hp - max(1, round(f["hit"] * 0.5))


def test_bloodthirsty_heals_and_wounding_adds_a_wound_once_a_turn():
    b, _, h, f = fight(["vampiric", "wounding"])
    f["hp"] -= 40
    hp = f["hp"]
    h["guard"] = h["ward"] = 0
    lost = eng._hit(b, f, h, 20)
    eng._hit(b, f, h, 20)
    assert f["hp"] > hp and lost > 0
    assert sum(c["key"] == "junk:wound" or c.get("name") == "Wound" for c in h["discard"]) == 1


def test_sundering_knocks_guard_away():
    b, _, h, f = fight(["sundering"])
    h["guard"], h["ward"] = 20, 0
    hp = h["hp"]
    eng._hit(b, f, h, 10)
    assert h["guard"] == 8 and h["hp"] == hp  # 20 - 10//4 = 18 Guard, which then soaks the 10


def test_swift_attacks_twice_for_less():
    plain = foe_.build({"name": "X", "threat": "elite", "traits": []}, "e1", 10, 1.0, "normal", random.Random(1))
    swift = foe_.build({"name": "X", "threat": "elite", "traits": ["swift"]}, "e1", 10, 1.0, "normal", random.Random(1))
    a, b = plain["pattern"][0], swift["pattern"][0]
    assert b["hits"] == 2 and b["amount"] == round(a["amount"] * 0.6)


def test_spellwarded_starts_behind_ward():
    b, _, h, f = fight(["spellwarded"])
    assert f["ward"] == f["max_hp"] // 6


def test_elusive_halves_the_first_hit_each_round_and_protector_softens_others():
    b, _, h, f = fight(["elusive"])
    hp = f["hp"]
    eng._hit(b, h, f, 20)
    eng._hit(b, h, f, 20)
    assert hp - f["hp"] == 13 + 20
    b, _, h, f = fight(["protector"], n=2)
    other = eng.foes(b)[1]
    hp = other["hp"]
    eng._hit(b, h, other, 20)
    assert hp - other["hp"] == 15


def test_frenzied_grows_with_each_attack_up_to_four():
    b, rng, h, f = fight(["frenzied"])
    for _ in range(6):
        eng._act(b, f, {"kind": "attack", "amount": 1, "target": "pc"}, rng)
    assert f["statuses"]["might"] == 4


def test_warlord_rallies_when_another_falls():
    b, _, h, f = fight(["warlord"], n=2)
    eng._hit(b, h, eng.foes(b)[1], 9999)
    assert f["statuses"].get("might") == 1


def test_dread_frightens():
    b, _, h, f = fight(["dread"])
    eng._hit(b, f, h, 5)
    assert h["statuses"].get("frightened") == 1


def test_undying_rises_once():
    b, _, h, f = fight(["undying"])
    eng._hit(b, h, f, 9999)
    assert f["hp"] == f["max_hp"] // 4 and b["status"] == "active"
    eng._hit(b, h, f, 9999)
    assert b["status"] == "victory"


def test_stalker_goes_for_the_weakest():
    rng = random.Random(3)
    deck = [cat.card(f"t:{i}", "Strike", "attack", 1, "foe", [{"do": "damage", "amount": 10}]) for i in range(10)]
    a = eng.hero("Front", 100, 100, deck, level=10, uid="pc1")
    z = eng.hero("Back", 30, 100, deck, level=10, uid="pc2")
    z["row"] = "back"
    b = eng.start_battle(rng, [a, z], [{"name": "Shade", "threat": "elite", "traits": ["stalker"]}])
    f = eng.foes(b)[0]
    assert {eng._pick_target(b, f, rng) for _ in range(10)} == {"pc2"}


@pytest.mark.parametrize("trait", sorted(tr.TRAITS))
def test_every_trait_plays_whole_fights(trait):
    rng = random.Random(7)
    for i in range(3):
        heroes = [eng.hero("Mira", 120, 120, [cat.card(f"t:{j}", "Strike", "attack", 1, "row", [{"do": "damage", "amount": 6}])
                                              for j in range(10)], level=10)]  # fmt: skip
        b = eng.start_battle(random.Random(rng.random()), heroes,
                             [{"name": "A", "threat": "boss", "traits": [trait]}, {"name": "B", "threat": "standard", "traits": []}])  # fmt: skip
        for _ in range(60):
            if b["status"] != "active":
                break
            h = eng.get(b, "pc")
            for c in list(h["hand"]):
                ok, _ = eng.playable(b, h, c)
                if ok and eng.foes(b):
                    eng.play_card(b, rng, "pc", c["uid"], eng.foes(b)[0]["id"])
                if b["status"] != "active":
                    break
            if b["status"] == "active":
                eng.end_turn(b, rng, "pc")
        assert b["status"] != "active" or b["round"] > 20


def test_free_rein_foes_may_name_their_traits():
    nums, why = fr_foes.check({"hp": 1.2, "hit": 0.9, "traits": ["Thorns", "made-up", "swift", "undying"]})
    assert why is None and nums["traits"] == ["thorns", "swift"]
    assert "traits" not in fr_foes.check({"hp": 1, "hit": 1, "traits": []})[0]
    book = {**rb.standard(), "foes": {"briar beast": nums}}
    with rb.use(book):
        f = foe_.build({"name": "Briar Beast", "threat": "elite"}, "e1", 10, 1.0, "normal", random.Random(1))
    assert f["traits"] == ["thorns", "swift"]


def test_ordinary_fights_still_land_on_target_with_traits():
    for role in ("martial", "caster"):
        r = sim.fights(role, 5, n=30, encounters=sim.ORDINARY)
        assert r["win"] >= sim.TARGETS["ordinary_win"], (role, r)
