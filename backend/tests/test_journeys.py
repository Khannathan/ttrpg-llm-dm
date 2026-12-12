"""Travel in real time: a day on the road takes 20 real seconds, the party's marker moves
along the path, nothing else can be done on the road, and the journey ends on arrival."""

from app.play.hubs import travel as session_travel
from tests.conftest import as_hero
from tests.test_play import far_hex, game  # noqa: F401  (fixture)


def _no_trouble(monkeypatch):
    monkeypatch.setattr(session_travel, "roll_encounter", lambda *a, **k: None)


def test_a_journey_takes_real_seconds_and_blocks_other_actions(game, monkeypatch):
    client, wid, pc, dm = game
    monkeypatch.setenv("TTRPG_TRAVEL_SECS", "20")
    _no_trouble(monkeypatch)
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    here = client.get(f"/api/worlds/{wid}/map").json()["party"]["hex"]
    dest = list(far_hex(client, wid))
    state = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": dest}).json()
    j = state["journey"]
    assert j and j["dest"] == dest and j["path"][0] == here and j["left"] > 0
    assert j["left"] <= 20 * j["days"] + 1
    assert state["party"]["hex"] == here  # not there yet
    assert client.get(f"/api/worlds/{wid}/map").json()["journey"]["dest"] == dest
    r = client.post(f"/api/worlds/{wid}/play/short-rest")
    assert r.status_code == 400 and "on the road" in r.json()["detail"]
    r = client.post(f"/api/worlds/{wid}/play/travel/arrive")
    assert r.status_code == 400 and "Still on the road" in r.json()["detail"]
    # Time passes.
    store = client.app.state.app.worlds.open(wid)
    as_hero(pc["id"])
    play = store.get_meta("play")
    play["journey"]["started"] -= 1000
    play["journey"]["arrive_at"] -= 1000
    store.set_meta("play", play)
    mid = client.get(f"/api/worlds/{wid}/play").json()["journey"]
    assert mid["progress"] == 1 and mid["hex"] == dest and mid["left"] == 0
    state = client.post(f"/api/worlds/{wid}/play/travel/arrive").json()
    assert state["journey"] is None and state["party"]["hex"] == dest
    assert client.post(f"/api/worlds/{wid}/play/travel/arrive").status_code == 400  # already there


def test_with_no_travel_time_the_party_arrives_at_once(game, monkeypatch):
    client, wid, pc, dm = game
    _no_trouble(monkeypatch)
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    dest = list(far_hex(client, wid))
    state = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": dest}).json()
    assert state["journey"] is None and state["party"]["hex"] == dest


def test_pass_time_is_only_for_one_player_worlds(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = client.app.state.app.worlds.open(wid)
    as_hero(pc["id"])
    hero = store.get_character(pc["id"])
    town = next(t for t in store.list_entities("settlement") if t["data"].get("hex"))
    store.set_meta("party", {"hex": town["data"]["hex"]})
    hero["gold"] = 100
    keep = {k: v for k, v in hero.items() if k not in ("id", "owner", "name", "created_at")}
    store.put_character(hero["name"], keep, owner="player", character_id=hero["id"])
    store.put_character("Friend", {**keep, "account_id": "someone-else"}, owner="player")
    r = client.post(f"/api/worlds/{wid}/play/pass-time", json={"days": 2})
    assert r.status_code == 400 and "Other players" in r.json()["detail"]
