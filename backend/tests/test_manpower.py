"""Manpower: recruit, free captives, win over leaders, hire mercenaries; assign people to
jobs within your command; wages and food in upkeep; unpaid people lose heart and leave;
gathering and hunting parties fill the stores."""

import random

from app.play import manpower as mp
from app.play import reputation as rep_
from tests.conftest import as_hero
from tests.test_grind import _cards, _store
from tests.test_mounts import _put
from tests.test_play import game  # noqa: F401  (fixture)


def _town():
    return {"id": "t1", "name": "Ashford", "data": {"kind": "village"}}


def test_recruiting_is_limited_by_the_town_and_jobs_by_command():
    sheet = {"gold": 2000}
    assert mp.recruit(sheet, _town(), 1, 10) == mp.TOWN_DAILY["village"]
    try:
        mp.recruit(sheet, _town(), 1, 1)
        raise AssertionError("the village is out of hands today")
    except mp.ManpowerError:
        pass
    assert mp.recruit(sheet, _town(), 2, 2) == 2
    assert mp.recruit(sheet, _town(), 2, 30, mercs=True) == 30
    assert sheet["gold"] == 2000 - 6 * mp.RECRUIT_COST - 30 * mp.MERC_COST
    assert mp.total(sheet) == 36 and mp.idle(sheet) == 36
    try:
        mp.assign(sheet, "army", 30, [0, 0])
        raise AssertionError("over command")
    except mp.ManpowerError as e:
        assert "command" in str(e)
    mp.add_leader(sheet, {"id": "n1", "name": "Bram", "data": {}})
    assert mp.assign(sheet, "army", 30, [0, 0]) == 30 and mp.idle(sheet) == 6
    c = mp.daily_cost(sheet)
    assert c == {"wages": 7 * mp.WAGE, "mercs": 30 * mp.MERC_WAGE, "food": round(36 * mp.FOOD)}
    assert mp.free_captives(sheet, 10, random.Random(1)) > 0


def test_unpaid_people_lose_heart_and_leave_and_parties_bring_goods(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    sheet = {"gold": 0, "manpower": {"people": 40, "morale": 30, "day": 1, "jobs": {"gathering": 10, "hunting": 10}}}
    mp.of(sheet)
    sheet["upkeep_owed"] = 50
    lines = mp.settle(store, sheet, 3)
    assert sheet["manpower"]["morale"] == 0 and sheet["manpower"]["people"] < 40
    assert mp.assigned(sheet["manpower"]) <= sheet["manpower"]["people"]
    assert any("unpaid" in x for x in lines)
    sheet.pop("upkeep_owed")
    mp.settle(store, sheet, 5)
    stores = sheet["manpower"]["stores"]
    assert stores and any(s["skill"] == "rations" for s in stores.values())
    got = mp.collect(store, sheet)
    assert got and not sheet["manpower"]["stores"]
    assert any(i["base"] == "rations" for i in sheet["inventory"])


def test_manpower_screen_recruit_assign_and_convince(game, monkeypatch):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    r = client.get(f"/api/worlds/{wid}/play/manpower")
    assert r.status_code == 400 and "add-on" in r.json()["detail"]
    settings = store.get_meta("settings")
    store.set_meta("settings", {**settings, "addons": ["manpower"]})
    town = next(
        t for t in store.list_entities("settlement")
        if t["data"].get("hex") and any(n["data"].get("settlement_id") == t["id"] for n in store.list_entities("npc"))
    )
    store.set_meta("party", {"hex": town["data"]["hex"]})
    sheet = store.get_character(pc["id"])
    sheet["gold"] = 500
    _put(store, sheet)
    r = client.post(f"/api/worlds/{wid}/play/manpower", json={"action": "recruit", "n": 3})
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["people"] == 3 and view["idle"] == 3
    r = client.post(f"/api/worlds/{wid}/play/manpower", json={"action": "assign", "job": "gathering", "n": 2})
    assert r.status_code == 200 and r.json()["idle"] == 1
    daily = client.get(f"/api/worlds/{wid}/play").json()["upkeep"]
    assert any(x["label"] == "Wages for your people" and x["amount"] == -3 for x in daily["lines"])
    npc = next(p for p in view["people_here"])
    r = client.post(f"/api/worlds/{wid}/play/manpower/convince", json={"npc_id": npc["id"]})
    if npc["affinity"] < mp.CONVINCE_AT:
        assert r.status_code == 400
    book = store.get_meta("reputation") or {}
    store.set_meta("reputation", {**book, npc["id"]: {"affinity": 90, "notoriety": 0, "history": []}})
    assert rep_.standing(store, npc["id"])["affinity"] == 90
    from app.api import play as play_api

    monkeypatch.setattr(play_api.dice.rng, "randint", lambda a, b: b)  # a sure Persuasion roll, not a 1-in-125 miss
    for _ in range(3):
        sheet = store.get_character(pc["id"])
        sheet["manpower"].pop("asked", None)
        _put(store, sheet)
        r = client.post(f"/api/worlds/{wid}/play/manpower/convince", json={"npc_id": npc["id"]})
        if r.status_code == 200 and any(x["id"] == npc["id"] for x in r.json()["leaders"]):
            break
    view = client.get(f"/api/worlds/{wid}/play/manpower").json()
    assert any(x["id"] == npc["id"] for x in view["leaders"])
    assert view["command"] == mp.COMMAND_BASE + mp.COMMAND_PER_LEADER
