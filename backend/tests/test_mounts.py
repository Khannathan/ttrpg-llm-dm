"""Mounts: rarity sets speed, a party rides at its slowest rider's pace, one mount stays
with the hero and the rest live in rented stables, horns call mounts, mythic beasts are
won in their lairs."""

import random

from app.play import mounts as mnt
from app.play import upkeep
from app.rules import items as itm
from tests.conftest import as_hero
from tests.test_grind import _cards, _play_out, _store, _sturdy
from tests.test_play import game  # noqa: F401  (fixture)


def _put(store, sheet):
    keep = {k: v for k, v in sheet.items() if k not in ("id", "owner", "name", "created_at")}
    store.put_character(sheet["name"], keep, owner=sheet["owner"], character_id=sheet["id"])


def test_rarity_sets_speed_and_the_slowest_rider_sets_the_pace():
    rng = random.Random(1)
    fast = {"inventory": []}
    itm.add_item(fast, {**mnt.make("legendary", rng), "equipped": True})
    slow = {"inventory": []}
    itm.add_item(slow, {**mnt.make("common", rng), "equipped": True})
    walker = {"inventory": []}
    assert mnt.speed([fast]) == 2.25 and mnt.speed([fast, slow]) == 1.25 and mnt.speed([fast, walker]) == 1.0
    assert mnt.travel_days(5, 2.5) == 2 and mnt.travel_days(1, 2.5) == 1 and mnt.travel_days(0, 2) == 0
    myth = mnt.make("unique", rng, name="Sky Mare", mythic=True)
    assert myth["speed"] == 2.5 and myth["bound"] and mnt.sell_price(myth) == 0
    assert mnt.horn_rarity(1) == "common" and mnt.horn_rarity(95) == "legendary"


def test_buy_ride_stable_rent_and_debt(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    town = next(t for t in store.list_entities("settlement") if mnt.has_stable(t) and t["data"].get("hex"))
    store.set_meta("party", {"hex": town["data"]["hex"]})
    sheet = store.get_character(pc["id"])
    sheet["gold"] = 1000
    _put(store, sheet)
    view = client.get(f"/api/worlds/{wid}/play/mounts").json()
    assert view["stable_here"] and view["for_sale"] and view["pace"] == 1.0
    first, second = view["for_sale"][0], view["for_sale"][1]
    r = client.post(f"/api/worlds/{wid}/play/mounts", json={"action": "buy", "mount_id": first["id"]})
    assert r.status_code == 200, r.text
    client.post(f"/api/worlds/{wid}/play/mounts", json={"action": "buy", "mount_id": second["id"]})
    view = client.get(f"/api/worlds/{wid}/play/mounts").json()
    rode = [m for m in view["mounts"] if m["equipped"]]
    kept = [m for m in view["mounts"] if m["stable"]]
    assert len(rode) == 1 and len(kept) == 1 and view["pace"] == first["speed"]
    daily = client.get(f"/api/worlds/{wid}/play").json()["upkeep"]
    assert daily["net"] == -mnt.RENT[kept[0]["rarity"]]
    # Swap: ride the stabled one; the other goes into the stable.
    client.post(f"/api/worlds/{wid}/play/mounts", json={"action": "ride", "mount_id": kept[0]["id"]})
    view = client.get(f"/api/worlds/{wid}/play/mounts").json()
    assert next(m for m in view["mounts"] if m["id"] == kept[0]["id"])["equipped"]
    # Upkeep is collected by the day; what can't be paid is owed and locks the stable.
    sheet = store.get_character(pc["id"])
    sheet["gold"] = 0
    sheet["upkeep_day"] = sheet.get("upkeep_day", 1) - 3
    _put(store, sheet)
    view = client.get(f"/api/worlds/{wid}/play/mounts").json()
    assert view["owed"] > 0
    stabled = next(m for m in view["mounts"] if m["stable"])
    r = client.post(f"/api/worlds/{wid}/play/mounts", json={"action": "ride", "mount_id": stabled["id"]})
    assert r.status_code == 400 and "owe" in r.json()["detail"]
    # Selling one back at half price.
    sheet = store.get_character(pc["id"])
    gold = int(sheet["gold"])
    r = client.post(f"/api/worlds/{wid}/play/mounts", json={"action": "sell", "mount_id": stabled["id"]})
    assert r.status_code == 200 and int(store.get_character(pc["id"])["gold"]) == gold + mnt.sell_price(stabled)


def test_upkeep_collects_by_the_day_and_pays_debt_first(game):
    client, wid, pc, _ = game
    store = _store(client, wid)
    sheet = {"gold": 10, "inventory": [{"kind": "mount", "rarity": "epic", "stabled_at": "x", "name": "M", "id": "m"}]}
    assert upkeep.collect(store, sheet) == 0  # the first time only starts the count
    sheet["upkeep_day"] -= 3
    assert upkeep.collect(store, sheet) == 3
    assert sheet["gold"] == 0 and sheet["upkeep_owed"] == 3 * mnt.RENT["epic"] - 10


def test_a_horn_calls_a_mount_and_a_mythic_beast_can_be_won(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    _sturdy(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    sheet = store.get_character(pc["id"])
    horn = itm.add_item(sheet, mnt.roll_horn(type("R", (), {"random": lambda self: 0.0})(), {"level": 45}))
    _put(store, sheet)
    r = client.post(f"/api/worlds/{wid}/play/mounts", json={"action": "horn", "mount_id": horn["id"]})
    assert r.status_code == 200, r.text
    view = client.get(f"/api/worlds/{wid}/play/mounts").json()
    assert view["mounts"][0]["rarity"] == "rare" and view["mounts"][0]["equipped"] and not view["horns"]
    for r in store.list_entities("region"):  # a beast a level-1 hero can beat, whatever the fake world rolled
        store.put_entity("region", r["name"], {**r["data"], "danger_level": 1}, r["id"])
    lairs = mnt.mythic_lairs(store)
    assert 1 <= len(lairs) <= 2 and lairs == mnt.mythic_lairs(store)
    lair = lairs[0]
    store.set_meta("party", {"hex": lair["hex"]})
    state = client.post(f"/api/worlds/{wid}/play/mounts/mythic").json()
    assert [f["name"] for f in state["combat"]["fighters"] if f["side"] == "foe"] == [lair["name"]]
    _play_out(client, wid, state)
    mine = mnt.owned(store.get_character(pc["id"]))
    myth = next(m for m in mine if m.get("mythic"))
    assert myth["bound"] and myth["speed"] == 2.5
    assert client.post(f"/api/worlds/{wid}/play/mounts/mythic").status_code == 400  # once each
