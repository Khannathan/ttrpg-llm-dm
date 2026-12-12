"""Classes and their deck gimmicks (stage 5a): the world builder gives every class its own
gimmick, word and lanes; ability cards carry a gimmick rider on the value curve; a player may
pick any gimmick (or none) at creation; the codex says how a class plays."""

import pytest

from app.play.cards import catalog as cat
from app.play.cards import decks
from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks import riders as rd
from app.rules import sim
from tests.test_characters import base_choices, world  # noqa: F401  (fixture)

ALL = tuple(sorted(gm.REGISTRY))


# ---- the world builder's picks ---------------------------------------------------------------


def test_every_class_gets_a_different_real_gimmick():
    classes = [{"name": f"Class {i}", "role": role} for i, role in enumerate(["martial", "caster", "support", "skirmisher", "hybrid"] * 6)]
    out = gm.assign(classes)
    ids = [c["gimmick"] for c in out]
    assert all(i in gm.REGISTRY for i in ids)
    assert len(set(ids[: len(ALL)])) == len(ALL)  # no repeats until all 28 are taken
    for c in out[:10]:
        g = gm.get(c["gimmick"])
        assert c["role"] in g.roles  # free ones that fit the role come first
        assert len(c["gimmick_lanes"]) == 2 and set(c["gimmick_lanes"]) <= set(g.lanes)
        assert c["gimmick_word"] == g.resource


def test_the_models_pick_is_kept_when_it_is_real_and_free():
    out = gm.assign([
        {"name": "Ash Monk", "role": "skirmisher", "gimmick": "flow", "gimmick_word": "Breath", "gimmick_lanes": ["chain"]},
        {"name": "Copycat", "role": "caster", "gimmick": "flow"},  # taken: code picks another
        {"name": "Odd", "role": "support", "gimmick": "dragons", "gimmick_word": "a word far too long"},
    ])
    assert out[0]["gimmick"] == "flow" and out[0]["gimmick_word"] == "Breath" and out[0]["gimmick_lanes"][0] == "chain"
    assert out[1]["gimmick"] not in ("flow", "") and "caster" in gm.get(out[1]["gimmick"]).roles
    assert out[2]["gimmick"] in gm.REGISTRY and out[2]["gimmick_word"] == gm.get(out[2]["gimmick"]).resource


def test_the_prompt_menu_names_every_gimmick():
    from app.worldgen.prompts import classes_task
    from app.worldgen.settings import WorldSettings

    text = classes_task(WorldSettings(prompt="a world of rivers"), 6)
    assert all(f"- {gid} (" in text for gid in ALL)


# ---- riders on ability cards ------------------------------------------------------------------


@pytest.mark.parametrize("level", [1, 10, 40, 100])
@pytest.mark.parametrize("gid", ALL)
def test_riders_keep_ability_cards_near_their_old_value(gid, level):
    for effect in ("attack", "heal", "strike"):
        card = cat.ability_card({"name": "Bolt", "effect": effect, "tier": 1, "kind": "spell"}, level, True, 2)
        out = rd.ride(card, gid, level)
        if not out.get("rider"):
            continue
        before, after = cat.value(card, level), cat.value(out, level)
        assert abs(after - before) <= rd.DRIFT * before + 1e-9, (gid, effect, before, after)
        assert out["gimmick"] == gid
        assert not [p for p in cat.check(out, level) if "too" not in p]  # no broken rules


def test_most_gimmicks_ride_a_plain_attack_spell():
    card = cat.ability_card({"name": "Bolt", "effect": "attack", "tier": 1, "kind": "spell"}, 10, True, 2)
    riding = [gid for gid in ALL if rd.ride(card, gid, 10).get("rider")]
    assert len(riding) >= len(ALL) - 2


def test_foe_riders_never_ride_heals():
    heal = cat.ability_card({"name": "Mend", "effect": "heal", "tier": 1, "kind": "spell"}, 10, True, 2)
    for gid in ("quarry", "reckoning", "rot", "elements"):
        assert not rd.ride(heal, gid, 10).get("rider")


