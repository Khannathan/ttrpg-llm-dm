import pytest

from app.llm.fake import FakeLLMService
from app.storage.world_store import WorldRegistry
from app.worldgen.pipeline import STEPS, NameMatcher, WorldGenerator
from app.worldgen.settings import WorldSettings


def make_world(data_dir, seed=1, size="small"):
    registry = WorldRegistry(data_dir / "worlds")
    world_id, store = registry.create("test")
    settings = WorldSettings(prompt="a drowned empire ruled by pirate queens", world_size=size, seed=seed)
    return world_id, store, settings


def test_name_matcher():
    m = NameMatcher({"Ashen Vale": "region:ashen-vale", "Saltmarch": "region:saltmarch"})
    assert m.match("the Ashen Vale") == "region:ashen-vale"
    assert m.match("ashen vale region") == "region:ashen-vale"
    assert m.match("Saltmarsh") == "region:saltmarch"
    assert m.match("") is None and m.match("none") is None and m.match("Kingdom of Elsewhere") is None


async def test_full_generation_produces_a_consistent_world(isolated_data_dir):
    _, store, settings = make_world(isolated_data_dir)
    seen = []
    await WorldGenerator(FakeLLMService(seed=4), store, settings, on_progress=lambda k, s, m: seen.append((k, s))).run()

    assert store.get_meta("status") == "ready"
    assert [k for k, s in seen if s == "done"] == [k for k, _ in STEPS]
    ids = {e["id"] for e in store.list_entities()}

    # Every cross-reference points at something that exists.
    for f in store.list_entities("faction"):
        assert f["data"]["home_region_id"] in ids
        assert f["data"]["leader_id"] in ids
        assert set(f["data"]["rival_ids"]) <= ids and f["id"] not in f["data"]["rival_ids"]
    for t in store.list_entities("settlement"):
        assert t["data"]["region_id"] in ids
        assert t["data"]["ruling_faction_id"] in ids | {None}
        assert t["data"]["race_ids"] and set(t["data"]["race_ids"]) <= ids
        assert t["data"]["hex"]
    for n in store.list_entities("npc"):
        assert n["data"]["race_id"] in ids and n["data"]["settlement_id"] in ids
    for c in store.list_entities("class"):
        assert c["data"]["hit_die"] in (6, 8, 10, 12)

    start = store.get_meta("start")
    assert start["settlement_id"] in ids
    tile = next(h for h in store.load_map()["hexes"] if [h["col"], h["row"]] == start["hex"])
    assert tile["feature_id"] == start["settlement_id"]


async def test_codex_hides_secrets_and_undiscovered_entries(isolated_data_dir):
    _, store, settings = make_world(isolated_data_dir)
    await WorldGenerator(FakeLLMService(seed=4), store, settings).run()
    visible = store.list_lore()
    everything = store.list_lore(include_undiscovered=True)
    assert {e["category"] for e in visible} >= {"world", "history", "race", "class", "region", "faction", "settlement"}
    assert len(everything) > len(visible)
    secrets = [n["data"]["secret"] for n in store.list_entities("npc") if n["data"]["secret"]]
    bodies = " ".join(e["body"] for e in everything)
    assert secrets and not any(s in bodies for s in secrets)


class FlakyLLM(FakeLLMService):
    """Fails once on the settlements step, like LM Studio being closed mid-run."""

    def __init__(self):
        super().__init__(seed=4)
        self.failed = False

    async def generate_json(self, role, schema, messages, *, temperature=None):
        if schema.__name__ == "SettlementList" and not self.failed:
            self.failed = True
            raise RuntimeError("LM Studio went away")
        return await super().generate_json(role, schema, messages, temperature=temperature)


async def test_failed_generation_resumes_without_redoing_steps(isolated_data_dir):
    _, store, settings = make_world(isolated_data_dir)
    llm = FlakyLLM()
    with pytest.raises(RuntimeError):
        await WorldGenerator(llm, store, settings).run()
    assert store.get_meta("status") == "failed"
    before = list(llm.calls)
    await WorldGenerator(llm, store, settings).run()
    assert store.get_meta("status") == "ready"
    redone = llm.calls[len(before):]
    assert "WorldOverview" not in redone and "RaceList" not in redone
    assert redone[0] == "SettlementList"


async def test_reassembly_is_idempotent(isolated_data_dir):
    _, store, settings = make_world(isolated_data_dir)
    llm = FakeLLMService(seed=4)
    await WorldGenerator(llm, store, settings).run()
    counts = {k: len(store.list_entities(k)) for k in ("race", "npc", "settlement")}
    lore = len(store.list_lore(include_undiscovered=True))
    calls = len(llm.calls)
    store.set_meta("status", "failed")
    await WorldGenerator(llm, store, settings).run()  # everything cached: code steps only
    assert len(llm.calls) == calls
    assert {k: len(store.list_entities(k)) for k in counts} == counts
    assert len(store.list_lore(include_undiscovered=True)) == lore
