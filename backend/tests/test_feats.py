"""Accessories and feats: two rings, two earrings, an amulet and a belt; each gives feats
built from the status kit's parts, scaled by rarity."""

import random

import pytest

from app.play.cards import catalog as cat
from app.play.cards import decks, feats
from app.play.cards import engine as eng
from app.play.cards import statuses as st
from app.play import relics as rel
from app.rules import items as itm
from tests.balance import hero


def wear(s, base, rarity="common", slot=None):
    item = itm.add_item(s, itm.make_item(base, rarity=rarity))
    itm.equip(s, item["id"], True, slot)
    return item


def test_two_rings_two_earrings_one_amulet_one_belt():
    s = hero("martial", 6)
    r1, r2 = wear(s, "ring"), wear(s, "ring")
    assert r1["equipped"] and r2["equipped"] and {r1["slot"], r2["slot"]} == {"ring1", "ring2"}
    r3 = wear(s, "ring", slot="ring1")  # a third replaces the one in the chosen slot
    assert r3["slot"] == "ring1" and not r1["equipped"] and r2["equipped"]
    e1, e2 = wear(s, "earring"), wear(s, "earring")
    assert e1["equipped"] and e2["equipped"]
    a1, a2 = wear(s, "amulet"), wear(s, "amulet")
    assert a2["equipped"] and not a1["equipped"]
    b = wear(s, "belt")
    assert itm.slot_of(b) == "belt" and itm.slot_of(e2) == "earring2"
    worn = [i for i in s["inventory"] if i["equipped"] and i["kind"] in itm.ACCESSORIES]
    assert len(worn) == 6 and len(feats.of(s)) == 6
    itm.equip(s, r3["id"], False)
    assert "slot" not in r3


def test_rarity_scales_feats_and_rare_gives_two():
    item = {"id": "x1", "kind": "belt", "rarity": "common", "name": "Belt"}
    assert len(feats.of_item(item, 10)) == 1
    assert len(feats.of_item({**item, "rarity": "rare"}, 10)) == 2
    for fid in feats.FIGHT:
        low = feats.make(fid, 20, {"rarity": "common"})
        high = feats.make(fid, 20, {"rarity": "legendary"})
        sig = feats.make(fid, 20, {"rarity": "unique"}, feats.SIGNATURE)
        assert feats.value(high) >= feats.value(low) and feats.value(sig) >= feats.value(high)
        assert all(p["part"] in st.PARTS for p in low["def"]["parts"])
    assert feats.make("lucky", 1, {"rarity": "unique"})["n"] > feats.make("lucky", 1, {"rarity": "common"})["n"]


def test_fight_feats_start_every_fight_and_count_in_card_power():
    s = hero("martial", 4)
    before = decks.card_power(s)
    item = itm.add_item(s, {**itm.make_item("belt", rarity="rare"), "id": "belt-a"})
    itm.equip(s, item["id"])
    fight = [f for f in feats.of(s) if f["kind"] == "fight"]
    assert fight, feats.of(s)
    assert decks.card_power(s) > before
    me = decks.fighter(s, "pc", "player")
    battle = eng.start_battle(random.Random(1), [me], [{"name": "Wolf", "threat": "standard", "count": 1}])
    hero_ = next(f for f in battle["fighters"] if f["id"] == "pc")
    for f in fight:
        assert f["def"]["id"] in hero_["statuses"] or f["def"]["fades"]["how"] != "never"
        assert f["def"]["id"] in battle["status_defs"]
    names = {d["name"] for d in st.describe(hero_["statuses"], battle["status_defs"])}
    assert any(f["name"] == n for f in fight for n in names) or any(f["def"]["fades"]["how"] != "never" for f in fight)


@pytest.mark.parametrize("what", ["check", "gold", "xp"])
def test_outside_feats_add_to_checks_gold_and_xp(what):
    fid = {"check": "lucky", "gold": "prospector", "xp": "quick_study"}[what]
    s = {"level": 10, "inventory": []}
    for n in range(200):  # find an accessory whose feats include this one
        item = {"id": f"i{n}", "kind": "ring" if what != "xp" else "earring", "rarity": "common", "equipped": True, "name": "x"}
        if [f["id"] for f in feats.of_item(item, 10)] == [fid]:
            s["inventory"] = [item]
            break
    assert feats.bonus(s, what) >= 1 and rel.bonus(s, what) >= 1


def test_accessories_drop_and_sell():
    assert {"earring", "belt"} <= set(b for b, v in itm.BASES.items() if v["kind"] in itm.WEARABLE)
    assert cat.rarity_rank({"rarity": "unique"}) == 5
