"""More continents, built in the background after play begins (app/worldgen/continents.py)."""

from app.llm.fake import FakeLLMService
from app.storage.world_store import WorldRegistry
from app.worldgen import continents as ct
from app.worldgen.hexmap import MAP_SIZES
from app.worldgen.pipeline import WorldGenerator
from app.worldgen.settings import WorldSettings


async def _world(data_dir, n=3, size="small"):
    registry = WorldRegistry(data_dir / "worlds")
    _, store = registry.create("test")
    settings = WorldSettings(prompt="islands of glass and storm", world_size=size, seed=5, continents=n)
    await WorldGenerator(FakeLLMService(seed=2), store, settings).run()
    return store, settings


async def test_one_continent_has_nothing_to_build(isolated_data_dir):
    store, settings = await _world(isolated_data_dir, n=1)
    assert ct.plan(store) == [] and ct.pending(store) is None
    assert not await ct.build_step(FakeLLMService(), store, settings)


async def test_continents_grow_the_world(isolated_data_dir):
    store, settings = await _world(isolated_data_dir, n=3)
    plan = ct.plan(store)
    assert [c["status"] for c in plan] == ["ready", "waiting", "waiting"]
    before = {(h["col"], h["row"]): h for h in store.all_hexes()}
    named_before = len(store.get_world_meta("grind_spots") or {})
    regions_before = {e["id"] for e in store.list_entities("region")}
    cols, rows = MAP_SIZES["small"]

    llm = FakeLLMService(seed=9)
    steps = 0
    while await ct.build_step(llm, store, settings):
        steps += 1
        assert steps < 200
    assert all(c["status"] == "ready" and c["name"] for c in ct.plan(store))
    assert steps >= 2 * (len(ct.STEPS) + 1)  # one model call per step at least (lists take a few), and laying out

    # The map grew to the right; nothing already on it changed.
    size = store.get_world_meta("map_size")
    assert size["cols"] == 2 * (cols + ct.SEA_GAP) + cols and size["rows"] == rows
    after = {(h["col"], h["row"]): h for h in store.all_hexes()}
    assert len(after) == size["cols"] * size["rows"]
    for k, h in before.items():
        assert after[k]["terrain"] == h["terrain"] and after[k]["region_id"] == h["region_id"]

    # New regions, towns and places sit on their own continent's block, with lore to find.
    new_regions = [e for e in store.list_entities("region") if e["id"] not in regions_before]
    assert new_regions and all(e["data"]["continent"] in (1, 2) for e in new_regions)
    for t in store.list_entities("settlement"):
        k = t["data"].get("continent", 0)
        ox, _ = ct.offset(k, cols, rows)
        assert ox <= t["data"]["hex"][0] < ox + cols
        assert after[tuple(t["data"]["hex"])]["feature_id"] == t["id"]
        if k:
            assert t["data"]["npcs_pending"]
    lore = store.list_lore(include_undiscovered=True)
    assert len([e for e in lore if "continent" in (e.get("tags") or [])]) == 2
    hidden = {e["entity_id"] for e in lore if not e["discovered"]}
    assert {e["id"] for e in new_regions} <= hidden

    # Grind spots on the new land got names.
    from app.play import grind

    named = store.get_world_meta("grind_spots") or {}
    new_spots = [s for s in grind.compute(store) if s["region_id"] not in regions_before]
    assert new_spots and len(named) > named_before  # ones the model skips keep code names

    # Each new continent has its own peoples, classes and gods, playable only once landed on.
    for k in (1, 2):
        mine = {kind: [e for e in store.list_entities(kind) if e["data"].get("continent") == k] for kind in ("race", "class", "deity")}
        assert 3 <= len(mine["race"]) <= 5 and 1 <= len(mine["class"]) <= 2 and mine["deity"]
        assert all(e["data"]["native"] and not ct.playable(store, e) for e in mine["race"] + mine["class"])
        towns = [t for t in store.list_entities("settlement") if t["data"].get("continent") == k]
        assert any(set(t["data"]["race_ids"]) & {r["id"] for r in mine["race"]} for t in towns)
        pools = {kind: (store.get_meta(f"gen:c{k}:{kind}") or {}).get(kind) for kind in ("plants", "animals", "foes")}
        assert all(pools.values())
    first = {e["name"].lower() for e in store.list_entities("race") if not e["data"].get("continent")}
    assert not first & {e["name"].lower() for e in store.list_entities("race") if e["data"].get("continent")}
    town = next(t for t in store.list_entities("settlement") if t["data"].get("continent") == 1)
    line = ct.touch(store, town["data"]["hex"])
    assert line and "first to set foot" in line and 1 in ct.landed(store)
    assert ct.touch(store, town["data"]["hex"]) is None  # only the first time
    native = next(e for e in store.list_entities("race") if e["data"].get("continent") == 1)
    assert ct.playable(store, native)


