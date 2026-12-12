"""Grind spots: placed by the code from the map and seed, named once by the model, chained
card fights at the spot's own level with no DM call, a boss every fifth fight that fills
the well, and a well that gives a free short rest."""

import random

import pytest

from app.play import grind
from app.play import session as ses
from app.rules import levels as lv
from tests.conftest import as_hero
from tests.test_play import game  # noqa: F401  (fixture)


def _store(client, wid):
    return client.app.state.app.worlds.open(wid)


def _cards(client, wid, pc):
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})


def _stand_on(client, wid, pc, spot):
    store = _store(client, wid)
    as_hero(pc["id"])
    store.set_meta("party", {"hex": spot["hex"]})


def _sturdy(client, wid, pc):
    store = _store(client, wid)
    sheet = store.get_character(pc["id"])
    # Enough that a level 1 hero survives any fight these tests start: a boss fight at a
    # higher-level spot often runs to the 40-round stalemate and can cost ~750 HP, and a
    # delve adds failed checks on top. With 2000 HP the dice now and then killed the hero
    # (about 1 run in 60), which failed the boss and delve tests at random.
    sheet["hp"] = sheet["max_hp"] = 50000
    keep = {k: v for k, v in sheet.items() if k not in ("id", "owner", "name", "created_at")}
    store.put_character(sheet["name"], keep, owner=sheet["owner"], character_id=sheet["id"])


def _play_out(client, wid, state):
    """Play cards until the fight ends."""
    for _ in range(300):
        if state["play"]["mode"] != "combat":
            return state
        fight = state["combat"]
        me = next(f for f in fight["fighters"] if f["id"] == fight["me"])
        card = next((c for c in me["hand"] if c["playable"]), None)
        if card and me["actions"]:
            body = {"move": "play", "uid": card["uid"]}
            if card["target"] in ("foe", "row", "ally"):
                body["target_id"] = card["targets"][0] if card["targets"] else None
            r = client.post(f"/api/worlds/{wid}/play/cards", json=body)
            if r.status_code == 200:
                state = r.json()
                continue
        state = client.post(f"/api/worlds/{wid}/play/cards", json={"move": "end"}).json()
    raise AssertionError("the fight never ended")


def _count_llm(monkeypatch, dm):
    calls = []
    real = dm.generate_json

    async def counted(role, schema, messages, **kw):
        calls.append(schema.__name__)
        return await real(role, schema, messages, **kw)

    monkeypatch.setattr(dm, "generate_json", counted)
    return calls


def test_each_region_gets_two_to_four_spots_spread_over_its_level_band(game):
    client, wid, _, _ = game
    store = _store(client, wid)
    spots = grind.compute(store)
    assert spots and spots == grind.compute(store)  # the same every time
    by_region = {}
    for s in spots:
        by_region.setdefault(s["region_id"], []).append(s)
    for group in by_region.values():
        assert 1 <= len(group) <= 6  # a tiny region may fit fewer than its share
        lo, hi = grind.band(group[0]["danger"])
        assert all(lo <= s["band"][0] <= s["level"] <= s["band"][1] <= hi for s in group)
        assert all(5 <= s["band"][1] - s["band"][0] + 1 <= 7 for s in group)
        if len(group) > 1:  # the bands spread over the region's levels, the first at its bottom
            assert group[0]["band"][0] == lo and group[-1]["band"][1] == hi
        assert sum(s["hardest"] for s in group) == 1 and group[-1]["level"] == max(s["level"] for s in group)
        assert all(s["offline"] == round(s["recommended"] * grind.OFFLINE_FACTOR) for s in group)
    cells = {(c["col"], c["row"]): c for c in store.all_hexes()}
    for s in spots:
        cell = cells[tuple(s["hex"])]
        assert cell["terrain"] not in grind.NO_SPOT and not cell["feature_id"]
        assert cell["region_id"] == s["region_id"]


def test_the_model_names_the_spots_once_at_world_creation(game):
    client, wid, _, _ = game
    store = _store(client, wid)
    named = store.get_world_meta("grind_spots")
    assert named
    spots = {s["id"]: s for s in grind.compute(store)}
    for sid, n in named.items():
        assert spots[sid]["name"] == n["name"]
    # A spot the model skipped still has a name.
    assert all(s["name"] and s["description"] for s in spots.values())


