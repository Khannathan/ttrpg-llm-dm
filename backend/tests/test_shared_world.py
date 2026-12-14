"""Shared world, personal story: shared fog, raids with a day's warning, and other heroes'
deeds reaching the DM and the News."""

import random

from app.play import chronicle as chron
from app.play import fog, guilds, raids, renown
from app.play import world as wld
from app.storage.world_store import ADVENTURE, HERO
from tests.conftest import as_hero
from tests.test_grind import _cards, _play_out, _store, _sturdy
from tests.test_play import game  # noqa: F401  (fixture)


def _town(store):
    """A town the party isn't standing in."""
    here = (store.get_meta("party") or {}).get("hex")
    return next(t for t in store.list_entities("settlement") if t["data"].get("hex") and t["data"]["hex"] != here)


def test_guildmates_share_what_they_uncover(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    store.set_world_meta(guilds.META, {"g1": {"id": "g1", "members": [pc["id"], "friend"]}})
    ADVENTURE.set("friend")
    store.set_meta("play", {"turn": 0})
    store.set_meta("revealed", [[0, 0]])
    ADVENTURE.set("stranger")
    store.set_meta("play", {"turn": 0})
    store.set_meta("revealed", [[0, 0]])
    as_hero(pc["id"])
    fog.reveal(store, [[40, 40], [41, 40]])
    assert [40, 40] in fog.seen(store)
    assert [40, 40] in store.get_adventure_meta("friend", "revealed")
    assert [0, 0] in store.get_adventure_meta("friend", "revealed")  # kept what they had
    assert store.get_adventure_meta("stranger", "revealed") == [[0, 0]]  # not in the guild


def test_with_fog_for_everyone_every_hero_sees_it(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    fog.reveal(store, [[30, 30]])  # before the switch: gathered when it's turned on
    r = client.patch(f"/api/worlds/{wid}/settings", json={"fog_sharing": "everyone"})
    assert r.status_code == 200, r.text
    ADVENTURE.set("stranger")
    store.set_meta("revealed", [[0, 0]])
    assert [30, 30] in fog.seen(store)
    as_hero(pc["id"])
    fog.reveal(store, [[31, 30]])
    ADVENTURE.set("stranger")
    assert [31, 30] in fog.seen(store) and [0, 0] in fog.seen(store)


def test_a_raid_is_announced_a_day_ahead_and_lands_if_nobody_comes(game, monkeypatch):
    client, wid, pc, _ = game
    store = _store(client, wid)
    ADVENTURE.set("")
    town = _town(store)
    monkeypatch.setattr(raids, "RAID_ODDS", 10.0)
    monkeypatch.setattr(raids, "HERE_SHARE", 1.0)
    items = wld.tick(store, random.Random(1), here_ids={town["id"]})
    raid = raids.at(store, town["id"])
    assert raid and raid["due"] == wld._day(store) + 1
    assert any(i["kind"] == "raid_warning" and town["id"] in i["about"] for i in items)
    assert any(m["town_id"] == town["id"] for m in client.get(f"/api/worlds/{wid}/map").json()["raids"])
    before = wld.state(store)["towns"][town["id"]]["prosperity"]
    monkeypatch.setattr(raids, "RAID_ODDS", 0.0)
    store.set_meta("clock", {**(store.get_meta("clock") or {}), "day": raid["due"]})
    items = wld.tick(store, random.Random(2))
    assert any(i["kind"] == "raided" for i in items)
    assert raids.at(store, town["id"]) is None
    after = wld.state(store)["towns"][town["id"]]
    assert after["prosperity"] == max(1, before - 1)
    assert any(e["kind"] == "raided" for e in wld.town_effects(store, town))


def test_heroes_in_town_can_drive_off_the_raid(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    _sturdy(client, wid, pc)
    store = _store(client, wid)
    town = _town(store)
    w = wld.state(store)
    w.setdefault("raids", {})[town["id"]] = {"due": wld._day(store) + 1, "by": None, "announced": 1}
    store.set_world_meta("world", w)
    as_hero(pc["id"])
    assert client.post(f"/api/worlds/{wid}/play/raid/defend").status_code == 400  # not there yet
    store.set_meta("party", {"hex": town["data"]["hex"]})
    news = client.get(f"/api/worlds/{wid}/play/world").json()
    assert [r["here"] for r in news["raids"]] == [True]
    gold = store.get_character(pc["id"])["gold"]
    state = client.post(f"/api/worlds/{wid}/play/raid/defend").json()
    assert store.get_meta("play")["combat"]["raid"]["town_id"] == town["id"]
    state = _play_out(client, wid, state)
    assert any(m["data"].get("repelled") for m in state["messages"])
    assert raids.at(store, town["id"]) is None
    hero = store.get_character(pc["id"])
    assert hero["gold"] > gold
    assert renown.of(hero, town["data"]["region_id"])["points"] > 0
    assert any(e["kind"] == "raid_repelled" for e in chron.recent(store))
    assert store.standings()[town["id"]]["affinity"] > 0 or store.standings()[town["id"]]["history"]


def test_other_heroes_deeds_nearby_reach_the_dm(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    here = store.get_meta("party")["hex"]
    chron.record(store, "boss_slain", "My own deed.", hex=here)
    HERO.set("someone")
    ADVENTURE.set("someone")
    chron.record(store, "boss_slain", "Vela slew the Marsh Hag.", hex=here)
    chron.record(store, "boss_slain", "Far away deed.", hex=[here[0] + 40, here[1]])
    as_hero(pc["id"])
    heard = chron.heard_near(store, here)
    assert "Vela slew the Marsh Hag." in heard
    assert "My own deed." not in heard and "Far away deed." not in heard
