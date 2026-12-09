import time

from fastapi.testclient import TestClient


def test_generate_world_over_http(monkeypatch):
    monkeypatch.setenv("TTRPG_FAKE_LLM", "1")
    from app.main import app

    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        assert client.get("/api/llm/status").json()["mode"] == "fake"

        resp = client.post("/api/worlds", json={"prompt": "frozen kingdoms at war", "world_size": "small", "seed": 2})
        assert resp.status_code == 202
        world_id, job_id = resp.json()["world_id"], resp.json()["job_id"]

        for _ in range(100):
            job = client.get(f"/api/jobs/{job_id}").json()
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.05)
        assert job["status"] == "done", job
        assert all(s["status"] == "done" for s in job["steps"])

        world = client.get(f"/api/worlds/{world_id}").json()
        assert world["status"] == "ready" and world["overview"]["name"]
        assert [w["id"] for w in client.get("/api/worlds").json()] == [world_id]

        world_map = client.get(f"/api/worlds/{world_id}/map").json()
        assert len(world_map["hexes"]) == world_map["size"]["cols"] * world_map["size"]["rows"]
        assert world_map["features"] and world_map["regions"]

        lore = client.get(f"/api/worlds/{world_id}/lore").json()
        assert lore and client.get(f"/api/worlds/{world_id}/lore/{lore[0]['id']}").status_code == 200
        assert client.get(f"/api/worlds/{world_id}/entities?kind=npc").json()
        assert client.get(f"/api/worlds/{world_id}/entities?kind=bogus").status_code == 400

        assert client.post(f"/api/worlds/{world_id}/resume").status_code == 409
        assert client.delete(f"/api/worlds/{world_id}").status_code == 204
        assert client.get(f"/api/worlds/{world_id}").status_code == 404
        assert client.get("/api/worlds/..%2Fetc").status_code == 404


def test_settings_round_trip():
    from app.main import app

    with TestClient(app) as client:
        settings = client.get("/api/settings").json()
        assert settings["llm"]["worldgen"]["model"] == "google/gemma-4-26b-a4b"
        settings["llm"]["dm"]["model"] = "google/gemma-4-12b-it"
        settings["llm"]["fake"] = True
        assert client.put("/api/settings", json=settings).status_code == 200
        assert client.get("/api/settings").json()["llm"]["dm"]["model"] == "google/gemma-4-12b-it"


def test_map_has_party_and_fog(monkeypatch):
    monkeypatch.setenv("TTRPG_FAKE_LLM", "1")
    from app.main import app

    with TestClient(app) as client:
        world_id = client.post("/api/worlds", json={"prompt": "islands of glass", "world_size": "small", "seed": 4}).json()["world_id"]
        for _ in range(100):
            if client.get(f"/api/worlds/{world_id}").json()["status"] == "ready":
                break
            time.sleep(0.05)
        world = client.get(f"/api/worlds/{world_id}").json()
        assert world["job_id"] is None
        m = client.get(f"/api/worlds/{world_id}/map").json()
        assert m["party"]["hex"] == world["start"]["hex"]
        revealed = {tuple(h) for h in m["revealed"]}
        assert tuple(m["party"]["hex"]) in revealed
        assert 0 < len(revealed) < len(m["hexes"])


def test_index_serves_ui_or_explains_how_to_build_it():
    from app.main import UI_DIR, app

    with TestClient(app) as client:
        resp = client.get("/")
        if (UI_DIR / "index.html").exists():
            assert resp.status_code == 200 and '<div id="root">' in resp.text
            # The page is always re-checked, so an update's new scripts load without a hard refresh.
            assert resp.headers["cache-control"] == "no-cache"
        else:
            assert resp.status_code == 503 and "npm run build" in resp.text