def test_danger_sets_the_band_and_the_count():
    assert grind.band(1) == (1, 20) and grind.band(5) == (81, 100)
    assert [grind._count(d) for d in (1, 2, 3, 4, 5)] == [3, 3, 4, 5, 6]
    bands = grind.spot_bands(1, 20, 4, [5, 6, 7, 5])
    assert bands[0][0] == 1 and bands[-1][1] == 20
    assert all(b[0] <= a[1] + 1 for a, b in zip(bands, bands[1:]))  # no gaps between neighbours
    assert grind.recommended_cp(1) == grind.REF_CP[0]
    assert grind.recommended_cp(lv.first_level(20)) == grind.REF_CP[-1]
    assert grind.recommended_cp(3) > grind.recommended_cp(1)


@pytest.mark.parametrize("rank", [1, 4, 7, 10, 15, 20])
def test_the_reference_tables_match_real_heroes(rank):
    from app.play.cards import decks
    from tests.balance import KEY, hero

    import statistics

    heroes = [hero(r, rank) for r in KEY]
    cp = statistics.median(decks.card_power(h) for h in heroes)
    hp = sum(h["max_hp"] for h in heroes) / len(heroes)
    level = lv.first_level(rank)
    assert abs(cp - grind.recommended_cp(level)) / cp < 0.1
    assert abs(hp - grind.reference_hp(level)) / hp < 0.1


def test_a_grind_fight_is_at_the_spots_level_and_never_calls_the_dm(game, monkeypatch):
    client, wid, pc, dm = game
    _cards(client, wid, pc)
    _sturdy(client, wid, pc)
    spot = max(grind.compute(_store(client, wid)), key=lambda s: s["level"])
    _stand_on(client, wid, pc, spot)
    view = client.get(f"/api/worlds/{wid}/play/grind").json()
    assert view["here"]["id"] == spot["id"] and view["run"]["streak"] == 0 and view["party_cp"]
    calls = _count_llm(monkeypatch, dm)
    state = client.post(f"/api/worlds/{wid}/play/grind/fight").json()
    assert state["play"]["mode"] == "combat"
    battle = _store(client, wid).get_meta("play")["combat"]
    assert spot["band"][0] <= battle["level"] <= spot["band"][1] and battle["grind"]["id"] == spot["id"]
    assert battle["grind"]["level"] == battle["level"]
    foes = {f["name"] for f in battle["fighters"] if f["side"] == "foe"}
    assert foes <= {f["name"] for f in spot["foes"]}
    # Not a second fight while this one runs.
    assert client.post(f"/api/worlds/{wid}/play/grind/fight").status_code == 400
    state = _play_out(client, wid, state)
    assert calls == []  # no DM, no aftermath: a stock line
    assert state["messages"][-1]["data"].get("stock")
    run = client.get(f"/api/worlds/{wid}/play/grind").json()["run"]
    assert run["streak"] == 1 and run["won"] == 1 and not run["well"]


def test_the_fifth_fight_is_the_boss_and_fills_the_well(game):
    client, wid, pc, dm = game
    _cards(client, wid, pc)
    _sturdy(client, wid, pc)
    spot = grind.compute(_store(client, wid))[0]
    _stand_on(client, wid, pc, spot)
    store = _store(client, wid)
    play = store.get_meta("play")
    play["grind"] = {"spot": spot["id"], "streak": grind.BOSS_EVERY - 1, "well": False, "won": 4}
    store.set_meta("play", play)
    assert client.get(f"/api/worlds/{wid}/play/grind").json()["run"]["next_boss"]
    assert client.post(f"/api/worlds/{wid}/play/grind/well").status_code == 400  # not full yet
    state = client.post(f"/api/worlds/{wid}/play/grind/fight").json()
    foes = [f for f in state["combat"]["fighters"] if f["side"] == "foe"]
    assert [f["name"] for f in foes] == [spot["boss"]["name"]]
    state = _play_out(client, wid, state)
    run = client.get(f"/api/worlds/{wid}/play/grind").json()["run"]
    ends = [(m["kind"], m["text"][:160]) for m in state["messages"][-6:]]
    assert run["well"] and run["streak"] == grind.BOSS_EVERY, (run, ends)  # what happened, if it ever fails
    # The well: a short rest that doesn't use one of the day's two.
    sheet = store.get_character(pc["id"])
    sheet["hp"] = 10
    keep = {k: v for k, v in sheet.items() if k not in ("id", "owner", "name", "created_at")}
    store.put_character(sheet["name"], keep, owner=sheet["owner"], character_id=sheet["id"])
    rests = ses.short_rests_left(store)
    r = client.post(f"/api/worlds/{wid}/play/grind/well")
    assert r.status_code == 200, r.text
    assert store.get_character(pc["id"])["hp"] > 10
    assert ses.short_rests_left(store) == rests
    assert not client.get(f"/api/worlds/{wid}/play/grind").json()["run"]["well"]
    assert client.post(f"/api/worlds/{wid}/play/grind/well").status_code == 400


