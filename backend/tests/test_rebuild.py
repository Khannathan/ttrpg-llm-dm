"""Rebuilding a world, keeping the parts the player picks (app/worldgen/rebuild.py)."""

import time

from fastapi.testclient import TestClient

from app.editor import edit as ed
from app.llm.fake import FakeLLMService
from app.storage.world_store import WorldRegistry
from app.worldgen import rebuild as rb
from app.worldgen import review as rv
from app.worldgen.batches import norm
from app.worldgen.pipeline import WorldGenerator
from app.worldgen.settings import WorldSettings


def _settings(**kw):
    return WorldSettings(prompt="a drowned empire ruled by pirate queens", world_size="small", seed=3, **kw)


async def _made(data_dir, **kw):
    registry = WorldRegistry(data_dir / "worlds")
    _, store = registry.create("old")
    await WorldGenerator(FakeLLMService(seed=4), store, _settings(**kw)).run()
    assert store.get_meta("status") == "ready"
    return registry, store


async def _rebuild(registry, old, choices, settings=None, llm_seed=9):
    _, new = registry.create("new")
    settings = settings or WorldSettings.model_validate(old.get_meta("settings"))
    notes = rb.seed_world(old, new, settings, choices)
    await WorldGenerator(FakeLLMService(seed=llm_seed), new, settings).run()
    return new, notes


def _names(store, key):
    data = store.get_meta(f"gen:{key}")
    return [x["name"] for x in data[key if key != "npcs:0" else "npcs"]]


async def test_keep_everything_gives_the_same_world_fresh(isolated_data_dir):
    registry, old = await _made(isolated_data_dir)
    keep = {p.key: rb.Choice("keep") for p in rb.PARTS}
    new, notes = await _rebuild(registry, old, keep)
    assert notes == []
    assert new.get_meta("status") == "ready"
    for key in ("races", "classes", "regions", "factions", "settlements", "points"):
        assert _names(new, key) == _names(old, key)
    assert sorted(e["name"] for e in new.list_entities("region")) == sorted(e["name"] for e in old.list_entities("region"))
    # A fresh start: no heroes, no story, no days passed.
    assert new.list_characters() == [] and new.list_messages() == []
    assert new.get_meta("rebuilt_from")["name"] == old.get_meta("overview")["name"]


async def test_picked_entries_stay_and_the_rest_are_made_again(isolated_data_dir):
    registry, old = await _made(isolated_data_dir)
    races = _names(old, "races")
    regions = old.get_meta("gen:regions")["regions"]
    choices = {
        "overview": rb.Choice("keep"),
        "races": rb.Choice("pick", [0]),
        "regions": rb.Choice("pick", [1]),
        "settlements": rb.Choice("keep"),
        "factions": rb.Choice("remake", instructions="sea-faring guilds"),
    }
    new, _ = await _rebuild(registry, old, choices)
    assert new.get_meta("status") == "ready"
    new_races = _names(new, "races")
    assert new_races[0] == races[0] and len(new_races) == len(races)
    new_regions = new.get_meta("gen:regions")["regions"]
    # The kept region keeps its place in the list, so its spot on the map.
    assert new_regions[1]["name"] == regions[1]["name"] and len(new_regions) == len(regions)
    # Kept towns in regions made again now stand in the region that took their spot.
    region_names = {norm(r["name"]) for r in new_regions}
    old_names = {norm(r["name"]) for r in regions}
    for town in new.get_meta("gen:settlements")["settlements"]:
        assert norm(town["region"]) in region_names or norm(town["region"]) not in old_names
    gone = regions[0]["name"]  # made again: whatever named it now names region 0's successor
    assert not any(norm(t["region"]) == norm(gone) for t in new.get_meta("gen:settlements")["settlements"])
    assert new.get_meta("guide:factions") == "sea-faring guilds"
    for t in new.list_entities("settlement"):
        assert new.get_entity(t["data"]["region_id"])["kind"] == "region"


async def test_editor_changes_come_along_and_play_changes_do_not(isolated_data_dir):
    registry, old = await _made(isolated_data_dir)
    region = old.list_entities("region")[0]
    old_name = region["name"]
    ed.update(old, region["id"], {"name": "The Sunken Reach", "description": "Drowned bells ring at low tide."})
    town = next(t for t in old.list_entities("settlement") if t["data"]["region_id"] == region["id"])
    # The living world razes a town: that's play, not building.
    old.put_entity("settlement", town["name"], {**town["data"], "status": "ruined", "description": "Ashes."}, town["id"])

    have = rb.drafts(old)
    names = [r["name"] for r in have["regions"]["regions"]]
    assert "The Sunken Reach" in names and old_name not in names
    reach = next(r for r in have["regions"]["regions"] if r["name"] == "The Sunken Reach")
    assert reach["description"] == "Drowned bells ring at low tide."
    mine = next(t for t in have["settlements"]["settlements"] if t["name"] == town["name"])
    assert mine["region"] == "The Sunken Reach" and mine["description"] != "Ashes."

    new, _ = await _rebuild(registry, old, {k: rb.Choice("keep") for k in ("overview", "races", "classes", "regions", "settlements")})
    t = next(x for x in new.list_entities("settlement") if x["name"] == town["name"])
    assert new.get_entity(t["data"]["region_id"])["name"] == "The Sunken Reach"
    assert t["data"].get("status") != "ruined"


