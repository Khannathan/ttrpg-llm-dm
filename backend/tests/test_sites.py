"""Towns, places and small sites shared out over the regions (app/worldgen/sites.py), and
townsfolk by town size."""

import asyncio

from app.llm.fake import FakeLLMService
from app.storage.world_store import WorldRegistry
from app.worldgen import prompts, scale, sites
from app.worldgen.pipeline import WorldGenerator
from app.worldgen.settings import WorldSettings


def test_spread_shares_by_weight_and_gives_every_region_one():
    assert sites.spread(10, [1, 1, 1, 1]) == [3, 3, 2, 2]
    assert sites.spread(3, [5, 1, 1, 1]) == [2, 1, 0, 0]  # too few to go round
    out = sites.spread(60, [5, 4, 1, 1, 3])
    assert sum(out) == 60 and min(out) >= 1 and out[0] > out[2]


def test_safe_regions_get_more_towns_and_dangerous_ones_more_ruins():
    regions = [{"name": "Vale", "danger_level": 1}, {"name": "Waste", "danger_level": 5}]
    towns, places = sites.town_slots(regions, 12), sites.place_slots(regions, 12)
    assert towns.count("Vale") > towns.count("Waste") >= 1
    assert places.count("Waste") > places.count("Vale") >= 1
    text = sites.where_task(towns[:3], {"Vale": "The Crown", "Waste": None})
    assert "in Vale, held by The Crown" in text


def test_sites_fit_their_land_and_get_plain_names_when_skipped():
    regions = [{"name": "Dunes", "biome": "desert", "danger_level": 3}, {"name": "Firs", "biome": "forest", "danger_level": 1}]
    plan = sites.plan(regions, 7, seed=1)
    assert len(plan) == 7 and {p["region"] for p in plan} == {"Dunes", "Firs"}
    assert all(p["kind"] in sites.KINDS[p["biome"]] for p in plan)
    made = sites.entities(plan, [{"name": "Hobb's Well", "description": "A well."}, {}, {"name": "Firs"}], taken=["Firs"])
    assert made[0]["name"] == "Hobb's Well" and made[0]["site"]
    assert made[1]["name"].startswith("The ") and made[2]["name"] != "Firs"  # skipped, and a taken name
    assert len({m["name"] for m in made}) == 7


def test_townsfolk_by_town_size():
    assert scale.townsfolk("village") == 2 and scale.townsfolk("town") == 4 and scale.townsfolk("city") == 6
    assert scale.townsfolk("city", capital=True) == 8 and scale.townsfolk("city", fixed=3) == 3
    task = prompts.npcs_task([{"name": "Aster", "kind": "capital city", "description": "x", "ruler": "The Crown"}], [8], ["Elf"], ["The Crown"])
    assert "8 people" in task and "governs it for The Crown" in task


def test_a_world_has_towns_and_sites_in_every_region(tmp_path):
    _, store = WorldRegistry(tmp_path / "worlds").create("w")
    asyncio.run(WorldGenerator(FakeLLMService(seed=6), store, WorldSettings(prompt="a drowned empire", world_size="small", seed=5)).run())
    small = [p for p in store.list_entities("poi") if p["data"].get("site")]
    assert len(small) == scale.counts("small")["sites"]
    assert all(p["data"].get("hex") for p in small)
    regions = {r["id"] for r in store.list_entities("region")}
    assert {p["data"]["region_id"] for p in small} == regions
