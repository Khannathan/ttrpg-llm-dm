"""Guilds: found, invite and ranks, bank and vault, manpower pool, guild quests and renown
spent on city favours; a guild city with no building cap, walls, taxes and happiness;
raids against defences."""

import random

from app.play import building as bld
from app.play import guilds as gld
from app.rules import items as itm
from tests.conftest import as_hero
from tests.test_building import _days_pass, _open_ground, _setup, _wood_and_metal
from tests.test_mounts import _put
from tests.test_play import game  # noqa: F401  (fixture)


def test_ranks_bank_vault_and_quests(game):
    client, wid, pc, _ = game
    store = _setup(client, wid, pc)
    store.set_meta("settings", {**store.get_meta("settings"), "addons": ["building", "manpower"]})
    town = next(t for t in store.list_entities("settlement") if t["data"].get("hex"))
    store.set_meta("party", {"hex": town["data"]["hex"]})
    sheet = store.get_character(pc["id"])
    sheet["gold"] = 2000
    sheet["manpower"] = {"people": 40}
    _wood_and_metal(sheet, 200, 200)
    itm.add_item(sheet, itm.make_item("longsword", "Guild sword", source="test"))
    _put(store, sheet)
    r = client.post(f"/api/worlds/{wid}/play/guild", json={"action": "found", "name": "The Lantern Company"})
    assert r.status_code == 200, r.text
    view = r.json()["guild"]
    assert view["my_rank"] == "leader" and store.get_character(pc["id"])["gold"] == 2000 - gld.FOUND_COST
    client.post(f"/api/worlds/{wid}/play/guild", json={"action": "deposit", "n": 300})
    sword = next(i for i in store.get_character(pc["id"])["inventory"] if i["name"] == "Guild sword")
    r = client.post(f"/api/worlds/{wid}/play/guild", json={"action": "vault_in", "target": sword["id"]})
    view = r.json()["guild"]
    assert view["bank"] == 300 and view["vault"][0]["name"] == "Guild sword"
    r = client.post(f"/api/worlds/{wid}/play/guild", json={"action": "donate", "n": 30})
    assert r.status_code == 200, r.text
    assert r.json()["guild"]["manpower"] == 30
    # Today's quests are drawn from the guild's random id; pin one the hero can surely do (deliver wood).
    gg = gld.of_hero(store, pc["id"])
    day = gg["quests"]["day"]
    gg["quests"] = {"day": day, "list": [{"id": f"gq:{day}:0", "kind": "deliver", "good": "wood", "n": 10, "renown": 20,
                                          "gold": 30, "text": "Deliver 10 wood", "done": False}]}  # fmt: skip
    gld.save(store, gg)
    done = 0
    for q in gg["quests"]["list"]:
        r = client.post(f"/api/worlds/{wid}/play/guild", json={"action": "quest", "target": q["id"]})
        done += r.status_code == 200
    g = client.get(f"/api/worlds/{wid}/play/guild").json()["guild"]
    assert done >= 1 and g["renown"] > 0 and g["bank"] > 300
    # A recruit can't take from the bank.
    rec = {"id": "x", "name": "Rook", "gold": 0}
    gg = gld.of_hero(store, pc["id"])
    gg["members"]["x"] = {"name": "Rook", "rank": "recruit"}
    try:
        gld.withdraw_gold(gg, rec, 10)
        raise AssertionError("recruits can't withdraw")
    except gld.GuildError:
        pass
    gld.set_rank(gg, pc["id"], "x", "officer")
    assert gld.withdraw_gold(gg, rec, 10) == 10


def test_city_charter_taxes_walls_and_raids(game):
    client, wid, pc, _ = game
    store = _setup(client, wid, pc)
    town = next(t for t in store.list_entities("settlement") if t["data"].get("hex"))
    store.set_meta("party", {"hex": town["data"]["hex"]})
    sheet = store.get_character(pc["id"])
    sheet["gold"] = 10000
    _wood_and_metal(sheet, 300, 300)
    _put(store, sheet)
    client.post(f"/api/worlds/{wid}/play/guild", json={"action": "found", "name": "Iron Oath"})
    store.set_meta("party", {"hex": _open_ground(store)})
    view = client.post(f"/api/worlds/{wid}/play/building", json={"action": "found", "name": "Oathhold"}).json()
    hid = view["holdings"][0]["id"]
    r = client.post(f"/api/worlds/{wid}/play/building", json={"action": "build", "kind": "walls"})
    assert r.status_code == 400 and "city" in r.json()["detail"]
    r = client.post(f"/api/worlds/{wid}/play/guild", json={"action": "charter", "target": hid})
    assert r.status_code == 200, r.text
    assert store.get_entity(view["holdings"][0]["settlement_id"])["data"]["kind"] == "city"
    for kind in ("walls", "house", "guild_hall"):
        r = client.post(f"/api/worlds/{wid}/play/building", json={"action": "build", "kind": kind})
        assert r.status_code == 200, r.text
    r = client.post(f"/api/worlds/{wid}/play/guild", json={"action": "tax", "n": 10})
    assert r.status_code == 200
    _days_pass(store, 4)
    g = client.get(f"/api/worlds/{wid}/play/guild").json()["guild"]
    assert g["city"]["tax"] == 10 and g["city"]["defence"] >= bld.WALL_DEFENCE and g["city"]["income"] > 0
    daily = client.get(f"/api/worlds/{wid}/play").json()["upkeep"]
    assert any(x["label"].startswith("Taxes from Oathhold") for x in daily["lines"])
    # Raids: strong defences hold; weak ones lose stores and damage a building.
    h = bld.all_(store)[hid]
    h["store"] = {"Rations": 40}
    msg = gld._raid(store, h, {"manpower": {"jobs": {"army": 500}}}, random.Random(1), fall=False)
    assert "broke on its defences" in msg
    h["buildings"] = [dict(b, level=2) for b in h["buildings"] if b["type"] == "house"]
    msg = gld._raid(store, h, {}, random.Random(1), fall=False)
    assert "carried off" in msg and h["store"]["Rations"] == 20 and h["buildings"][0]["level"] == 1
    msg = gld._raid(store, h, {}, random.Random(1), fall=True)
    assert "burned" in msg and not h["buildings"]