async def test_keeps_that_cannot_stand_are_made_again(isolated_data_dir):
    registry, old = await _made(isolated_data_dir)
    have = rb.drafts(old)
    settings = WorldSettings.model_validate(old.get_meta("settings"))
    choices, notes = rb.settle_choices(
        have, {"grind": rb.Choice("keep"), "regions": rb.Choice("remake"), "opening": rb.Choice("keep")}, settings, settings
    )
    assert choices["grind"].mode == "remake" and choices["opening"].mode == "remake"
    assert any("Grind spots" in n for n in notes) and any("starting town" in n for n in notes)
    # Picking every entry is keeping the whole list.
    n = len(have["races"]["races"])
    choices, _ = rb.settle_choices(have, {"races": rb.Choice("pick", list(range(n)))}, settings, settings)
    assert choices["races"].mode == "keep"


async def test_more_of_a_kept_list_tops_it_up(isolated_data_dir):
    registry, old = await _made(isolated_data_dir)
    races = _names(old, "races")
    settings = WorldSettings.model_validate({**old.get_meta("settings"), "race_count": len(races) + 2})
    new, _ = await _rebuild(registry, old, {"overview": rb.Choice("keep"), "races": rb.Choice("keep")}, settings)
    got = _names(new, "races")
    assert got[: len(races)] == races and len(got) == len(races) + 2


async def test_starting_townsfolk_can_be_picked(isolated_data_dir):
    registry, old = await _made(isolated_data_dir)
    people = _names(old, "npcs:0")
    keep = {k: rb.Choice("keep") for k in ("overview", "races", "regions", "factions", "settlements", "opening")}
    keep["npcs:0"] = rb.Choice("pick", [0])
    new, _ = await _rebuild(registry, old, keep)
    got = _names(new, "npcs:0")
    assert got[0] == people[0] and len(got) >= 2 and len(set(got)) == len(got)
    assert people[0] in {e["name"] for e in new.list_entities("npc")}


async def test_review_skips_steps_kept_whole(isolated_data_dir):
    registry, old = await _made(isolated_data_dir)
    settings = WorldSettings.model_validate({**old.get_meta("settings"), "review_steps": True})
    _, new = registry.create("new")
    rb.seed_world(old, new, settings, {"overview": rb.Choice("keep"), "races": rb.Choice("keep"), "classes": rb.Choice("pick", [0])})
    await WorldGenerator(FakeLLMService(seed=9), new, settings).run()
    assert rv.current(new) == "classes"


def test_rebuild_over_http(monkeypatch):
    monkeypatch.setenv("TTRPG_FAKE_LLM", "1")
    from app.main import app

    def wait(client, job_id):
        for _ in range(400):
            job = client.get(f"/api/jobs/{job_id}").json()
            if job["status"] in ("done", "failed"):
                return job
            time.sleep(0.02)
        raise AssertionError("job never finished")

    with TestClient(app) as client:
        resp = client.post("/api/worlds", json={"prompt": "frozen kingdoms at war", "world_size": "small", "seed": 2})
        world_id, job_id = resp.json()["world_id"], resp.json()["job_id"]
        assert wait(client, job_id)["status"] == "done"
        opts = client.get(f"/api/worlds/{world_id}/rebuild").json()
        races = next(p for p in opts["parts"] if p["key"] == "races")
        assert races["pickable"] and races["entries"][0]["name"]
        assert next(p for p in opts["parts"] if p["key"] == "grind")["needs"]
        body = {"settings": opts["settings"], "parts": {"overview": {"mode": "keep"}, "races": {"mode": "pick", "keep": [0]}}}
        resp = client.post(f"/api/worlds/{world_id}/rebuild", json=body)
        assert resp.status_code == 202, resp.text
        new_id = resp.json()["world_id"]
        assert new_id != world_id
        assert wait(client, resp.json()["job_id"])["status"] == "done"
        assert client.get(f"/api/worlds/{new_id}").json()["status"] == "ready"
        listed = {w["id"]: w["name"] for w in client.get("/api/worlds").json()}
        assert listed[new_id].endswith("(rebuilt)") and not listed[world_id].endswith("(rebuilt)")
        bad = client.post(f"/api/worlds/{world_id}/rebuild", json={**body, "parts": {"nope": {"mode": "keep"}}})
        assert bad.status_code == 422
