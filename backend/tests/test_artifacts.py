"""Artifacts of Power: one per world boss, drop chance growing with kills, tradable and
returned to the boss when the holder is deleted; XP, tier gates, essence, evolutions;
one worn (two with the rare cape); a hero's own level-1 artifact."""

import random

import pytest

from app.play import artifacts as arts
from app.rules import items as itm
from tests.conftest import as_hero
from tests.test_grind import _cards, _store
from tests.test_mounts import _put
from tests.test_play import game  # noqa: F401  (fixture)


class _Store:
    def __init__(self):
        self.meta = {}

    def get_world_meta(self, k):
        return self.meta.get(k)

    def set_world_meta(self, k, v):
        self.meta[k] = v


def test_drop_chance_grows_and_only_one_exists():
    store = _Store()
    boss = {"id": "boss:1", "name": "Vharoth"}
    e = arts.entry(store, boss)
    assert e["slot"] in ("weapon", "armor", "cape") and "Vharoth" in e["name"]
    assert arts.chance(e) == arts.BASE_CHANCE
    store.meta[arts.META]["boss:1"]["kills"] = 10_000
    assert arts.chance(arts.registry(store)["boss:1"]) == arts.MAX_CHANCE

    class Always(random.Random):
        def random(self):
            return 0.0

    item = arts.on_kill(store, boss, Always())
    assert item and item["artifact"]["boss_id"] == "boss:1" and not item.get("bound")
    assert arts.on_kill(store, boss, Always()) is None  # only one exists
    back = arts.release_held(store, {"inventory": [item]})
    assert back and not arts.registry(store)["boss:1"]["held"]


def test_growth_tiers_and_evolutions():
    sheet = {"level": 30, "inventory": []}
    item = arts.make("Oathbreaker", "longsword", "", 1, "test")
    item["equipped"] = True
    itm.add_item(sheet, item)
    lines = arts.gain(sheet, 10**7)
    a = item["artifact"]
    assert a["level"] == arts.TIERS[0] and lines  # waits at the first gate
    assert arts.can_tier(item)
    with pytest.raises(arts.ArtifactError):
        import asyncio

        asyncio.run(arts.offer(None, None, sheet, item))
    itm.add_item(sheet, arts.essence({"name": "Vharoth"}, 5))
    a["offer"] = arts.fallback_options(item, random.Random(1))
    chosen = arts.evolve(item, 1)
    assert a["tier"] == 1 and a["evolutions"] == [chosen]
    ps = arts.passives(sheet)
    assert ps and ps[0]["kind"] == chosen["kind"]
    arts.gain(sheet, 10**7)
    assert a["level"] == arts.TIERS[1]


def test_one_artifact_worn_unless_the_cape_allows_two():
    sheet = {"level": 5, "inventory": [], "armor_training": "heavy", "abilities": {"DEX": {"mod": 0}}, "armor_class": 10}
    sword = itm.add_item(sheet, arts.make("A", "longsword", "", 1, "t"))
    mail = itm.add_item(sheet, arts.make("B", "chain_mail", "", 1, "t"))
    itm.equip(sheet, sword["id"])
    with pytest.raises(ValueError):
        itm.equip(sheet, mail["id"])
    cape = itm.add_item(sheet, itm.make_item("mantle", "Twinclasp", "epic", "", source="t", level=1))
    cape["artifact_slot"] = True
    cape["level"] = 1
    itm.equip(sheet, cape["id"])
    itm.equip(sheet, mail["id"])
    assert len(arts.worn(sheet)) == 2
    with pytest.raises(ValueError):
        itm.equip(sheet, cape["id"], on=False)


def test_design_your_own_and_the_screen(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    r = client.get(f"/api/worlds/{wid}/play/artifacts")
    assert r.status_code == 400
    store.set_meta("settings", {**store.get_meta("settings"), "addons": ["artifacts_of_power"]})
    view = client.get(f"/api/worlds/{wid}/play/artifacts").json()
    assert view["can_design"] and view["slots"] == 1
    r = client.post(f"/api/worlds/{wid}/play/artifacts", json={"action": "design", "name": "Grandmother's Thimble", "slot": "cape", "description": "Small, warm, stubborn."})
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["artifacts"][0]["name"] == "Grandmother's Thimble" and not view["can_design"]
    r = client.post(f"/api/worlds/{wid}/play/artifacts", json={"action": "design", "name": "Another", "slot": "weapon"})
    assert r.status_code == 400
    # Tier up through the API: the evolutions are offered, then one is chosen.
    sheet = store.get_character(pc["id"])
    art = next(i for i in sheet["inventory"] if i.get("artifact"))
    art["artifact"]["level"] = arts.TIERS[0]
    itm.add_item(sheet, arts.essence({"name": "Vharoth"}, 10))
    _put(store, sheet)
    r = client.post(f"/api/worlds/{wid}/play/artifacts", json={"action": "tier", "item_id": art["id"]})
    assert r.status_code == 200, r.text
    offer = r.json()["artifacts"][0]["offer"]
    assert 2 <= len(offer) <= 3
    r = client.post(f"/api/worlds/{wid}/play/artifacts", json={"action": "evolve", "item_id": art["id"], "index": 0})
    assert r.status_code == 200 and r.json()["artifacts"][0]["tier"] == 1