def test_a_heros_ability_cards_carry_their_gimmick():
    sheet = sim.hero("caster", 3, gimmick="flow")
    abilities = [c for c in decks.given(sheet) if str(c["key"]).startswith("ability:")]
    assert abilities and any(c.get("rider") == "flow" for c in abilities)
    plain = sim.hero("caster", 3)  # gimmick "none": no riders
    assert not any(c.get("rider") for c in decks.given(plain))


def test_class_cards_come_from_the_classes_lanes():
    for gid in ALL:
        g = gm.get(gid)
        open_lanes = sorted({r["lane"] for r in g.recipes if r["rarity"] == "common" and r["key"] not in g.starters and r.get("lane")})
        lanes = open_lanes[:2]
        picks = gm.class_picks(gid, "hero-1", lanes)
        assert len(picks) == 2 and [gm.recipe(k)["lane"] for k in picks][: len(lanes)] == lanes, (gid, picks)


def test_the_battle_bar_uses_the_classes_word():
    from app.play.cards import engine as eng

    sheet = sim.hero("skirmisher", 3, gimmick="flow")
    sheet["class"] = {**sheet["class"], "gimmick": "flow", "gimmick_word": "Breath", "gimmick_lanes": ["chain", "finisher"]}
    h = decks.fighter(sheet)
    assert h["gimmick"]["word"] == "Breath"
    import random

    b = eng.start_battle(random.Random(1), [h], [{"name": "Ogre", "threat": "boss"}])
    me = next(v for v in eng.view(b, "pc")["fighters"] if v["id"] == "pc")
    assert me["gimmick"]["label"] == "Breath (Flow)"
    info = decks.gimmick_info(sheet)
    assert info["resource"] == "Breath" and info["class_lanes"] == ["chain", "finisher"] and "Breath" in info["how"]


# ---- the creator and the codex ------------------------------------------------------------------


def test_world_classes_have_gimmicks_and_heroes_may_pick_any(world):  # noqa: F811
    client, wid = world
    opts = client.get(f"/api/worlds/{wid}/character-options").json()
    assert {g["id"] for g in opts["gimmicks"]} == set(ALL)
    assert all(len(g["starters"]) == 2 and g["starters"][0]["text"] for g in opts["gimmicks"])
    owns = [k["data"].get("gimmick") for k in opts["classes"]]
    assert all(o in gm.REGISTRY for o in owns) and len(set(owns)) == len(owns)

    hero = client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts)).json()
    assert hero["class"]["gimmick"] == owns[0] and "gimmick" not in hero
    other = next(g for g in ALL if g != owns[0])
    picked = client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts, name="Bram", gimmick=other)).json()
    assert picked["gimmick"] == other and gm.of_sheet(picked) == other
    plain = client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts, name="Cid", gimmick="none")).json()
    assert gm.of_sheet(plain) == ""
    odd = client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts, name="Dot", gimmick="dragons")).json()
    assert "gimmick" not in odd and gm.of_sheet(odd) == owns[0]

    lore = client.get(f"/api/worlds/{wid}/lore", params={"category": "class"}).json()
    entry = next(e for e in lore if e["entity_id"] == opts["classes"][0]["id"])
    assert entry["how_it_plays"].startswith("Deck gimmick: " + gm.get(owns[0]).name)
    one = client.get(f"/api/worlds/{wid}/lore/{entry['id']}").json()
    assert one["how_it_plays"] == entry["how_it_plays"]


def test_a_player_class_gets_a_gimmick(world):  # noqa: F811
    client, wid = world
    form = {"name": "Tidecaller", "description": "Sailors who bargain with the drowned.", "role": "caster", "key_ability": "WIS",
            "uses_magic": True, "magic_source": "the drowned", "features": [{"name": "Salt Ward", "description": "Brine wards."}],
            "gimmick": "echoes", "gimmick_word": "Tides"}  # fmt: skip
    k = client.post(f"/api/worlds/{wid}/classes", json={"form": form}).json()
    assert k["data"]["gimmick"] == "echoes" and k["data"]["gimmick_word"] == "Tides" and len(k["data"]["gimmick_lanes"]) == 2
    draft = client.post(f"/api/worlds/{wid}/classes/draft", json={"concept": "a smith who forges spells"}).json()["form"]
    assert draft["gimmick"] in gm.REGISTRY
