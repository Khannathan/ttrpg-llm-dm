"""Reviewing world creation one step at a time (app/worldgen/review.py)."""

import time

import pytest
from fastapi.testclient import TestClient

from app.llm.fake import FakeLLMService
from app.storage.world_store import WorldRegistry
from app.worldgen import review as rv
from app.worldgen.pipeline import MAP_BUILT, WorldGenerator
from app.worldgen.settings import WorldSettings


def _world(data_dir, **kw):
    registry = WorldRegistry(data_dir / "worlds")
    _, store = registry.create("test")
    settings = WorldSettings(prompt="a drowned empire ruled by pirate queens", world_size="small", seed=3, review_steps=True, **kw)
    return store, settings


async def _run(store, settings, llm=None):
    s = WorldSettings.model_validate(store.get_meta("settings") or settings.model_dump())
    await WorldGenerator(llm or FakeLLMService(seed=4), store, s).run()


async def test_pauses_after_each_step_until_approved(isolated_data_dir):
    store, settings = _world(isolated_data_dir)
    await _run(store, settings)
    assert store.get_meta("status") == "review"
    assert rv.current(store) == "overview"
    v = rv.view(store)
    assert v["parts"][0]["key"] == "overview" and v["parts"][0]["data"]["name"]
    assert v["steps"][0]["state"] == "current" and v["steps"][1]["state"] == "later"

    seen = []
    for _ in range(len(rv.ORDER)):
        if store.get_meta("status") == "ready":
            break
        seen.append(rv.approve(store))
        await _run(store, settings)
    assert store.get_meta("status") == "ready"
    assert seen == [k for k in rv.ORDER if k not in ("rulebook", "fr_peoples", "fr_foes")]  # free rein is off
    assert store.list_entities("settlement") and store.load_map()["hexes"]


async def test_review_off_runs_straight_through(isolated_data_dir):
    store, settings = _world(isolated_data_dir)
    settings = settings.model_copy(update={"review_steps": False})
    await _run(store, settings)
    assert store.get_meta("status") == "ready"


async def test_stop_reviewing_finishes_on_its_own(isolated_data_dir):
    store, settings = _world(isolated_data_dir)
    await _run(store, settings)
    rv.approve(store, stop_reviewing=True)
    await _run(store, settings)
    assert store.get_meta("status") == "ready"


async def test_edits_flow_into_the_world(isolated_data_dir):
    store, settings = _world(isolated_data_dir)
    await _run(store, settings)
    rv.approve(store)
    await _run(store, settings)  # stops at peoples
    assert rv.current(store) == "races"
    data = store.get_meta("gen:races")
    data["races"][0]["name"] = "Saltborn"
    rv.save(store, "races", data)
    with pytest.raises(rv.ReviewError):
        rv.save(store, "races", {"races": []})  # at least one people
    rv.approve(store, stop_reviewing=True)
    await _run(store, settings)
    assert "Saltborn" in [r["name"] for r in store.list_entities("race")]


async def test_rewrite_add_and_remove_entries(isolated_data_dir):
    store, settings = _world(isolated_data_dir)
    llm = FakeLLMService(seed=4)
    await _run(store, settings, llm)
    for _ in range(3):  # overview, races, classes
        rv.approve(store)
        await _run(store, settings, llm)
    assert rv.current(store) == "regions"
    before = store.get_meta("gen:regions")["regions"]
    v = await rv.rewrite(llm, store, settings, "regions", [1], "make it a volcanic wasteland")
    after = v["parts"][0]["data"]["regions"]
    assert len(after) == len(before)
    assert after[0] == before[0] and after[1] != before[1]

    v = await rv.add(llm, store, settings, "regions", "a floating archipelago of glass")
    assert len(v["parts"][0]["data"]["regions"]) == len(before) + 1
    v = rv.remove(store, "regions", len(before))
    assert len(v["parts"][0]["data"]["regions"]) == len(before)

    # An added region survives the resumed run (fresh replies are trimmed, the player's aren't).
    await rv.add(llm, store, settings, "regions", "a sunken forest")
    rv.approve(store, stop_reviewing=True)
    await _run(store, settings, llm)
    assert len(store.list_entities("region")) == len(before) + 1


async def test_redo_step_with_instructions(isolated_data_dir):
    store, settings = _world(isolated_data_dir)
    await _run(store, settings)
    rv.redo(store, "Make it darker")
    assert store.get_meta("gen:overview") is None
    assert store.get_meta("guide:overview") == "Make it darker"
    await _run(store, settings)
    assert rv.current(store) == "overview" and store.get_meta("gen:overview")


async def test_go_back_keeping_or_redoing_later_steps(isolated_data_dir):
    store, settings = _world(isolated_data_dir)
    await _run(store, settings)
    for _ in range(3):
        rv.approve(store)
        await _run(store, settings)
    assert rv.current(store) == "regions"
    classes = store.get_meta("gen:classes")

    rv.go_back(store, "races", redo_later=False)
    assert rv.current(store) == "races"
    assert store.get_meta("gen:classes") == classes and store.get_meta("approved:classes") is None
    rv.approve(store)
    await _run(store, settings)
    assert rv.current(store) == "classes"  # kept, but shown again

    rv.go_back(store, "races", redo_later=True)
    assert store.get_meta("gen:classes") is None and store.get_meta("gen:regions") is None
    with pytest.raises(rv.ReviewError):
        rv.go_back(store, "map", redo_later=False)  # not reached yet


