"""Rework stage 9: something new at every level, mastery past 50, the capstone card."""

from app.play.cards import abilities as cab
from app.play.cards import decks
from app.rules import growth
from app.rules import leveling as lvl
from app.rules import levels as lv
from tests.balance import hero
from tests.test_play import game  # noqa: F401  (fixture)


def test_every_level_of_a_rank_brings_something():
    assert [growth.kind(L) for L in range(1, 11)] == [
        "rank", "upgrade", "knack", "upgrade", "forge", "rank", "upgrade", "knack", "upgrade", "forge"]
    assert growth.upgrades_earned(1) == 0 and growth.upgrades_earned(5) == 2 and growth.upgrades_earned(100) == 40
    assert all(growth.step(L)["text"] for L in range(1, 101))


def test_a_knack_level_takes_the_players_pick_and_shows_in_fights():
    s = hero("martial", 1)
    s["knacks"] = {}
    klass = {"name": "Fighter", "data": {"abilities": [], "features": []}}
    s["xp"] = lvl.XP_TABLE[2]
    lvl.level_up(s, klass, lvl.LevelUpChoice())
    assert lvl.preview(s, klass)["knacks"]  # level 3 is a knack level
    got = lvl.level_up(s, klass, lvl.LevelUpChoice(knack="nimble"))
    assert got["knack"]["id"] == "nimble" and s["knacks"] == {"nimble": 1}
    before = cab.stats({**s, "knacks": {}})["evasion"]
    assert cab.stats(s)["evasion"] == round(before + 0.01, 3)
    s["knacks"]["nimble"] = growth.KNACK_MAX
    assert not growth.knack_open(s, "nimble")
    assert growth.auto_knack(s) != "nimble"


def test_past_fifty_abilities_are_mastered_and_level_96_brings_a_capstone():
    s = hero("caster", 10)
    assert not growth.mastered(s) and growth.capstone(s) is None
    s["level"] = lv.first_level(12)
    got = growth.mastered(s)
    assert len(got) == 2
    deck = decks.build_deck(s)
    marked = [c for c in deck if c.get("mastered")]
    assert marked and all(c["key"][8:] in got for c in marked)
    s["level"] = growth.CAPSTONE_LEVEL
    caps = [c for c in decks.build_deck(s) if c.get("capstone")]
    assert len(caps) == 1 and caps[0]["rarity"] == "legendary" and caps[0]["name"].startswith("Capstone")


def test_the_subclass_second_tier_masters_its_abilities():
    s = hero("martial", 10)
    s["subclass"] = {"id": "subclass:x", "name": "Iron Path"}
    s["powers"].append({"id": "sub-iron-will", "name": "Iron Will", "effect": "strike", "tier": 2, "level": 4, "kind": "technique", "area": False})
    assert "sub-iron-will" not in growth.mastered(s)
    s["level"] = growth.SUBCLASS_TIER_TWO
    assert "sub-iron-will" in growth.mastered(s)
    assert "second tier" in growth.step(growth.SUBCLASS_TIER_TWO, s)["text"]


def test_free_upgrades_from_levels(game):  # noqa: F811
    client, wid, pc, _ = game
    store = client.app.state.app.worlds.open(wid)
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    hero_ = store.get_character(pc["id"])
    hero_["level"] = 2
    from app.play import session

    session._save_character(store, hero_)
    deck = client.get(f"/api/worlds/{wid}/play/deck").json()
    assert deck["free_upgrades"] == 1
    card = next(c for c in deck["cards"] if not c.get("upgraded") and c["type"] != "junk")
    r = client.post(f"/api/worlds/{wid}/play/deck", json={"action": "level_upgrade", "card_id": card["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["free_upgrades"] == 0
    r = client.post(f"/api/worlds/{wid}/play/deck", json={"action": "level_upgrade", "card_id": card["id"]})
    assert r.status_code == 400

