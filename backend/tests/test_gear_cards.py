"""Stage 2 of the card power build: six rarities, six gear slots, capes, passives and card power."""

import random

import pytest

from app.play.cards import catalog as cat
from app.play.cards import decks
from app.play.cards import engine as eng
from app.play.cards import gear
from app.rules import items as itm
from tests.balance import hero


def wear(sheet, base, rarity="common", slot=None, **extra):
    item = itm.add_item(sheet, {**itm.make_item(base, rarity=rarity), **extra})
    itm.equip(sheet, item["id"], True, slot)
    return item


def test_six_rarities_grow_about_ten_percent_a_step():
    assert itm.RARITIES == ["common", "uncommon", "rare", "epic", "legendary", "unique"]
    hits = [cat.weapon_cards(itm.make_item("greatsword", rarity=r), 21)[0]["effects"][0]["amount"] for r in itm.RARITIES]
    assert hits == sorted(hits) and hits[-1] >= hits[0] * 1.4
    assert [cat.affix_count({"rarity": r}) for r in itm.RARITIES] == [0, 0, 1, 1, 2, 2]
    # The same item always gets the same extras.
    sword = itm.make_item("longsword", rarity="legendary")
    assert cat.weapon_cards(sword)[0]["effects"] == cat.weapon_cards(sword)[0]["effects"]
    assert itm.make_item("ring", rarity="epic")["level"] == 16


def test_slots_off_hand_and_trinkets():
    s = hero("martial", 5)
    main = wear(s, "shortsword")
    shield = wear(s, "shield")
    dagger = wear(s, "dagger", slot="offhand")
    assert dagger["offhand"] and main["equipped"] and not shield["equipped"]  # the off hand is taken
    assert itm.offhand(s["inventory"]) is dagger and itm.equipped(s["inventory"], "weapon") is main
    with pytest.raises(ValueError, match="light weapon"):
        itm.equip(s, wear(s, "longsword")["id"], True, "offhand")
    cards = decks.given(s)
    assert len([c for c in cards if c["key"].startswith("offhand:")]) == 3
    for base in ("cloak", "ring", "amulet"):
        wear(s, base)
    keys = [c["key"] for c in decks.given(s)]
    assert "cape:wrap" in keys and not any(k.startswith(("ring:", "amulet:")) for k in keys)
    from app.play.cards import feats

    assert len(feats.of(s)) == 2  # rings and amulets give feats now, not cards
    assert len([p for p in decks.passives(s) if p["kind"] != "feat"]) == 1  # the cape's
    # A second cape replaces the first.
    wear(s, "mantle")
    assert len([i for i in s["inventory"] if i["equipped"] and i["kind"] == "cape"]) == 1


def test_rare_capes_give_a_second_card_and_unique_capes_their_own():
    s = hero("martial", 6)  # level 26, where unique gear opens
    wear(s, "cloak", rarity="rare")
    assert len([c for c in decks.given(s) if c["key"].startswith("cape:")]) == 2
    cape = itm.add_item(s, gear.make_unique_cape("long-night", 11))
    itm.equip(s, cape["id"])
    assert cape["rarity"] == "unique" and cape["level"] == 26  # the unique floor
    p = decks.passives(s)
    assert {x["kind"] for x in p} == {"draw_first", "guard_first"}
    assert any(c["name"] == "Nightfall" for c in decks.given(s))


def test_passives_work_in_a_fight():
    s = hero("martial", 6)
    wear(s, "amulet", rarity="legendary")
    h = decks.fighter(s)
    h["passives"] = [{"kind": "ward_start", "n": 7, "source": "Amulet"}, {"kind": "draw_first", "n": 1, "source": "Cloak"},
                     {"kind": "might_start", "n": 2, "source": "Ring"}, {"kind": "guard_first", "n": 4, "source": "Cloak"}]
    b = eng.start_battle(random.Random(1), [h], [{"name": "Rat", "threat": "minion", "count": 1}])
    me = eng.get(b, "pc")
    assert me["ward"] >= 7 or any(e["type"] == "hit" for e in b["log"])
    brawn = round(h["stats"]["brawn"] * h["max_hp"])  # Strength's Guard at the start (cards.abilities)
    assert me["statuses"].get("might") == 2 and me["guard"] == 4 + brawn and len(me["hand"]) == eng.HAND_SIZE + 1
    assert any(e["type"] == "passive" for e in b["log"])


def test_card_power_starts_near_100_and_grows_with_level_and_rarity():
    new = [decks.card_power(hero(r, 1)) for r in ("martial", "skirmisher", "caster", "support", "hybrid")]
    assert all(80 <= cp <= 125 for cp in new), new
    low, high = hero("martial", 1), hero("martial", 10)
    assert decks.card_power(high) > 2.5 * decks.card_power(low)
    plain = hero("martial", 10)
    fancy = hero("martial", 10)
    for base in ("longsword", "chain_mail", "shield", "cloak", "ring", "amulet"):
        wear(fancy, base, rarity="legendary")
    assert decks.card_power(fancy) > decks.card_power(plain)
    view = decks.deck_view(fancy)
    assert view["card_power"] == decks.card_power(fancy)
    assert len([p for p in view["passives"] if p["kind"] != "feat"]) == 1  # the cape's; the rest are feats
    assert all(p["text"] for p in view["passives"])


def test_every_gear_card_sits_on_the_curve():
    for rarity in itm.RARITIES:
        for level in (1, 21, 50):
            for base in ("cloak", "ring", "amulet", "dagger", "greataxe", "plate", "shield"):
                item = {**itm.make_item(base, rarity=rarity), "id": f"x{base}{rarity}"}
                cards = (
                    gear.trinket_cards(item, level)
                    if item["kind"] in itm.TRINKETS
                    else cat.weapon_cards(item, level) if item["kind"] == "weapon"
                    else cat.guard_cards(item if item["kind"] == "armor" else None, item if item["kind"] == "shield" else None, level)
                )
                for c in cards:
                    assert cat.check(c, level) == [], (rarity, level, c)
                    if c["target"] == "self":  # no poisoning yourself
                        assert not [e for e in c["effects"] if e["do"] == "status"], c
    for key in gear.UNIQUE_CAPES:
        for c in gear.trinket_cards(gear.make_unique_cape(key), 50):
            assert c["rarity"] == "unique"
