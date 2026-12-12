"""Stage 6: pick-one-of-three card rewards, a card of your own every 5 levels, decks of
12-30, and the card library."""

import random

import pytest

from app.play.cards import catalog as cat
from app.play.cards import decks
from app.play.cards import forge as fg
from app.play.cards import gimmicks as gm
from app.play.cards import rewards as rw
from app.rules import sim
from tests.test_play import game  # noqa: F401  (fixture)


def _hero(gimmick="flow", level=10, role="skirmisher"):
    """A hero at hero level ``level`` (sim.hero counts in ranks of five levels)."""
    s = sim.hero(role, max(1, min(10, (level - 1) // 5 + 1)), gimmick=gimmick)
    s["level"] = level
    decks.record(s)
    return s


def test_decks_hold_twelve_to_thirty():
    assert (decks.MIN_DECK, decks.MAX_DECK) == (12, 30)


@pytest.mark.parametrize("source", sorted(rw.ODDS))
def test_an_offer_is_three_different_cards_on_the_curve(source):
    s = _hero()
    for seed in range(8):
        o = rw.offer(s, source, random.Random(seed))
        assert len(o["cards"]) == 3 and len({c["key"] for c in o["cards"]}) == 3
        for c in o["cards"]:
            assert not cat.check(c, int(s["level"])), (c["name"], cat.check(c, int(s["level"])))
        assert sum(1 for c in o["cards"] if c.get("gimmick") == "flow") >= 1
    assert len(s["deck"]["offers"]) == rw.MAX_WAITING  # the oldest go


def test_world_bosses_offer_rarer_cards_than_quests():
    def rarity(source):
        s = _hero()
        ranks = [cat.RARITY_ORDER.index(c["rarity"]) for i in range(40) for c in rw.offer(s, source, random.Random(i))["cards"]]
        return sum(ranks) / len(ranks)

    assert rarity("world_boss") > rarity("region_boss") > rarity("quest")


def test_a_plain_hero_gets_neutral_cards():
    s = _hero(gimmick="none")
    o = rw.offer(s, "quest", random.Random(1))
    assert all(not c.get("gimmick") for c in o["cards"])


def test_picking_keeps_one_and_passing_keeps_none():
    s = _hero()
    o = rw.offer(s, "quest", random.Random(2))
    got = rw.take(s, o["id"], 1)
    assert got["name"] == o["cards"][1]["name"] and not got["waiting"]
    assert any(c["id"] == got["id"] for c in decks.build_deck(s))
    assert not s["deck"]["offers"]
    o = rw.offer(s, "quest", random.Random(3))
    assert rw.take(s, o["id"], None) is None and not s["deck"]["offers"]
    with pytest.raises(rw.RewardError):
        rw.take(s, o["id"], 0)


def test_a_full_deck_still_takes_rewards_and_offers_a_swap():
    s = _hero()
    while len(decks.build_deck(s)) < decks.MAX_DECK:
        rw.add_card(s, rw.offer(s, "quest", random.Random(len(s["deck"]["earned"])))["cards"][0], "test")
    o = rw.offer(s, "world_boss", random.Random(9))
    got = rw.take(s, o["id"], 0)
    assert got["waiting"] and got["id"] in s["deck"]["left_out"]
    assert len(decks.build_deck(s)) == decks.MAX_DECK
    out = decks.build_deck(s)[0]["id"]
    rw.swap(s, got["id"], out)
    ids = {c["id"] for c in decks.build_deck(s)}
    assert got["id"] in ids and out not in ids and len(ids) == decks.MAX_DECK
    with pytest.raises(rw.RewardError):
        rw.swap(s, got["id"], out)


def test_a_card_of_your_own_every_five_levels():
    s = _hero(level=4)
    assert rw.forges_owed(s) == 0
    s["level"] = 5
    assert rw.forges_owed(s) == 1
    s["deck"]["forged"] = 1
    assert rw.forges_owed(s) == 0
    s["level"] = 12
    assert rw.forges_owed(s) == 1


@pytest.mark.parametrize("gid", ["none", *sorted(gm.REGISTRY)])
def test_whatever_the_model_answers_a_made_card_is_on_the_curve(gid):
    s = _hero(gimmick=gid, level=10)
    parts = list(fg.menu(gm.of_sheet(s))) + ["made-up"]
    rng = random.Random(gid)
    for _ in range(20):
        d = {"name": "Mine", "type": rng.choice([*fg.TYPES, "odd"]), "cost": rng.randint(0, 3), "target": rng.choice(cat.TARGETS),
             "parts": [{"part": rng.choice(parts), "share": rng.random()} for _ in range(rng.randint(1, 3))],
             "keywords": rng.sample(fg.KEYWORDS, rng.randint(0, 2))}  # fmt: skip
        c = fg.compose(d, s)
        assert not cat.check(c, 10) and c["rarity"] == fg.RARITY and c["name"] == "Mine"


def test_a_made_card_uses_the_parts_asked_for():
    s = _hero(gimmick="thrall", level=10, role="caster")
    c = fg.compose({"name": "Bone Lash", "type": "attack", "cost": 1, "target": "foe",
                    "parts": [{"part": "damage", "share": 0.6}, {"part": "feed", "share": 0.4}]}, s)  # fmt: skip
    assert [e["do"] for e in c["effects"]] == ["damage", "feed"] and c["gimmick"] == "thrall"


def test_the_library_lists_every_card_and_marks_yours():
    s = _hero()
    lib = rw.library(s)
    g = gm.get("flow")
    assert lib["gimmick"] == g.name
    keys = {c["key"] for c in lib["cards"]}
    assert {r["key"] for r in g.recipes} <= keys
    assert all(c["owned"] for c in lib["cards"] if c["key"] in g.starters)


def test_rewards_through_the_game(game, monkeypatch):  # noqa: F811
    from app.play import shop
    from app.skills import jobs

    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = client.app.state.app.worlds.open(wid)
    hero = store.get_character(pc["id"])
    rw.offer(hero, "region_boss", random.Random(1))
    hero["level"] = 5
    store.put_character(hero["name"], {k: v for k, v in hero.items() if k not in ("id", "name", "owner")}, owner="player", character_id=hero["id"])
    info = client.get(f"/api/worlds/{wid}/play/deck").json()
    assert len(info["rewards"]["offers"]) == 1 and info["rewards"]["forges"] == 1
    o = info["rewards"]["offers"][0]
    before = info["active"]
    after = client.post(f"/api/worlds/{wid}/play/deck", json={"action": "pick", "card_id": f"{o['id']}:2"}).json()
    assert not after["rewards"]["offers"] and after["active"] == before + 1
    assert any(c["name"] == o["cards"][2]["name"] for c in after["cards"])
    lib = client.get(f"/api/worlds/{wid}/play/deck/library").json()
    assert lib["cards"]

    async def fake_design(llm, sheet, prompt):
        return fg.compose({"name": "Tidebreaker", "type": "attack", "cost": 1, "target": "foe", "parts": [{"part": "damage", "share": 1}]}, sheet)

    monkeypatch.setattr(fg, "design", fake_design)
    assert client.post(f"/api/worlds/{wid}/play/deck/forge/keep").status_code == 400  # nothing made yet
    draft = client.post(f"/api/worlds/{wid}/play/deck/forge", json={"prompt": "a wave that breaks shields"}).json()
    assert draft["name"] == "Tidebreaker" and draft["text"]
    kept = client.post(f"/api/worlds/{wid}/play/deck/forge/keep").json()
    assert kept["rewards"]["forges"] == 0 and any(c["name"] == "Tidebreaker" for c in kept["cards"])
    assert client.post(f"/api/worlds/{wid}/play/deck/forge", json={"prompt": "another"}).status_code == 400

    monkeypatch.setattr(shop, "settlement_here", lambda store: {"id": "t", "name": "Brindle", "kind": "city"})
    monkeypatch.setattr(jobs, "has_guild", lambda town: True)
    monkeypatch.setattr(rw, "trainer_price", lambda level: 1)
    trained = client.post(f"/api/worlds/{wid}/play/deck", json={"action": "train"}).json()
    assert len(trained["rewards"]["offers"]) == 1
    passed = client.post(f"/api/worlds/{wid}/play/deck", json={"action": "pass", "card_id": trained["rewards"]["offers"][0]["id"]}).json()
    assert not passed["rewards"]["offers"]
