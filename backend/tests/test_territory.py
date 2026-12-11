"""Faction territories at world creation (app/worldgen/territory.py)."""

import asyncio

from app.llm.fake import FakeLLMService
from app.play import lands
from app.storage.world_store import WorldRegistry
from app.worldgen import layout, territory
from app.worldgen.pipeline import WorldGenerator
from app.worldgen.settings import WorldSettings


def _connected(held, near):
    if not held:
        return True
    seen, todo = {held[0]}, [held[0]]
    while todo:
        i = todo.pop()
        for j in near[i]:
            if j in held and j not in seen:
                seen.add(j)
                todo.append(j)
    return seen == set(held)


def test_factions_grow_connected_territories_over_three_quarters_of_the_land():
    regions = [{"name": f"R{i}", "spot": p} for i, p in enumerate(layout.spots(20, 4))]
    factions = [{"name": f"F{i}", "reach": r} for i, r in enumerate(["empire", "great", "regional", "regional", "local", "local"])]
    # Two factions share a home: the second starts next door.
    owner = territory.assign(regions, factions, [0, 5, 9, 9, 14, None], seed=1)
    assert sum(o is not None for o in owner) == 15  # 75% of 20
    near = territory.neighbours([r["spot"] for r in regions])
    held = {f: [i for i, o in enumerate(owner) if o == f] for f in range(len(factions))}
    assert all(held[f] for f in held)  # everyone holds something
    assert all(_connected(h, near) for h in held.values())
    assert owner[0] == 0 and owner[5] == 1 and owner[14] == 4
    assert len(held[0]) > len(held[4])  # the empire outgrows the local power
    assert territory.assign(regions, factions, [0, 5, 9, 9, 14, None], seed=1) == owner


def test_a_world_starts_with_towns_ruled_by_their_regions_holder(tmp_path):
    _, store = WorldRegistry(tmp_path / "worlds").create("w")
    asyncio.run(WorldGenerator(FakeLLMService(seed=5), store, WorldSettings(prompt="a drowned empire", world_size="medium", seed=4)).run())
    regions = store.list_entities("region")
    claimed = [r for r in regions if r["data"].get("claimed_by")]
    assert len(claimed) >= round(len(regions) * 0.75) - 1
    for t in store.list_entities("settlement"):
        region = store.get_entity(t["data"]["region_id"])
        assert t["data"]["ruling_faction_id"] == region["data"].get("claimed_by")
    rulers = lands.controllers(store)
    assert sum(1 for v in rulers.values() if v) >= len(claimed)
