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
    assert store.get_meta("gen:nature") is not None
    life = store.get_world_meta(nature.META)
    assert life and all("plants" in v and "animals" in v for v in life.values())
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
