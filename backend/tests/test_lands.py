"""Faction lands (app/play/lands.py): each region's ruler, its tax and patrols."""

from app.llm.fake import FakeLLMService
from app.play import lands
from app.play import world as wld
from app.storage.world_store import WorldRegistry
from app.worldgen.pipeline import WorldGenerator
from app.worldgen.settings import WorldSettings


async def _world(data_dir):
    registry = WorldRegistry(data_dir / "worlds")
    _, store = registry.create("l")
    await WorldGenerator(FakeLLMService(seed=4), store, WorldSettings(prompt="a drowned empire", seed=3)).run()
    return store


async def test_regions_are_ruled_by_who_holds_their_towns(isolated_data_dir):
    store = await _world(isolated_data_dir)
    rulers = lands.controllers(store)
    assert set(rulers) == {r["id"] for r in store.list_entities("region")}
    towns_in = {t["data"].get("region_id") for t in store.list_entities("settlement")}
    held = [(rid, fid) for rid, fid in rulers.items() if fid and rid in towns_in]
    assert held
    rid, fid = held[0]
    others = [f["id"] for f in store.list_entities("faction") if f["id"] != fid]
    if not others:
        return
    # Capturing every town in the region hands it over.
    w = wld.state(store)
    for t in store.list_entities("settlement"):
        if t["data"].get("region_id") == rid:
            w["towns"][t["id"]]["controller"] = others[0]
    store.set_meta("world", w)
    assert lands.controllers(store)[rid] == others[0]
    view = lands.overlay(store)[rid]
    assert view["id"] == others[0] and view["colour"].startswith("#") and 0 <= view["tax"] <= 0.15


def test_tax_and_patrols_follow_the_ruler():
    king = {"data": {"kind": "kingdom", "alignment": "lawful neutral"}}
    raiders = {"data": {"kind": "tribe", "alignment": "chaotic evil"}}
    assert lands.tax(king) == 0.10 and lands.patrols(king) == -1
    assert lands.tax(raiders) == 0.0 and lands.patrols(raiders) == 1
    assert lands.tax(None) == 0.0 and lands.patrols(None) == 0
