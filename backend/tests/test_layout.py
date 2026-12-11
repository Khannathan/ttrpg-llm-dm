"""Regions spread over the continent by code (app/worldgen/layout.py)."""

import asyncio
import math
from collections import Counter

from app.llm.fake import FakeLLMService
from app.storage.world_store import WorldRegistry
from app.worldgen import layout
from app.worldgen.hexmap import MapRegion, generate_map
from app.worldgen.pipeline import WorldGenerator
from app.worldgen.settings import WorldSettings


def test_spots_spread_out_and_keep_their_order():
    s16 = layout.spots(16, 3)
    assert layout.spots(10, 3) == s16[:10]  # adding regions never moves the first ones
    gap = min(math.dist(a, b) for i, a in enumerate(s16) for b in s16[i + 1 :])
    assert gap > 0.1
    assert all(layout.EDGE <= c <= 1 - layout.EDGE for p in s16 for c in p)
    words = Counter(layout.compass(p) for p in s16)
    assert len(words) >= 7 and max(words.values()) <= 4  # no corner gets the lot
    assert layout.describe((0.5, 0.5)) == "the heart of the land"
    assert layout.describe((0.2, 0.2)) == "far northwest, near the coast"


def test_regions_on_a_huge_map_get_fair_shares():
    regions = [MapRegion(id=f"r{i}", biome="forest", location="southwest", spot=p) for i, p in enumerate(layout.spots(16, 7))]
    m = generate_map(regions, [], size="huge", seed=5)
    sizes = Counter(v for v in m.region.values() if v)
    assert len(sizes) == 16 and min(sizes.values()) * 4 > max(sizes.values())


def test_a_world_places_every_region_on_its_spot(tmp_path):
    _, store = WorldRegistry(tmp_path / "worlds").create("w")
    asyncio.run(WorldGenerator(FakeLLMService(seed=3), store, WorldSettings(prompt="a drowned empire", world_size="small", seed=2)).run())
    regions = store.list_entities("region")
    seed = store.get_meta("layout_seed")
    assert [r["data"]["spot"] for r in regions] == [list(p) for p in layout.spots(len(regions), seed)]
    assert all(r["data"]["location"] == layout.compass(r["data"]["spot"]) for r in regions)
