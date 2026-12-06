import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setenv("TTRPG_FAKE_LLM", "1")
    from app.main import app

    with TestClient(app) as client:
        world_id = client.post("/api/worlds", json={"prompt": "a sky of islands", "world_size": "small", "seed": 9}).json()["world_id"]
        for _ in range(200):
            if client.get(f"/api/worlds/{world_id}").json()["status"] == "ready":
                break
            time.sleep(0.05)
        yield client, world_id


def test_player_can_write_edit_undo_and_delete_an_entry(world):
    client, wid = world
    resp = client.post(f"/api/worlds/{wid}/lore", json={"title": "The Glass Bell", "category": "legend", "body": "It rings at dusk."})
    assert resp.status_code == 201
    entry = resp.json()
    assert entry["source"] == "player" and entry["revisions"] == 0
    assert any(e["id"] == entry["id"] for e in client.get(f"/api/worlds/{wid}/lore").json())

    edited = client.patch(f"/api/worlds/{wid}/lore/{entry['id']}", json={"body": "It rings at dawn."}).json()
    assert edited["body"] == "It rings at dawn." and edited["revisions"] == 1
    history = client.get(f"/api/worlds/{wid}/lore/{entry['id']}/revisions").json()
    assert [h["body"] for h in history] == ["It rings at dusk."]

    restored = client.post(f"/api/worlds/{wid}/lore/{entry['id']}/restore", json={"revision_id": history[0]["id"]}).json()
    assert restored["body"] == "It rings at dusk." and restored["revisions"] == 2

    assert client.delete(f"/api/worlds/{wid}/lore/{entry['id']}").status_code == 204
    assert client.get(f"/api/worlds/{wid}/lore/{entry['id']}").status_code == 404


def test_generated_entries_can_be_edited_but_not_deleted(world):
    client, wid = world
    race = client.get(f"/api/worlds/{wid}/lore?category=race").json()[0]
    assert client.delete(f"/api/worlds/{wid}/lore/{race['id']}").status_code == 409
    edited = client.patch(f"/api/worlds/{wid}/lore/{race['id']}", json={"title": "Renamed people"}).json()
    assert edited["title"] == "Renamed people" and edited["source"] == "generated"
    unchanged = client.patch(f"/api/worlds/{wid}/lore/{race['id']}", json={"title": "Renamed people"}).json()
    assert unchanged["revisions"] == 1


def test_ai_drafts_are_not_saved_until_accepted(world):
    client, wid = world
    before = len(client.get(f"/api/worlds/{wid}/lore").json())
    region = client.get(f"/api/worlds/{wid}/lore?category=region").json()[0]

    draft = client.post(f"/api/worlds/{wid}/lore/{region['id']}/expand", json={"instruction": "Add its weather."}).json()
    assert draft["title"] and draft["body"]
    assert client.get(f"/api/worlds/{wid}/lore/{region['id']}").json()["body"] == region["body"]

    accepted = client.patch(f"/api/worlds/{wid}/lore/{region['id']}", json={"body": draft["body"], "from_ai": True}).json()
    assert accepted["source"] == "expanded" and accepted["body"] == draft["body"].strip()

    new = client.post(f"/api/worlds/{wid}/lore/draft", json={"request": "a smugglers' guild in the capital", "category": "faction"}).json()
    assert new["title"] and new["body"]
    assert len(client.get(f"/api/worlds/{wid}/lore").json()) == before
    saved = client.post(f"/api/worlds/{wid}/lore", json={**new, "category": "faction", "from_ai": True}).json()
    assert saved["source"] == "expanded"


def test_bad_requests_are_rejected(world):
    client, wid = world
    assert client.post(f"/api/worlds/{wid}/lore", json={"title": "", "body": "x"}).status_code == 422
    assert client.post(f"/api/worlds/{wid}/lore", json={"title": "x", "body": "x", "category": "nonsense"}).status_code == 422
    assert client.patch(f"/api/worlds/{wid}/lore/lore:nope", json={"body": "x"}).status_code == 404
    assert client.get("/api/lore/categories").json()[-1] == "player"


async def test_related_entries_are_given_to_the_model(isolated_data_dir):
    from app.llm.fake import FakeLLMService
    from app.lore.writer import expand_entry, related_entries
    from app.storage.world_store import WorldRegistry

    _, store = WorldRegistry(isolated_data_dir / "worlds").create("t")
    store.set_meta("overview", {"name": "Vael", "tagline": "t", "premise": "p"})
    a = store.add_lore("Saltmere", "settlement", "A port ruled by the Tide Court.")
    store.add_lore("Tide Court", "faction", "Pirate judges.")
    store.add_lore("Unrelated", "faction", "Nothing to do with it.")
    assert [e["title"] for e in related_entries(store, "A port ruled by the Tide Court.", exclude=a)] == ["Tide Court"]

    seen = {}

    class Spy(FakeLLMService):
        async def generate_json(self, role, schema, messages, *, temperature=None):
            seen["role"], seen["prompt"] = role, messages[-1]["content"]
            return await super().generate_json(role, schema, messages)

    await expand_entry(Spy(), store, a, "more")
    assert seen["role"] == "dm"
    assert "Pirate judges." in seen["prompt"] and "Nothing to do with it." not in seen["prompt"]
