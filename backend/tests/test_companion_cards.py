"""Rework stage 14: companions on cards. Deeds move approval, bond cards, everyday lines,
the bench at camp, and a companion's goal as a chain of delves."""

import random

from app.play import approval as apv
from app.play import banter, grind
from app.play.cards import bonds
from app.play.hubs import core as hcore
from tests.conftest import as_hero
from tests.test_grind import _cards, _stand_on, _store, _sturdy
from tests.test_play import game, recruit  # noqa: F401  (fixture)


def _c(likes, dislikes, alignment="true neutral", approval=0):
    return {"id": "c", "name": "Mara Vey", "alignment": alignment,
            "companion": {"likes": likes, "dislikes": dislikes, "approval": approval}}  # fmt: skip


def test_likes_and_dislikes_are_read_into_deeds():
    c = _c(["protecting the weak", "hard-won knowledge"], ["cowardice", "cruelty to animals"])
    d = apv.deeds(c)
    assert d["likes"][:2] == ["kindness", "lore"] and "bold" in d["likes"]
    assert d["dislikes"] == ["careful", "cruelty"]
    # Words the code can't read fall back on alignment.
    assert apv.deeds(_c(["sunsets"], ["rain"], "lawful good")) == {"likes": ["quest", "kindness"], "dislikes": ["cruelty"]}


def test_approval_moves_by_deeds_at_most_fifteen_a_day():
    c = _c([], [])
    c["companion"]["deeds"] = {"likes": ["quest"], "dislikes": ["cruelty"]}
    assert apv.record([c], "quest", 1)[0]["delta"] == 6
    apv.record([c], "quest", 1)
    assert apv.record([c], "quest", 1)[0]["delta"] == 3  # 15 for the day
    assert apv.record([c], "quest", 1) == []
    assert apv.record([c], "quest", 2)[0]["delta"] == 6  # a new day
    assert apv.record([c], "boss", 2) == []  # they don't care
    assert apv.record([c], "camp", 2)[0]["delta"] == 1  # everyone likes being heard
    assert apv.record([c], "cruelty", 2)[0]["delta"] == -4


def test_bond_cards_come_with_approval():
    c = {"id": "c1", "name": "Mara Vey", "class_role": "support", "companion": {"approval": 10}}
    assert bonds.cards([c], 10) == []
    c["companion"]["approval"] = 25
    card = bonds.cards([c], 10)[0]
    assert card["rarity"] == "uncommon" and card["name"] == "Mara's Steadying Word" and card["bond"] == "c1"
    c["companion"]["approval"] = 70
    assert bonds.cards([c], 10)[0]["rarity"] == "rare"


def test_everyday_lines_come_from_the_bank():
    warm = banter.line(_c([], [], approval=50), "boss", random.Random(1), foe="the Wyrm", hero="Ana")
    assert warm in [t.format(foe="the Wyrm", hero="Ana", name="Mara Vey", place="this place") for t in banter.LINES["boss"]["warm"]]
    cold = banter.line(_c([], [], approval=-50), "arrive", random.Random(1), place="Brindle")
    assert "Brindle" in cold and cold in [t.format(place="Brindle", hero="friend", name="", foe="") for t in banter.LINES["arrive"]["cool"]]


def test_a_friendly_companion_lends_a_card_in_fights(game):  # noqa: F811
    client, wid, pc, dm = game
    _cards(client, wid, pc)
    buddy = recruit(client, wid)["companions"][0]
    _sturdy(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    c = store.get_character(buddy["id"])
    c["companion"]["approval"] = 30
    hcore._save_character(store, c)
    spot = next(s for s in grind.compute(store) if s["foes"])
    _stand_on(client, wid, pc, spot)
    r = client.post(f"/api/worlds/{wid}/play/grind/fight")
    assert r.status_code == 200, r.text
    as_hero(pc["id"])
    battle = store.get_meta("play")["combat"]
    me = next(f for f in battle["fighters"] if f.get("character_id") == pc["id"])
    lent = [x for x in me["deck"] if x.get("bond") == buddy["id"]]
    assert len(lent) == 1 and lent[0]["rarity"] == "uncommon"


def test_bench_at_camp_and_goal_as_delves(game):  # noqa: F811
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    buddy = recruit(client, wid)["companions"][0]
    state = client.post(f"/api/worlds/{wid}/play/rest").json()
    quest = state["quests"][0]
    assert grind.compute(_store(client, wid))
    assert all(o.get("kind") == "delve" and o.get("target_id") for o in quest["objectives"])
    r = client.post(f"/api/worlds/{wid}/play/companion/bench", json={"companion_id": buddy["id"], "on": True})
    assert r.status_code == 200, r.text
    state = r.json()
    assert state["companions"] == [] and state["benched"][0]["id"] == buddy["id"]
    state = client.post(f"/api/worlds/{wid}/play/companion/bench", json={"companion_id": buddy["id"], "on": False}).json()
    assert state["companions"][0]["id"] == buddy["id"] and state["benched"] == []