def test_losing_or_leaving_ends_the_run(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    spot = grind.compute(_store(client, wid))[0]
    store = _store(client, wid)
    as_hero(pc["id"])
    play = store.get_meta("play")
    ses._grind_result(store, play, {"id": spot["id"], "name": spot["name"]}, "victory")
    assert play["grind"]["streak"] == 1
    ses._grind_result(store, play, {"id": spot["id"], "name": spot["name"]}, "fled")
    assert play["grind"]["streak"] == 0
    play["grind"]["streak"] = 3
    store.set_meta("play", play)
    _stand_on(client, wid, pc, spot)
    other = next(s for s in grind.compute(store) if s["id"] != spot["id"])
    store.set_meta("revealed", (store.get_meta("revealed") or []) + [other["hex"]])
    r = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": other["hex"]})
    assert r.status_code == 200, r.text
    assert not (store.get_meta("play") or {}).get("grind")


def test_no_spot_here_says_why(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    taken = {tuple(s["hex"]) for s in grind.compute(store)}
    free = next(c for c in store.all_hexes() if (c["col"], c["row"]) not in taken)
    store.set_meta("party", {"hex": [free["col"], free["row"]]})
    r = client.post(f"/api/worlds/{wid}/play/grind/fight")
    assert r.status_code == 400 and "no grind spot" in r.json()["detail"]
    assert client.get(f"/api/worlds/{wid}/play/grind").json()["here"] is None


def test_the_hardest_spot_can_drop_a_unique(monkeypatch):
    from app.play.cards.fight import CardFight
    from app.rules.dice import Dice

    monkeypatch.setattr(grind, "UNIQUE_CHANCE", 1.0)
    battle = {
        "fighters": [{"id": "e1", "side": "foe", "name": "Wolf", "threat": "minion", "hp": 0, "max_hp": 9, "attack_name": "bite"}],
        "grind": {"id": "g", "level": 12, "hardest": True},
    }
    found = ses.ordinary_loot(Dice(random.Random(1)), CardFight(battle), level=1, hero_id="pc:a")
    unique = [i for i in found if i.get("rarity") == "unique"]
    assert unique and unique[0]["bound"] == "pc:a" and unique[0]["level"] >= 12
    battle["grind"]["hardest"] = False
    found = ses.ordinary_loot(Dice(random.Random(1)), CardFight(battle), level=1, hero_id="pc:a")
    assert not any(i.get("rarity") == "unique" for i in found)


def test_spots_the_party_has_seen_go_on_the_map(game):
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = _store(client, wid)
    spot = grind.compute(store)[0]
    as_hero(pc["id"])
    store.set_meta("revealed", [spot["hex"]])
    shown = client.get(f"/api/worlds/{wid}/map").json()["grind"]
    assert [g["id"] for g in shown] == [spot["id"]]
    assert shown[0]["recommended"] == spot["recommended"]


def test_a_spot_lists_its_drops_and_what_an_hour_is_worth(game):
    client, wid, _, _ = game
    store = _store(client, wid)
    spot = next(s for s in grind.compute(store) if s.get("boss"))
    d = grind.drops(spot)
    names = [f["name"] for f in d["foes"]]
    assert names == [f["name"] for f in spot["foes"]] + [spot["boss"]["name"]]
    for f in d["foes"]:
        assert abs(sum(f["rarity"].values()) - f["drop"]) < 0.01  # rarities split the drop chance
        assert f["xp"] > 0 and f["gold"] > 0
    boss = d["foes"][-1]
    assert boss["drop"] == 100 and boss["rarity"].get("common", 0) == 0
    hour = d["per_hour"]
    assert hour["xp"] > 0 and hour["gold"] > 0 and hour["items"] > 0
    assert d["fights_per_hour"] == grind.FIGHTS_PER_HOUR
    top = grind.drops({**spot, "level": 90, "id": "grind:x:9"})
    assert top["shards"]["per_hour"] == round(grind.FIGHTS_PER_HOUR / 60, 2)
