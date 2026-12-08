"""Stage 3 of the card power build: drops everywhere, scrolls, salvage, binding."""

import random
from collections import Counter

import pytest

from app.play import loot
from app.play import trade
from app.play.cards import decks
from app.rules import items as itm
from tests.balance import hero
from conftest import as_hero
from tests.test_play import game  # noqa: F401  (fixture)


def test_drop_chances_and_rarity_odds():
    rng = random.Random(1)
    n = 4000
    got = [loot.roll_drops(rng, [{"name": "Rat", "threat": "minion"}], 5) for _ in range(n)]
    assert 0.03 < sum(map(len, got)) / n < 0.07  # minions: about 5%
    drops = [loot.roll_drops(rng, [{"name": "Ogre", "threat": "elite"}], 5) for _ in range(n)]
    assert 0.35 < sum(map(len, drops)) / n < 0.45
    flat = [i for d in drops for i in d]
    scrolls = sum(i["kind"] == "scroll" for i in flat) / len(flat)
    assert 0.15 < scrolls < 0.25  # about one in five
    plain = Counter(loot._rarity(rng, "standard") for _ in range(n))
    assert 0.55 < plain["common"] / n < 0.65 and plain["legendary"] < n * 0.02
    elite = Counter(loot._rarity(rng, "elite") for _ in range(n))
    assert elite["common"] < plain["common"]  # tougher foes roll twice and keep the best
    assert all(loot._rarity(rng, "boss") != "common" for _ in range(200))
    assert "unique" not in plain  # uniques come from grind spots, not ordinary drops


def test_drops_need_the_level_and_legendary_binds():
    rng = random.Random(3)
    items = [i for _ in range(400) for i in loot.roll_drops(rng, [{"name": "Wyrm", "threat": "boss"}], 23, "pc:me")]
    gear = [i for i in items if i["kind"] in itm.WEARABLE]
    assert gear and all(i["level"] >= 23 for i in gear)
    legendary = [i for i in items if i["rarity"] == "legendary"]
    assert legendary and all(i["bound"] == "pc:me" for i in legendary)
    assert not any(i.get("bound") for i in items if i["rarity"] in ("common", "uncommon", "rare", "epic"))
    named = [i for i in gear if i["rarity"] in ("rare", "epic", "legendary")]
    assert all(i["name"] != i["type_label"] for i in named)  # "Ashen longsword"


def test_bound_items_cant_be_traded():
    s = hero("martial", 6)
    s["gold"] = 0
    sword = itm.add_item(s, loot.bind(itm.make_item("longsword", rarity="legendary", level=26), "pc:me"))
    with pytest.raises(trade.TradeError, match="bound"):
        trade._check_offer(s, [{"id": sword["id"]}], 0)


def test_scrolls_teach_a_card_for_good():
    s = hero("caster", 2)
    scroll = itm.add_item(s, loot.make_scroll(random.Random(2), "rare", 6))
    assert scroll["kind"] == "scroll" and scroll["card"]["rarity"] == "rare" and not scroll["card"].get("spend")
    before = len(decks.collection(s))
    card = loot.learn(s, scroll["id"])
    assert card["id"].startswith("earned:") and len(decks.collection(s)) == before + 1
    assert not [i for i in s["inventory"] if i["id"] == scroll["id"]]
    with pytest.raises(loot.LootError):
        loot.learn(s, scroll["id"])
    # A learned card nobody wants goes for gold.
    gold = s.get("gold", 0)
    note = loot.salvage_card(s, card["id"])
    assert s["gold"] == gold + loot.CARD_GOLD["rare"] and "for" in note
    assert len(decks.collection(s)) == before
    with pytest.raises(loot.LootError, match="learned"):
        loot.salvage_card(s, decks.collection(s)[0]["id"])  # gear cards come and go with the gear


def test_salvage_for_gold_or_materials(game):  # noqa: F811
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])
    store = client.app.state.app.worlds.open(wid)
    hero_ = store.get_character(pc["id"])
    sword = itm.add_item(hero_, itm.make_item("longsword", rarity="rare", level=12))
    cloak = itm.add_item(hero_, itm.make_item("cloak", rarity="epic", level=30))
    scroll = itm.add_item(hero_, loot.make_scroll(random.Random(1), "common", 1))
    store.put_character(hero_["name"], {k: v for k, v in hero_.items() if k not in ("id", "owner", "name", "created_at")}, owner=hero_["owner"], character_id=hero_["id"])
    gold = hero_["gold"]
    r = client.post(f"/api/worlds/{wid}/play/salvage", json={"item_id": sword["id"], "into": "gold"})
    assert r.status_code == 200, r.text
    me = r.json()["character"]
    assert me["gold"] == gold + round(sword["price"] * 0.25)
    me = client.post(f"/api/worlds/{wid}/play/salvage", json={"item_id": cloak["id"], "into": "materials"}).json()["character"]
    mats = [i for i in me["inventory"] if i.get("source") == "salvage"]
    assert mats and mats[0]["material"]["kind"] == "beasts" and mats[0]["qty"] == 2 and mats[0]["material"]["tier"] == 3
    assert client.post(f"/api/worlds/{wid}/play/salvage", json={"item_id": scroll["id"], "into": "materials"}).status_code == 400
    r = client.post(f"/api/worlds/{wid}/play/learn", json={"item_id": scroll["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["character"]["deck"]["earned"][0]["name"] == scroll["card"]["name"]
    assert loot.salvage_materials(itm.make_item("longbow"))[1] == "woods"
    assert loot.salvage_materials(itm.make_item("ring", rarity="legendary"))[1:] == ("bars", 4, 3)
