import time

import pytest
from fastapi.testclient import TestClient

from app.rules.character import POINT_BUY_COST, check_scores, modifier


def test_modifiers():
    assert [modifier(s) for s in (1, 8, 9, 10, 11, 15, 20)] == [-5, -1, -1, 0, 0, 2, 5]


def test_score_methods():
    check_scores("standard_array", dict(zip("ABCDEF", [8, 10, 12, 13, 14, 15])))
    with pytest.raises(ValueError):
        check_scores("standard_array", dict(zip("ABCDEF", [15, 15, 13, 12, 10, 8])))
    check_scores("point_buy", dict(zip("ABCDEF", [15, 15, 15, 8, 8, 8])))  # 27 points
    with pytest.raises(ValueError, match="costs 28"):
        check_scores("point_buy", dict(zip("ABCDEF", [15, 15, 15, 9, 8, 8])))
    with pytest.raises(ValueError):
        check_scores("point_buy", dict(zip("ABCDEF", [16, 8, 8, 8, 8, 8])))
    check_scores("roll", dict(zip("ABCDEF", [3, 18, 9, 9, 12, 7])), rolled=[18, 12, 9, 9, 7, 3])
    with pytest.raises(ValueError):
        check_scores("roll", dict(zip("ABCDEF", [18, 18, 9, 9, 12, 7])), rolled=[18, 12, 9, 9, 7, 3])
    assert max(POINT_BUY_COST.values()) == 9


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setenv("TTRPG_FAKE_LLM", "1")
    from app.main import app

    with TestClient(app) as client:
        wid = client.post("/api/worlds", json={"prompt": "a world of rivers", "world_size": "small", "seed": 3}).json()["world_id"]
        for _ in range(200):
            if client.get(f"/api/worlds/{wid}").json()["status"] == "ready":
                break
            time.sleep(0.05)
        yield client, wid


def base_choices(opts, **kw):
    scores = dict(zip(opts["abilities"], opts["standard_array"]))
    return {
        "name": "Ysolde",
        "pronouns": "she/her",
        "race_id": opts["races"][0]["id"],
        "class_id": opts["classes"][0]["id"],
        "alignment": "neutral good",
        "method": "standard_array",
        "base_scores": scores,
        "skills": ["Perception", "Stealth", "History"],
        **kw,
    }


def test_create_character_computes_the_sheet(world):
    client, wid = world
    opts = client.get(f"/api/worlds/{wid}/character-options").json()
    assert opts["races"] and opts["classes"] and len(opts["alignments"]) == 9
    choice = base_choices(opts)
    resp = client.post(f"/api/worlds/{wid}/characters", json=choice)
    assert resp.status_code == 201, resp.text
    pc = resp.json()
    race, klass = opts["races"][0], opts["classes"][0]

    bonus = {a: 0 for a in opts["abilities"]}
    for b in race["data"]["ability_bonuses"]:
        bonus[b["ability"]] += b["bonus"]
    for a in opts["abilities"]:
        assert pc["abilities"][a]["score"] == choice["base_scores"][a] + bonus[a]
        assert pc["abilities"][a]["mod"] == modifier(pc["abilities"][a]["score"])
    con = pc["abilities"]["CON"]["mod"]
    assert pc["max_hp"] == max(1, klass["data"]["hit_die"] + con) * 4 == pc["hp"]  # the card HP scale
    assert pc["armor_class"] >= 10 + pc["abilities"]["DEX"]["mod"]  # more with starting armor
    assert pc["skills"]["Perception"] == pc["abilities"]["WIS"]["mod"] + 2
    assert pc["skills"]["Athletics"] == pc["abilities"]["STR"]["mod"]
    for a in klass["data"]["saving_throws"]:
        assert pc["saving_throws"][a] == pc["abilities"][a]["mod"] + 2
    assert pc["speed"] == race["data"]["speed"]
    assert pc["location"]["settlement_id"] == client.get(f"/api/worlds/{wid}").json()["start"]["settlement_id"]
    assert [c["id"] for c in client.get(f"/api/worlds/{wid}/characters").json()] == [pc["id"]]
    assert client.delete(f"/api/worlds/{wid}/characters/{pc['id']}").status_code == 204
    assert client.get(f"/api/worlds/{wid}/characters/{pc['id']}").status_code == 404


def test_rolled_scores_must_come_from_the_game(world):
    client, wid = world
    opts = client.get(f"/api/worlds/{wid}/character-options").json()
    roll = client.post(f"/api/worlds/{wid}/ability-rolls").json()
    values = [r["total"] for r in roll["rolls"]]
    assert all(3 <= v <= 18 for v in values) and all(len(r["kept"]) == 3 for r in roll["rolls"])

    scores = dict(zip(opts["abilities"], values))
    cheat = {**scores, "STR": 18, "DEX": 18}
    if sorted(cheat.values()) != sorted(values):
        bad = client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts, method="roll", roll_id=roll["roll_id"], base_scores=cheat))
        assert bad.status_code == 400
    assert client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts, method="roll", base_scores=scores)).status_code == 400

    ok = client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts, method="roll", roll_id=roll["roll_id"], base_scores=scores))
    assert ok.status_code == 201, ok.text
    # A roll can only be used once.
    again = client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts, method="roll", roll_id=roll["roll_id"], base_scores=scores))
    assert again.status_code == 400


def test_invalid_choices_are_rejected(world):
    client, wid = world
    opts = client.get(f"/api/worlds/{wid}/character-options").json()
    post = lambda **kw: client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts, **kw)).status_code  # noqa: E731
    assert post(race_id=opts["classes"][0]["id"]) == 400
    assert post(class_id="class:nope") == 400
    assert post(skills=["Perception", "Perception", "Stealth"]) == 422
    assert post(skills=["Perception", "Flying", "Stealth"]) == 422
    assert post(skills=["Perception"]) == 422
    assert post(alignment="chaotic stupid") == 422
    assert post(base_scores={"STR": 15}) == 422
    assert post(method="point_buy", base_scores=dict(zip(opts["abilities"], [15] * 6))) == 400


def test_backstory_draft(world):
    client, wid = world
    opts = client.get(f"/api/worlds/{wid}/character-options").json()
    draft = client.post(
        f"/api/worlds/{wid}/backstory",
        json={"name": "Ysolde", "race_id": opts["races"][0]["id"], "class_id": opts["classes"][0]["id"], "notes": "raised by river pirates"},
    ).json()
    assert draft["backstory"] and draft["appearance"] and draft["personality"]
    assert client.get(f"/api/worlds/{wid}/characters").json() == []
    assert client.post(f"/api/worlds/{wid}/backstory", json={"name": "x", "race_id": "race:nope", "class_id": "x"}).status_code == 400