async def test_map_step_rerolls_and_keeps_paint(isolated_data_dir):
    from app.editor import mapedit

    store, settings = _world(isolated_data_dir)
    for _ in range(30):
        if rv.current(store) == "map":
            break
        if store.get_meta("status") == "review":
            rv.approve(store)
        await _run(store, settings)
    assert rv.current(store) == "map" and store.get_meta(MAP_BUILT)
    seed = store.get_meta("seed")
    rv.reroll_map(FakeLLMService(), store, settings)
    assert store.get_meta("seed") != seed
    hexes = store.load_map()["hexes"]
    land = next(h for h in hexes if h["terrain"] not in ("ocean", "shallows") and not h.get("feature_id"))
    mapedit.paint(store, [land["col"], land["row"]], 0, "desert")
    rv.approve(store, stop_reviewing=True)
    await _run(store, settings)
    assert store.get_meta("status") == "ready"
    tile = next(h for h in store.load_map()["hexes"] if (h["col"], h["row"]) == (land["col"], land["row"]))
    assert tile["terrain"] == "desert"  # the map wasn't drawn again


def test_review_over_http(monkeypatch):
    monkeypatch.setenv("TTRPG_FAKE_LLM", "1")
    from app.main import app

    def wait(client, job_id):
        for _ in range(200):
            job = client.get(f"/api/jobs/{job_id}").json()
            if job["status"] in ("done", "failed"):
                return job
            time.sleep(0.02)
        raise AssertionError("job never finished")

    with TestClient(app) as client:
        resp = client.post(
            "/api/worlds", json={"prompt": "frozen kingdoms at war", "world_size": "small", "seed": 2, "review_steps": True}
        )
        world_id, job_id = resp.json()["world_id"], resp.json()["job_id"]
        assert wait(client, job_id)["status"] == "done"
        assert client.get(f"/api/worlds/{world_id}").json()["status"] == "review"
        v = client.get(f"/api/worlds/{world_id}/review").json()
        assert v["step"] == "overview"

        data = v["parts"][0]["data"]
        data["tagline"] = "Cold steel, colder hearts"
        v = client.put(f"/api/worlds/{world_id}/review/parts/overview", json={"data": data}).json()
        assert v["parts"][0]["data"]["tagline"] == "Cold steel, colder hearts"
        bad = client.put(f"/api/worlds/{world_id}/review/parts/overview", json={"data": {"name": "x"}})
        assert bad.status_code == 422

        job = client.post(f"/api/worlds/{world_id}/review/continue", json={}).json()
        assert wait(client, job["job_id"])["status"] == "done"
        v = client.get(f"/api/worlds/{world_id}/review").json()
        assert v["step"] == "races"
        job = client.post(f"/api/worlds/{world_id}/review/parts/races/rewrite", json={"indices": [0], "instructions": "insect folk"}).json()
        assert wait(client, job["job_id"])["status"] == "done"
        job = client.post(f"/api/worlds/{world_id}/review/redo", json={"instructions": "fewer humans"}).json()
        assert wait(client, job["job_id"])["status"] == "done"
        assert client.get(f"/api/worlds/{world_id}/review").json()["guidance"] == "fewer humans"

        job = client.post(f"/api/worlds/{world_id}/review/continue", json={"stop_reviewing": True}).json()
        assert wait(client, job["job_id"])["status"] == "done"
        assert client.get(f"/api/worlds/{world_id}").json()["status"] == "ready"
        assert client.get(f"/api/worlds/{world_id}/review").status_code == 422


def test_world_options_and_addons():
    from app.worldgen.settings import ADDONS

    s = WorldSettings(prompt="glass islands", addons=["free_rein"])
    assert s.addons == ["free_rein"]
    assert s.has("free_rein") is bool(ADDONS["free_rein"]["ready"])
    assert not WorldSettings(prompt="glass islands").has("free_rein")
    with pytest.raises(Exception):
        WorldSettings(prompt="glass islands", addons=["time_travel"])


async def test_epic_world_builds(isolated_data_dir):
    store, settings = _world(isolated_data_dir)
    settings = settings.model_copy(update={"review_steps": False, "world_size": "epic"})
    await _run(store, settings)
    assert store.get_meta("status") == "ready"
    assert store.get_meta("map_size") == {"cols": 110, "rows": 76}
    assert len(store.list_entities("region")) >= 2


async def test_statuses_step_shows_what_the_checks_made(isolated_data_dir):
    store, settings = _world(isolated_data_dir)
    await _run(store, settings)
    while rv.current(store) != "statuses":
        rv.approve(store)
        await _run(store, settings)
    gen = store.get_meta("gen:statuses")
    gen["statuses"] = [{
        "name": "Saltrot", "word": "salt-rotten", "like": "poisoned", "flavor": "Brine eats the flesh.",
        "tags": ["poison"], "parts": [{"part": "hurt", "when": "end", "pct": 25, "n": 1}],
        "stacking": "add", "fades": {"how": "one", "when": "end"}, "linger": "none",
    }]  # fmt: skip
    v = rv.save(store, "statuses", gen)
    assert v["checks"]["kept"][0]["name"] == "Saltrot" and "end of its turn" in v["checks"]["kept"][0]["text"]
    rv.approve(store)
    await _run(store, settings)
    assert [d["id"] for d in store.get_world_meta("statuses")] == ["saltrot"]


async def test_statuses_step_is_skipped_when_off(isolated_data_dir):
    store, settings = _world(isolated_data_dir, invented_statuses=False)
    await _run(store, settings)
    assert "statuses" not in [s["key"] for s in rv.view(store)["steps"]]
