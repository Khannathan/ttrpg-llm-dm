"""World scale (app/worldgen/scale.py), lists made in batches (batches.py) and the census."""

import asyncio

from app.llm.fake import FakeLLMService
from app.storage.world_store import WorldRegistry
from app.worldgen import batches, census, scale
from app.worldgen.pipeline import WorldGenerator
from app.worldgen.settings import WorldSettings


def test_counts_grow_with_world_size_and_the_player_can_override():
    small, epic = scale.counts("small"), scale.counts("epic")
    assert epic["regions"] == 20 and epic["settlements"] == 60 and epic["plants"] == epic["animals"] == epic["foes"] == 100
    assert all(epic[k] > small[k] for k in small)
    assert scale.counts("medium", races=17, factions=3)["races"] == 17
    assert scale.counts("medium", races=99)["races"] == scale.MAX_PICK
    s = WorldSettings(prompt="a drowned empire", world_size="huge")
    assert s.race_count is None and s.counts["races"] == 12 and s.counts["factions"] == 10
    assert WorldSettings(prompt="x x x", race_count=3).counts["races"] == 3


def _store(tmp_path):
    _, store = WorldRegistry(tmp_path / "worlds").create("w")
    return store


def test_a_long_list_is_asked_for_in_batches_with_names_kept_apart(tmp_path):
    store = _store(tmp_path)
    asked: list[str] = []
    replies = iter(
        [
            {"things": [{"name": "Ashford"}, {"name": "Brightwater"}, {"name": "Coldharbour"}]},
            {"things": [{"name": "The Ashford"}, {"name": "Brightwaters"}, {"name": "Duskmere"}]},  # two repeats
            {"things": []},  # a short reply is followed by another call
            {"things": [{"name": "Elmstead"}, {"name": "Farrow"}, {"name": "Glen"}]},
        ]
    )

    async def ask(task):
        asked.append(task)
        return next(replies)

    out = asyncio.run(batches.make_list(store, "things", "things", 5, lambda n, made: f"make {n}; have {len(made)}", ask, kind="races"))
    assert [t["name"] for t in out["things"]] == ["Ashford", "Brightwater", "Coldharbour", "Duskmere", "Elmstead"]
    assert asked[0] == "make 3; have 0" and asked[1] == "make 2; have 3" and asked[3] == "make 1; have 4"
    assert store.get_meta("gen:things") == out and store.get_meta("part:things") is None
    # Cached: asking again makes no calls.
    assert asyncio.run(batches.make_list(store, "things", "things", 5, lambda n, m: "", ask)) == out


def test_a_list_stops_after_its_spare_calls(tmp_path):
    store = _store(tmp_path)
    calls = []

    async def ask(task):
        calls.append(task)
        words = "amber birch cinder dune ember fjord grove heath isle juniper kestrel loch moor".split()
        return {"things": [{"name": words[len(calls) - 1].title() + "wick"}]}

    out = asyncio.run(batches.make_list(store, "t", "things", 30, lambda n, m: "go", ask, kind="races"))
    assert len(calls) == scale.calls_for("races", 30) and len(out["things"]) == len(calls)


def test_names_count_near_misses_as_taken():
    names = batches.Names(["Silverfall", "Ox"])
    assert names.clash("the Silverfall") and names.clash("Silverfal") and names.clash("")
    assert not names.clash("Goldfall") and not names.clash("Oxe")


def test_census_counts_against_the_targets(tmp_path):
    store = _store(tmp_path)
    asyncio.run(WorldGenerator(FakeLLMService(seed=2), store, WorldSettings(prompt="a drowned empire", world_size="small", seed=1)).run())
    c = census.world(store)
    first = c["continents"][0]
    rows = {r["kind"]: r for r in first["rows"]}
    assert rows["regions"]["want"] == 6 and rows["settlements"]["want"] == 12
    assert rows["regions"]["have"] == len(store.list_entities("region"))
    assert rows["settlements"]["have"] == len(store.list_entities("settlement"))
    assert sum(r["settlements"] for r in first["regions"]) == rows["settlements"]["have"]
    assert len(first["regions"]) == rows["regions"]["have"]
    for r in rows.values():
        if r["have"] < r["want"]:
            assert f"{r['label']}: {r['have']} of {r['want']}" in first["short"]
    drafts = census.from_drafts(store)["continents"][0]
    assert {r["kind"]: r["want"] for r in drafts["rows"]} == {r["kind"]: r["want"] for r in first["rows"]}


def test_a_failed_batch_late_in_a_list_keeps_what_is_made(tmp_path):
    import pytest

    from app.llm.structured import StructuredOutputError

    store = _store(tmp_path)
    replies = iter([{"things": [{"name": "Ashford"}, {"name": "Brightwater"}, {"name": "Coldharbour"}]}])

    async def ask(task):
        try:
            return next(replies)
        except StopIteration:
            raise StructuredOutputError("the model failed") from None

    out = asyncio.run(batches.make_list(store, "things", "things", 5, lambda n, m: "", ask, kind="races"))
    assert len(out["things"]) == 3  # 3 of 5 is enough to go on
    # Too few made: the error stands, and what's made is kept for a resume.
    store2 = _store(tmp_path / "b")
    replies = iter([{"things": [{"name": "Ashford"}]}])
    with pytest.raises(StructuredOutputError):
        asyncio.run(batches.make_list(store2, "things", "things", 5, lambda n, m: "", ask, kind="races"))
    assert [t["name"] for t in store2.get_meta("part:things")] == ["Ashford"]
