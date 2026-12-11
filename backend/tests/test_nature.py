"""Flora and fauna (app/worldgen/nature.py): each region's own plants and animals."""

import random

from app.llm.fake import FakeLLMService
from app.skills import catalog as cat
from app.skills import training as tr
from app.storage.world_store import WorldRegistry
from app.worldgen import nature
from app.worldgen.pipeline import WorldGenerator
from app.worldgen.settings import WorldSettings


async def _world(data_dir):
    registry = WorldRegistry(data_dir / "worlds")
    _, store = registry.create("n")
    await WorldGenerator(FakeLLMService(seed=4), store, WorldSettings(prompt="a drowned empire", seed=3)).run()
    return store


def _own(store, region):
    """Give a region a known plant and animal at tier 1 (index 0)."""
    life = store.get_world_meta(nature.META) or {}
    life[region["name"].strip().lower()] = {
        "plants": [{"name": "Bog Nettle", "description": "Stings.", "tier": 1, "hazard": True}],
        "animals": [{"name": "Marsh Hare", "description": "Quick.", "tier": 1, "temperament": "wary",
                     "threat": "minion", "attack_name": "kicks"}],
    }  # fmt: skip
    store.set_world_meta(nature.META, life)


async def test_regions_have_plants_animals_and_codex_pages(isolated_data_dir):
    store = await _world(isolated_data_dir)
    pools = {k: store.get_meta(f"gen:{k}")[k] for k in ("plants", "animals", "foes")}
    assert all(pools.values())
    life = store.get_world_meta(nature.META)
    assert life and all(v["plants"] and v["animals"] and v["foes"] for v in life.values())
    for kind, pool in pools.items():  # every entry of a pool lives somewhere
        used = {x["name"] for v in life.values() for x in v[kind]}
        assert used == {x["name"] for x in pool}
    cats = {e["category"] for e in store.list_lore()}
    assert "flora" in cats and "fauna" in cats
    region = store.list_entities("region")[0]
    assert "flora" in region["data"] and "fauna" in region["data"]


async def test_gathering_in_a_region_yields_its_own_plant_and_animal(isolated_data_dir):
    store = await _world(isolated_data_dir)
    region = store.list_entities("region")[0]
    _own(store, region)
    cell = next(h for h in store.all_hexes() if h.get("region_id") == region["id"])
    here = [cell["col"], cell["row"]]
    herbs, hunt = cat.skill(store, "herbalism"), cat.skill(store, "hunting")
    assert cat.product(store, herbs, 0, here) == "Bog Nettle"
    assert cat.product(store, hunt, 0, here) == "Marsh Hare hide"
    assert cat.product(store, herbs, 0) == cat.materials(store)["herbs"][0]  # elsewhere: the world's own
    assert cat.product(store, herbs, 3, here) == cat.materials(store)["herbs"][3]  # no tier-4 plant here
    item = tr.material_item(store, herbs, 0, name="Bog Nettle")
    assert item["material"]["kind"] == "herbs" and item["material"]["tier"] == 0  # still a tier 1 herb
    sheet: dict = {}
    assert nature.hazard(store, sheet, here, 0, 0.0) == "Bog Nettle" and sheet["lingering"]
    assert nature.hazard(store, {}, here, 0, 0.99) is None


def test_hostile_animals_join_the_regions_foes():
    region = {"name": "Mire", "foes": [{"name": "Bandit", "threat": "standard"}]}
    life = {"mire": {"plants": [], "animals": [
        {"name": "Bog Wolf", "tier": 2, "temperament": "hostile", "threat": "standard", "attack_name": "fangs", "description": ""},
        {"name": "Reed Deer", "tier": 1, "temperament": "docile", "threat": "minion", "attack_name": "", "description": ""}]}}  # fmt: skip
    out = nature.with_beasts(region, life)
    assert [f["name"] for f in out["foes"]] == ["Bandit", "Bog Wolf"] and out["fauna"] == ["Bog Wolf", "Reed Deer"]
    random.seed(1)


def _pool(kind, n, lands, **extra):
    return [{"name": f"{kind} {i}", "lands": [lands[i % len(lands)]], **extra} for i in range(n)]


def test_pools_are_shared_out_by_land_and_danger():
    regions = [{"name": f"R{i}", "biome": ["forest", "desert"][i % 2], "danger_level": 1 + i % 5} for i in range(10)]
    pools = {"plants": _pool("plant", 40, ["forest", "desert"], tier=1),
             "animals": _pool("animal", 40, ["forest", "desert"], tier=2),
             "foes": _pool("foe", 40, ["forest", "desert"], danger=3, threat="standard")}  # fmt: skip
    out = nature.assign(regions, pools, seed=1)
    for r in regions:
        mine = out[r["name"].lower()]
        for kind in pools:
            assert 8 <= len(mine[kind]) <= 14
            home = sum(1 for x in mine[kind] if r["biome"] in x["lands"])
            assert home >= 8  # its own land's first
    for kind, pool in pools.items():
        assert {x["name"] for v in out.values() for x in v[kind]} == {x["name"] for x in pool}
    assert out == nature.assign(regions, pools, seed=1)  # the same seed shares out the same


def test_next_batch_aims_at_the_emptiest_lands():
    regions = [{"name": "A", "biome": "forest", "danger_level": 1}, {"name": "B", "biome": "swamp", "danger_level": 4}]
    lands, dangers = nature.focus(regions, [{"name": "x", "lands": ["forest"]}], k=1)
    assert lands == ["swamp"] and dangers == [4]
