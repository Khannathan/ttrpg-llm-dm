"""Armies: strength from soldiers, mercenaries and commanders; battles against a region's
garrison that hand its towns to your banner; guild war quests; armies defend holdings."""

import random

from app.play import armies as arm
from app.play import guilds as gld
from app.play import lands
from tests.conftest import as_hero
from tests.test_grind import _cards, _store
from tests.test_mounts import _put
from tests.test_play import game  # noqa: F401  (fixture)


def test_strength_battle_and_losses():
    sheet = {"level": 10, "manpower": {"people": 80, "mercs": 20, "jobs": {"army": 50}, "leaders": [{"id": "n"}]}}
    s = arm.strength(sheet, companions=1)
    assert s == round(50 * (0.8 * arm.SOLDIER + 0.2 * arm.MERC) * (1 + arm.COMMANDER * 3) + arm.HERO_LEVEL * 10)
    assert arm.strength({"manpower": {}}) == 0
    rng = random.Random(1)
    assert arm.battle(rng, 1000, 10)["won"] and not arm.battle(rng, 10, 1000)["won"]
    dead = arm.lose_soldiers(sheet, 0.3)
    assert dead == 15 and sheet["manpower"]["jobs"]["army"] == 35 and sheet["manpower"]["people"] == 65


def test_take_a_region_by_force(game):
    client, wid, pc, dm = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    store.set_meta("settings", {**store.get_meta("settings"), "addons": ["manpower", "building"]})
    ctrl = lands.controllers(store)
    rid = next(r for r, f in ctrl.items() if f)
    town = next(t for t in store.list_entities("settlement") if t["data"].get("region_id") == rid and t["data"].get("hex"))
    store.set_meta("party", {"hex": town["data"]["hex"]})
    view = client.get(f"/api/worlds/{wid}/play/army").json()
    assert view["region"]["ruler"] and view["region"]["garrison"] > 0 and view["strength"] == 0
    r = client.post(f"/api/worlds/{wid}/play/army/attack")
    assert r.status_code == 400 and "no army" in r.json()["detail"]
    sheet = store.get_character(pc["id"])
    sheet["manpower"] = {"people": 5000, "mercs": 0, "jobs": {"army": 5000}, "morale": 90}
    _put(store, sheet)
    r = client.post(f"/api/worlds/{wid}/play/army/attack")
    assert r.status_code == 200, r.text
    assert lands.controllers(store)[rid] != ctrl[rid]
    flag = store.get_entity(lands.controllers(store)[rid])
    assert flag["data"]["player_banner"] == pc["id"]
    view = client.get(f"/api/worlds/{wid}/play/army").json()
    assert view["region"]["ours"] and view["battles"][0]["won"] and not view["ready"]
    msgs = [m for m in store.list_messages() if m["kind"] == "war"]
    assert any("answers to your banner" in m["text"] for m in msgs)


def test_guild_war_quest_uses_the_army_and_armies_defend(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    sheet = {"id": pc["id"], "name": "Ysolde", "gold": 1000, "level": 5,
             "manpower": {"people": 400, "mercs": 0, "jobs": {"army": 400}}}  # fmt: skip
    town = next(t for t in store.list_entities("settlement") if t["data"].get("hex"))
    g = gld.found(store, sheet, "War Hounds", town)
    war = None
    for day in range(1, 40):
        g["quests"] = {"day": None, "list": []}
        war = next((q for q in gld.quests(g, day) if q["kind"] == "war"), None)
        if war:
            break
    assert war
    store.set_world_meta("clock", {"day": day})
    g["quests"] = {"day": day, "list": [war]}
    done = gld.do_quest(store, g, sheet, war["id"])
    assert done["won"] and g["renown"] > 0 and sheet["manpower"]["jobs"]["army"] < 400
    assert gld.defence(store, {"buildings": []}, sheet) == arm.strength(sheet) // 5
