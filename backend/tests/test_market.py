"""Supply and demand (app/play/market.py), coin names, and the daily upkeep number."""

from app.llm.fake import FakeLLMService
from app.play import market, upkeep
from app.storage.world_store import WorldRegistry
from app.worldgen.pipeline import WorldGenerator
from app.worldgen.settings import WorldSettings


async def _world(data_dir):
    registry = WorldRegistry(data_dir / "worlds")
    _, store = registry.create("m")
    await WorldGenerator(FakeLLMService(seed=4), store, WorldSettings(prompt="a drowned empire", seed=3)).run()
    return store


async def test_towns_price_goods_by_the_land_around_them(isolated_data_dir):
    store = await _world(isolated_data_dir)
    towns = store.list_entities("settlement")
    seen = [market.factors(store, t) for t in towns]
    for f in seen:
        assert set(f) == set(market.GOODS) and all(market.CHEAPEST <= v <= market.DEAREST for v in f.values())
    # Somewhere is cheaper than somewhere else for some good: trading between towns can pay.
    assert any(max(f[g] for f in seen) - min(f[g] for f in seen) >= 0.1 for g in market.GOODS)
    hide = {"kind": "material", "material": {"kind": "beasts", "tier": 0}, "price": 10}
    t = towns[0]
    assert market.factor(store, t, hide) == market.factors(store, t)["beasts"]
    assert market.factor(store, t, {"kind": "consumable"}) == 1.0


async def test_coin_and_upkeep(isolated_data_dir):
    store = await _world(isolated_data_dir)
    assert market.coin(store)  # the world's name, or gold
    hero = {"id": "pc:1", "name": "Ash"}
    u = upkeep.daily(store, hero)
    assert u["net"] == 0 and u["rations"] >= 1 and u["note"]

    @upkeep.source
    def stable(store_, character):
        return [{"label": "stable rent", "amount": -3}, {"label": "shop takings", "amount": 10}]

    try:
        u = upkeep.daily(store, hero)
        assert u["net"] == 7 and len(u["lines"]) == 2
    finally:
        upkeep.SOURCES.remove(stable)
