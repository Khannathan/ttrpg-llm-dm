"""Building: found a village on open land or buy a plot in town; build and upgrade from a
fixed list with gold, wood, metal and workers over game days; farms, own stables, shops
with a daily sales report; upkeep and the ruler's tax."""

import random

from app.play import building as bld
from app.play import mounts as mnt
from app.play import upkeep
from app.rules import items as itm
from app.worldgen.hexmap import ANY_WATER, hex_distance
from tests.conftest import as_hero
from tests.test_grind import _cards, _store
from tests.test_mounts import _put
from tests.test_play import game  # noqa: F401  (fixture)


def _free_region(store):
    """Make the region with the most room wild land: no faction holds it or its towns.
    (Factions hold three quarters of a new world, so the fake one may have no wild land
    away from every town.)"""
    from app.play import world as wld

    places = [e for k in ("settlement", "poi") for e in store.list_entities(k)]
    rid = max(
        (r["id"] for r in store.list_entities("region")),
        key=lambda rid: sum(1 for c in store.all_hexes() if c.get("region_id") == rid) - 40 * sum(1 for e in places if e["data"].get("region_id") == rid),
    )
    r = store.get_entity(rid)
    store.put_entity("region", r["name"], {**r["data"], "claimed_by": None}, rid)
    w = wld.state(store)
    for t in store.list_entities("settlement"):
        if t["data"].get("region_id") == rid:
            store.put_entity("settlement", t["name"], {**t["data"], "ruling_faction_id": None}, t["id"])
            if t["id"] in w["towns"]:
                w["towns"][t["id"]]["controller"] = None
    store.set_meta("world", w)
    for f in store.list_entities("faction"):
        if f["data"].get("home_region_id") == rid:
            store.put_entity("faction", f["name"], {**f["data"], "home_region_id": None}, f["id"])


def _open_ground(store, tries=2):
    places = [e["data"]["hex"] for k in ("settlement", "poi") for e in store.list_entities(k) if e["data"].get("hex")]
    for cell in store.all_hexes():
        h = (cell["col"], cell["row"])
        if cell["terrain"] in ANY_WATER or cell["terrain"] == "mountains":
            continue
        if all(hex_distance(h, tuple(p)) > bld.CLEAR_RADIUS for p in places):
            if not bld.ruler_here(store, cell.get("region_id")):
                return list(h)
    if tries:
        _free_region(store)
        return _open_ground(store, tries - 1)
    raise AssertionError("no open ground")


def _wood_and_metal(sheet, wood=60, metal=20):
    for kind, n in (("woods", wood), ("metals", metal)):
        item = itm.make_item("material", f"Test {kind}", qty=n, source="test")
        item["material"] = {"skill": "x", "kind": kind, "tier": 0}
        itm.add_item(sheet, item)


def _days_pass(store, n):
    raw = store.get_world_meta("clock") or {"day": 1}
    store.set_world_meta("clock", {**raw, "day": int(raw.get("day", 1)) + n})


def _setup(client, wid, pc):
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    settings = store.get_meta("settings")
    store.set_meta("settings", {**settings, "addons": ["building"]})
    return store


def test_found_a_village_build_farm_and_stables_over_days(game):
    client, wid, pc, _ = game
    store = _setup(client, wid, pc)
    ground = _open_ground(store)
    store.set_meta("party", {"hex": ground})
    sheet = store.get_character(pc["id"])
    sheet["gold"] = 2000
    _wood_and_metal(sheet)
    _put(store, sheet)
    r = client.post(f"/api/worlds/{wid}/play/building", json={"action": "found", "name": "Hollowmere"})
    assert r.status_code == 200, r.text
    view = r.json()
    village = store.get_entity(view["holdings"][0]["settlement_id"])
    assert village["name"] == "Hollowmere" and village["data"]["player_built"]
    assert view["here"] == view["holdings"][0]["id"]  # we stand in it now
    assert any(f["name"] == "Hollowmere" for f in client.get(f"/api/worlds/{wid}/map").json()["features"].values())
    for kind in ("farm", "stables"):
        r = client.post(f"/api/worlds/{wid}/play/building", json={"action": "build", "kind": kind})
        assert r.status_code == 200, r.text
    farm = next(b for b in r.json()["holdings"][0]["buildings"] if b["type"] == "farm")
    assert farm["level"] == 0 and farm["work"]["days_left"] >= 1
    # Without manpower, day labourers are paid in gold.
    spent = 2000 - store.get_character(pc["id"])["gold"]
    assert spent == bld.FOUND_COST + sum(bld.cost(k, 1)["gold"] + bld.cost(k, 1)["workers"] * bld.LABOUR_GOLD for k in ("farm", "stables"))
    _days_pass(store, 3)
    view = client.get(f"/api/worlds/{wid}/play/building").json()
    built = {b["type"]: b for b in view["holdings"][0]["buildings"]}
    assert built["farm"]["level"] == 1 and built["stables"]["level"] == 1
    assert view["holdings"][0]["store"].get("Rations", 0) > 0
    daily = client.get(f"/api/worlds/{wid}/play").json()["upkeep"]
    assert any(x["label"].startswith("Upkeep of Hollowmere") for x in daily["lines"])
    assert any(x["label"] == "Hired staff" for x in daily["lines"])
    # Own stables keep mounts rent-free.
    sheet = store.get_character(pc["id"])
    itm.add_item(sheet, {**mnt.make("common", random.Random(1)), "equipped": True})
    _put(store, sheet)
    m = next(x for x in mnt.owned(store.get_character(pc["id"])))
    r = client.post(f"/api/worlds/{wid}/play/mounts", json={"action": "stable", "mount_id": m["id"]})
    assert r.status_code == 200, r.text
    assert mnt.rent_lines(store, store.get_character(pc["id"])) == []
    # Too close to a place: can't found a second village right next to it.
    assert "Too close" in bld.site_problem(store, ground) or bld.site_problem(store, ground)