async def test_offsets_keep_rows_even():
    for k in range(6):
        ox, oy = ct.offset(k, 28, 20)
        assert oy % 2 == 0
    assert ct.offset(3, 28, 20)[1] > 20


async def test_worker_builds_while_quiet(isolated_data_dir):
    from types import SimpleNamespace

    from app.jobs import JobManager

    store, settings = await _world(isolated_data_dir, n=2)
    published = []
    app = SimpleNamespace(
        llm=FakeLLMService(seed=3),
        worlds=WorldRegistry(isolated_data_dir / "worlds"),
        jobs=JobManager(),
        events=SimpleNamespace(publish=lambda w, kind, data: published.append((kind, data))),
    )
    worker = ct.ContinentWorker(app)
    for _ in range(80):
        if not await worker.tick():
            break
    assert ct.pending(store) is None
    assert published and published[-1][0] == "continent"

    # While the model is busy (the DM just answered), the worker waits.
    store2, _ = await _world(isolated_data_dir, n=2)
    import time

    app.llm.last_used = time.time()
    assert await worker.tick() == 0


async def test_each_continent_has_its_own_materials_and_recipes(isolated_data_dir):
    from app.skills import catalog as cat
    from app.skills import local
    from app.skills import recipes as rcp
    from app.skills import training as tr

    store, settings = await _world(isolated_data_dir, n=2)
    llm = FakeLLMService(seed=9)
    while await ct.build_step(llm, store, settings):
        pass
    mine = local.names(store, 1)
    assert set(mine) == {"metals", "woods", "fish"} and all(len(v) == 6 for v in mine.values())
    rows = local.recipes(store, only_landed=False)
    assert rows and all(r["local"] == 1 and r["passive"] for r in rows)
    assert not local.recipes(store)  # nobody has landed there yet

    town = next(t for t in store.list_entities("settlement") if t["data"].get("continent") == 1)
    here = town["data"]["hex"]
    r = rows[0]
    kind = local.SKILL_KIND[r["skill"]]
    gather = cat.skill(store, "mining" if kind == "metals" else "woodcutting")
    assert mine[kind][0] in cat.product(store, gather, 0, here)  # the local metal or wood
    assert cat.product(store, gather, 0) == gather["item"].format(m=cat.materials(store)[kind][0])
    raw = tr.material_item(store, gather, r["tier"], qty=10, name=cat.product(store, gather, r["tier"], here))
    assert raw["material"]["local"] == 1 and raw["material"]["tier"] == r["tier"]

    ct.touch(store, here)
    assert local.recipes(store)
    assert rcp.batches({"inventory": [raw]}, r) >= 1
    made = rcp.make_output(store, r, "Ysolde")
    assert made["name"] == r["name"] and made["passive"] == r["passive"] and made["rarity"] != "common"
    assert rcp.get(r["id"], store)["id"] == r["id"]
    plain = {"inventory": [tr.material_item(store, gather, r["tier"], qty=10)]}
    assert rcp.batches(plain, r) == 0  # the world's own won't do for a local recipe
    from app.play.cards import gear

    made["equipped"] = True
    assert any(p["kind"] == r["passive"] for p in gear.passives_of({"level": 20, "inventory": [made]}))
