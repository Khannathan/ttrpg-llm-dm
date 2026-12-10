"""Renown per region for good deeds, spent on regional favours; squires who carry, run
errands and in time ask to become companions."""

import time

from app.play import renown as ren
from app.play import squires as sq
from app.rules import items as itm
from tests.conftest import as_hero
from tests.test_grind import _cards, _store
from tests.test_mounts import _put
from tests.test_play import game  # noqa: F401  (fixture)


def test_earning_is_capped_per_day_and_favours_cost_more_each_rank():
    sheet: dict = {}
    assert ren.earn(sheet, "r1", 150, day=1) == 150
    assert ren.earn(sheet, "r1", 150, day=1) == ren.DAILY_CAP - 150
    assert ren.earn(sheet, "r1", 30, day=2) == 30
    assert ren.earn(sheet, "r2", 40, day=2) == 40  # each region counts its own
    assert ren.free(sheet, "r1") == 230
    assert ren.buy(sheet, "r1", "bargain") == 1 and ren.buy(sheet, "r1", "bargain") == 2
    assert ren.free(sheet, "r1") == 230 - 25 - 50
    assert abs(ren.factor(sheet, "r1", "bargain") - 0.03) < 1e-9 and ren.factor(sheet, "r2", "bargain") == 0
    assert ren.title(sheet["renown"]["r1"]["points"]) == "Known"  # spending doesn't lower standing
    try:
        ren.buy(sheet, "r2", "spoils")
        ren.buy(sheet, "r2", "spoils")
        raise AssertionError("should be too dear")
    except ValueError as e:
        assert "renown" in str(e)


def _in_town(client, wid, pc):
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    town = next(t for t in store.list_entities("settlement") if t["data"].get("hex") and t["data"].get("region_id"))
    store.set_meta("party", {"hex": town["data"]["hex"]})
    return store, town


def test_bargain_and_trade_favours_move_shop_prices(game):
    client, wid, pc, _ = game
    store, town = _in_town(client, wid, pc)
    before = client.get(f"/api/worlds/{wid}/play/shop").json()
    sheet = store.get_character(pc["id"])
    region = ren.region_here(store)
    assert region and region["id"] == town["data"]["region_id"]
    ren.earn(sheet, region["id"], 200, day=0)
    _put(store, sheet)
    view = client.get(f"/api/worlds/{wid}/play/renown").json()
    assert view["regions"][0]["here"] and view["regions"][0]["free"] == 200
    for _ in range(2):
        r = client.post(f"/api/worlds/{wid}/play/renown", json={"buff": "bargain"})
        assert r.status_code == 200, r.text
    r = client.post(f"/api/worlds/{wid}/play/renown", json={"buff": "trade"})
    assert r.status_code == 200
    after = client.get(f"/api/worlds/{wid}/play/shop").json()
    dear = max(before["items"], key=lambda i: i["price"])
    now = next(i for i in after["items"] if i["id"] == dear["id"])
    assert now["price"] < dear["price"]
    assert after["terms"]["renown"]["trade"] > 0 if "terms" in after else True


def test_quest_and_good_word_earn_renown_where_you_stand(game):
    client, wid, pc, _ = game
    store, town = _in_town(client, wid, pc)
    sheet = store.get_character(pc["id"])
    gained = ren.award(store, sheet, ren.QUEST["medium"], "finished a quest", 1)
    assert gained == 40 and ren.free(sheet, town["data"]["region_id"]) == 40
    msgs = [m for m in store.list_messages() if m["kind"] == "renown"]
    assert msgs and "+40 renown" in msgs[-1]["text"]


def test_squire_carries_runs_errands_and_asks_to_join(game):
    client, wid, pc, _ = game
    store, town = _in_town(client, wid, pc)
    sheet = store.get_character(pc["id"])
    sheet["gold"] = 500
    for k in range(3):
        itm.add_item(sheet, itm.make_item("dagger", f"Old dagger {k}", source="test"))
    _put(store, sheet)
    r = client.post(f"/api/worlds/{wid}/play/squire", json={"action": "hire"})
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["squire"]["name"] and store.get_character(pc["id"])["gold"] == 500 - sq.HIRE_COST
    daily = client.get(f"/api/worlds/{wid}/play").json()["upkeep"]
    assert any("Squire" in x["label"] and x["amount"] == -sq.WAGE for x in daily["lines"])
    daggers = [i for i in store.get_character(pc["id"])["inventory"] if i["name"].startswith("Old dagger")]
    for d in daggers:
        r = client.post(f"/api/worlds/{wid}/play/squire", json={"action": "give", "item_id": d["id"]})
        assert r.status_code == 200, r.text
    assert len(r.json()["squire"]["pack"]) == 3
    gold = store.get_character(pc["id"])["gold"]
    r = client.post(f"/api/worlds/{wid}/play/squire", json={"action": "sell"})
    assert r.status_code == 200 and r.json()["squire"]["errand"]["seconds_left"] > 0
    r = client.post(f"/api/worlds/{wid}/play/squire", json={"action": "rations", "qty": 5})
    assert r.status_code == 400 and "away" in r.json()["detail"]
    # Time passes: the squire is back with the gold.
    sheet = store.get_character(pc["id"])
    sheet["squire"]["errand"]["until"] = time.time() - 1
    _put(store, sheet)
    view = client.get(f"/api/worlds/{wid}/play/renown").json()
    assert view["squire"]["errand"] is None and view["squire"]["pack"] == [] and view["squire"]["errands"] == 1
    expected = sum(round(itm.sell_price(d) * sq.SELL_RATE) for d in daggers)
    assert store.get_character(pc["id"])["gold"] == gold + expected
    held = sum(i["qty"] for i in store.get_character(pc["id"])["inventory"] if i["base"] == "rations")
    client.post(f"/api/worlds/{wid}/play/squire", json={"action": "rations", "qty": 5})
    sheet = store.get_character(pc["id"])
    sheet["squire"]["errand"]["until"] = time.time() - 1
    sheet["squire"]["errands"] = sq.PROMOTE_AFTER
    _put(store, sheet)
    view = client.get(f"/api/worlds/{wid}/play/renown").json()
    assert sum(i["qty"] for i in store.get_character(pc["id"])["inventory"] if i["base"] == "rations") == held + 5
    assert view["can_draft"]
    name = view["squire"]["name"]
    r = client.post(f"/api/worlds/{wid}/play/squire/promote")
    assert r.status_code == 200, r.text
    play = store.get_meta("play")
    candidate = store.get_character(play["candidate_id"])
    assert candidate["name"] == name and "squire" not in store.get_character(pc["id"])