def test_plot_shop_sells_stock_and_reports(game):
    client, wid, pc, _ = game
    store = _setup(client, wid, pc)
    town = next(t for t in store.list_entities("settlement") if t["data"].get("hex") and t["data"].get("kind") in ("town", "city", "village"))
    store.set_meta("party", {"hex": town["data"]["hex"]})
    book = store.get_meta("reputation") or {}  # the town and its rulers don't mind the hero
    for who in (town["id"], town["data"].get("ruling_faction_id")):
        if who:
            book[who] = {"affinity": 0, "notoriety": 0, "history": []}
    store.set_meta("reputation", book)
    sheet = store.get_character(pc["id"])
    sheet["gold"] = 3000
    _wood_and_metal(sheet)
    for k in range(4):
        itm.add_item(sheet, itm.make_item("longsword", f"Fine sword {k}", source="test", qty=1))
    _put(store, sheet)
    r = client.post(f"/api/worlds/{wid}/play/building", json={"action": "plot"})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/worlds/{wid}/play/building", json={"action": "build", "kind": "farm"})
    assert r.status_code == 400 and "plot" in r.json()["detail"]
    r = client.post(f"/api/worlds/{wid}/play/building", json={"action": "build", "kind": "shop"})
    assert r.status_code == 200
    _days_pass(store, 2)
    view = client.get(f"/api/worlds/{wid}/play/building").json()
    shop_b = next(b for b in view["holdings"][0]["buildings"] if b["type"] == "shop")
    assert shop_b["level"] == 1
    for s in [i for i in view["pack"] if i["name"].startswith("Fine sword")]:
        r = client.post(f"/api/worlds/{wid}/play/building", json={"action": "stock", "building_id": shop_b["id"], "item_id": s["id"]})
        assert r.status_code == 200, r.text
    client.post(f"/api/worlds/{wid}/play/building", json={"action": "price", "building_id": shop_b["id"], "markup": 0.6})
    gold = store.get_character(pc["id"])["gold"]
    _days_pass(store, 6)
    view = client.get(f"/api/worlds/{wid}/play/building").json()
    shop_b = next(b for b in view["holdings"][0]["buildings"] if b["type"] == "shop")
    report = shop_b["shop"]["report"]
    assert report and sum(r["gold"] for r in report) > 0
    after = store.get_character(pc["id"])["gold"]
    assert after > gold - 100  # sales came in (minus a few days' upkeep)
    lines = upkeep.daily(store, store.get_character(pc["id"]))["lines"]
    settled = [x for x in lines if x.get("settled")]
    assert all(x["amount"] > 0 for x in settled)


def test_needs_the_add_on_and_materials():
    sheet = {"inventory": [], "gold": 1000, "id": "h"}
    assert bld.held(sheet, "wood") == 0
    _wood_and_metal(sheet, 5, 0)
    assert bld.held(sheet, "wood") == 5
    bld._use(sheet, "wood", 3)
    assert bld.held(sheet, "wood") == 2
    assert bld.cost("stables", 2) == {"gold": 160, "wood": 16, "metal": 4, "workers": 6, "days": 2}
    assert bld.effect("stables", 4) == 12 and bld.effect("farm", 2) == 6
