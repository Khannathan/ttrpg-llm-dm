"""The World builder panel: what the models are doing right now (app/llm/activity.py)."""

import asyncio
import time

from fastapi.testclient import TestClient

from app.llm.activity import TRACKER, doing, in_world, label
from app.llm.fake import FakeLLMService
from app.llm.gate import GpuGate, background
from app.worldgen import continents as ct
from app.worldgen.schemas import WorldOverview


def test_labels_come_from_the_caller_the_shape_or_the_job():
    assert label("play", "StorySummary") == "Writing the journal"
    assert label("worldgen", "RegionBatch") == "World building: region batch"
    assert label("names", None) == "Naming: writing text"
    with doing("Shaping Vael: its peoples"):
        assert label("worldgen", "RegionBatch") == "Shaping Vael: its peoples"


def test_requests_show_while_waiting_and_running_then_as_recent():
    TRACKER.clear()

    async def main():
        gate = GpuGate(1)
        hold = asyncio.Event()

        async def ask(world: str, what: str, bg: bool = False):
            with in_world(world), doing(what):
                ctx = background() if bg else doing(what)
                with ctx, TRACKER.request("worldgen", "m", "worldgen") as act:
                    async with gate.use("m"):
                        act.start()
                        await hold.wait()

        a = asyncio.create_task(ask("w1", "Shaping Vael: its peoples"))
        b = asyncio.create_task(ask("w1", "Drawing Ash Wolf", bg=True))
        c = asyncio.create_task(ask("w2", "Another world's secret"))
        await asyncio.sleep(0.01)
        snap = TRACKER.snapshot("w1")
        assert [r["what"] for r in snap["running"]] == ["Shaping Vael: its peoples"]
        assert [r["what"] for r in snap["waiting"]] == ["Drawing Ash Wolf"]
        assert snap["waiting"][0]["background"] is True
        assert snap["elsewhere"] == 1  # counted, never named
        assert "secret" not in str(snap)
        hold.set()
        await asyncio.gather(a, b, c)
        snap = TRACKER.snapshot("w1")
        assert not snap["running"] and not snap["waiting"]
        assert {r["what"] for r in snap["recent"]} == {"Shaping Vael: its peoples", "Drawing Ash Wolf"}
        assert all(r["status"] == "done" for r in snap["recent"])

    asyncio.run(main())


def test_a_failed_request_is_marked_failed():
    TRACKER.clear()
    try:
        with TRACKER.request("dm", "m", "play", "Scene") as act:
            act.start()
            raise RuntimeError("model fell over")
    except RuntimeError:
        pass
    assert TRACKER.snapshot()["recent"][0]["status"] == "failed"


def test_the_stand_in_model_is_tracked_too():
    TRACKER.clear()
    asyncio.run(FakeLLMService().generate_json("worldgen", WorldOverview, []))
    recent = TRACKER.snapshot()["recent"]
    assert recent[0]["what"] == "World building: world overview" and recent[0]["status"] == "done"


async def test_continent_progress_names_the_step(isolated_data_dir):
    from tests.test_continents import _world

    store, settings = await _world(isolated_data_dir, n=2)
    rows = [ct.progress(store, c) for c in ct.plan(store)]
    assert rows[0]["done"] == rows[0]["of"] and rows[1]["done"] == 0 and rows[1]["step"] == "the land itself"
    TRACKER.clear()
    await ct.build_step(FakeLLMService(seed=3), store, settings)
    row = ct.progress(store, ct.plan(store)[1])
    assert row["status"] == "building" and row["done"] == 1 and row["step"] == "its peoples"
    assert TRACKER.snapshot()["recent"][0]["what"] == "Shaping continent 2: the land itself"  # no name yet
    await ct.build_step(FakeLLMService(seed=3), store, settings)
    name = ct.plan(store)[1]["name"]
    assert TRACKER.snapshot()["recent"][0]["what"].startswith(f"Shaping {name}: its peoples")


def test_builder_endpoint(monkeypatch):
    monkeypatch.setenv("TTRPG_FAKE_LLM", "1")
    from app.main import app

    TRACKER.clear()
    with TestClient(app) as client:
        world_id = client.post("/api/worlds", json={"prompt": "islands of glass", "world_size": "small", "seed": 4}).json()["world_id"]
        for _ in range(200):
            if client.get(f"/api/worlds/{world_id}").json()["status"] == "ready":
                break
            time.sleep(0.05)
        b = client.get(f"/api/worlds/{world_id}/builder").json()
        assert b["model"] == "stand-in" and b["job"] is None and b["running"] == [] and b["elsewhere"] == 0
        # World creation's calls were this world's, named after the step they were for.
        assert b["recent"] and all(r["world"] == world_id for r in b["recent"])
        assert any(r["what"].startswith("Building the world: ") for r in b["recent"])
        assert b["continents"] == []  # one continent: nothing more to shape
