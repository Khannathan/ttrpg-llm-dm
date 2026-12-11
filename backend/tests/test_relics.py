"""Relics: quest relics found by following a legend and beating a guardian, curios that drop
now and then, and the great relics made from shards in the endgame grind spots."""

import random

from app.play import relics as rel
from app.play.cards import decks
from tests.conftest import as_hero
from tests.test_grind import _cards, _play_out, _stand_on, _store, _sturdy
from tests.test_play import game  # noqa: F401  (fixture)


def _sheet(store, pc):
    return store.get_character(pc["id"])


def _put(store, sheet):
    keep = {k: v for k, v in sheet.items() if k not in ("id", "owner", "name", "created_at")}
    store.put_character(sheet["name"], keep, owner=sheet["owner"], character_id=sheet["id"])


def test_the_world_has_quest_relics_curios_and_great_relics(game):
    client, wid, _, _ = game
    store = _store(client, wid)
    w = rel.world(store)
    assert 1 <= len(w["quest"]) <= 5 and w["quest"] == rel.world(store)["quest"]
    assert len({r["poi_id"] for r in w["quest"]}) == len(w["quest"])
    assert len(w["collection"]) == rel.COLLECTION_SIZE and len(w["uber"]) == len(rel.UBER)
    named = store.get_world_meta("relics")
    assert named and named["quest"][0]["name"] == w["quest"][0]["name"]
    assert any("relic" in (e.get("tags") or []) for e in store.list_lore())


def test_following_a_legend_and_beating_the_guardian_gives_the_relic(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    _sturdy(client, wid, pc)
    store = _store(client, wid)
    r = min(rel.world(store)["quest"], key=lambda q: q["level"])  # the guardian a level-1 hero can beat
    as_hero(pc["id"])
    assert client.post(f"/api/worlds/{wid}/play/relics/guardian", json={"relic_id": r["id"]}).status_code == 400
    res = client.post(f"/api/worlds/{wid}/play/relics/seek", json={"relic_id": r["id"]})
    assert res.status_code == 200, res.text
    assert client.post(f"/api/worlds/{wid}/play/relics/seek", json={"relic_id": r["id"]}).status_code == 400
    q = next(q for q in store.get_meta("quests") if q.get("relic") == r["id"])
    assert q["objectives"][-1]["kind"] == "guardian"
    # Walk the legend's steps (the game ticks "go" steps on arrival).
    from app.play import quests as qst

    for s in q["objectives"][:-1]:
        if s.get("hex"):
            qst.track(store, "arrive", _sheet(store, pc), [], 1, hex_=s["hex"])
    _stand_on(client, wid, pc, r)
    view = client.get(f"/api/worlds/{wid}/play/relics").json()
    mine = next(x for x in view["quest"] if x["id"] == r["id"])
    assert mine["guardian_here"] and not mine["owned"]
    state = client.post(f"/api/worlds/{wid}/play/relics/guardian", json={"relic_id": r["id"]}).json()
    assert [f["name"] for f in state["combat"]["fighters"] if f["side"] == "foe"] == [r["guardian"]]
    _play_out(client, wid, state)
    sheet = _sheet(store, pc)
    assert r["id"] in sheet["relics"]["quest"] and r["id"] in sheet["relics"]["worn"]
    assert rel.has_quest_relic(store, r["id"])
    assert any(p["source"] == r["name"] for p in decks.passives(sheet))
    assert rel.bonus(sheet, "check") == 1
    # Take it off and on again.
    v = client.post(f"/api/worlds/{wid}/play/relics/wear", json={"relic_id": r["id"], "on": False}).json()
    assert not next(x for x in v["quest"] if x["id"] == r["id"])["worn"]


def test_curios_and_shards_drop_and_a_hundred_shards_make_a_great_relic():
    sheet = {"id": "h", "gold": 0}
    rng = random.Random(5)
    spot = {"id": "grind:r:3", "level": 85, "boss_fight": True}
    kind = rel.shard_kind(spot)
    assert kind in rel.UBER and rel.shard_kind({"id": "x", "level": 70}) is None
    for _ in range(20000):
        rel.roll_finds(rng, sheet, [{"threat": "boss"}], spot, False)
        if kind in sheet["relics"]["uber"]:
            break
    r = sheet["relics"]
    assert kind in r["uber"] and kind not in r["shards"]
    assert r["collection"]  # bosses drop curios now and then
    assert rel.bonus(sheet, "check") <= rel.CHECK_CAP


def test_curios_boost_gold_and_xp():
    sheet = {"relics": {"collection": [c["id"] for c in rel.collection_slots() if c["kind"] == "gold"]}}
    pct = rel.bonus(sheet, "gold")
    assert pct > 0 and rel.boosted(sheet, "gold", 100) == 100 + pct
    assert rel.boosted(sheet, "xp", 100) == 100


def test_great_relic_powers(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    sheet = _sheet(store, pc)
    rel.of(sheet)["uber"] = ["endless_healing", "town_teleport"]
    sheet["hp"] = 1
    _put(store, sheet)
    assert client.post(f"/api/worlds/{wid}/play/relics/use", json={"power": "party_summon"}).status_code == 400
    r = client.post(f"/api/worlds/{wid}/play/relics/use", json={"power": "endless_healing"})
    assert r.status_code == 200, r.text
    assert _sheet(store, pc)["hp"] > 1
    again = client.post(f"/api/worlds/{wid}/play/relics/use", json={"power": "endless_healing"})
    assert again.status_code == 400 and "minutes" in again.json()["detail"]
    # Teleport: only to a settlement already visited.
    towns = store.list_entities("settlement")
    play = store.get_meta("play")
    play["visited"] = []
    store.set_meta("play", play)
    far = next(t for t in towns if t["data"].get("hex"))
    bad = client.post(f"/api/worlds/{wid}/play/relics/use", json={"power": "town_teleport", "target": far["id"]})
    assert bad.status_code == 400
    from app.play import narrate as nar

    nar.mark_visited(play, far["data"]["hex"])
    store.set_meta("play", play)
    ok = client.post(f"/api/worlds/{wid}/play/relics/use", json={"power": "town_teleport", "target": far["id"]})
    assert ok.status_code == 200, ok.text
    assert store.get_meta("party")["hex"] == far["data"]["hex"]
