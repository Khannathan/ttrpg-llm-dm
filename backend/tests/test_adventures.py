"""Each hero has their own adventure in a shared world."""

from fastapi.testclient import TestClient

from app.play import adventures
from app.storage.world_store import ADVENTURE
from tests.test_play import far_hex, game, quiet_turn  # noqa: F401  (the fixture)

FRIEND = ("100.101.102.103", 50000)


def _friend_with_hero(client, wid, name="Mira"):
    code = client.post(f"/api/worlds/{wid}/invites").json()["code"]
    friend = TestClient(client.app, client=FRIEND)
    assert friend.post("/api/auth/join", json={"code": code, "name": name, "password": "hunter22"}).status_code == 200
    hero = _hero(friend, wid, "Tamsin")
    return friend, hero


def _hero(client, wid, name):
    opts = client.get(f"/api/worlds/{wid}/character-options").json()
    r = client.post(
        f"/api/worlds/{wid}/characters",
        json={
            "name": name,
            "race_id": opts["races"][0]["id"],
            "class_id": opts["classes"][0]["id"],
            "alignment": "neutral good",
            "method": "standard_array",
            "base_scores": dict(zip(opts["abilities"], opts["standard_array"])),
            "skills": ["Perception", "Stealth", "History"],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_two_players_have_their_own_stories(game):
    client, wid, pc, dm = game
    friend, hers = _friend_with_hero(client, wid)
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    dm.turns.append(quiet_turn("The ferryman nods to Ysolde."))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I greet the ferryman"})

    # The friend hasn't set out yet: no adventure, and none of the host's story.
    assert friend.get(f"/api/worlds/{wid}/play").json()["active"] is False
    state = friend.post(f"/api/worlds/{wid}/play/start", json={"character_id": hers["id"]}).json()
    assert state["character"]["id"] == hers["id"]
    assert not any("ferryman" in m["text"] for m in state["messages"])

    # The host's story is still theirs.
    mine = client.get(f"/api/worlds/{wid}/play").json()
    assert mine["character"]["id"] == pc["id"]
    assert any("ferryman" in m["text"] for m in mine["messages"])

    # Moving one party doesn't move the other, and each sees their own fog.
    start = mine["party"]["hex"]
    dm.turns.append(quiet_turn("You arrive."))
    moved = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": list(far_hex(client, wid))}).json()
    assert moved["party"]["hex"] != start
    assert friend.get(f"/api/worlds/{wid}/play").json()["party"]["hex"] == start
    assert len(client.get(f"/api/worlds/{wid}/map").json()["revealed"]) > len(
        friend.get(f"/api/worlds/{wid}/map").json()["revealed"]
    )


def test_the_clock_is_the_worlds(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    # Alone in the world, the host may skip time.
    assert client.post(f"/api/worlds/{wid}/play/pass-time", json={"days": 3}).json()["clock"]["day"] == 4
    friend, hers = _friend_with_hero(client, wid)
    # A new hero setting out doesn't wind the world back to day 1.
    state = friend.post(f"/api/worlds/{wid}/play/start", json={"character_id": hers["id"]}).json()
    assert state["clock"]["day"] == 4
    # With someone else here, nobody can skip the clock they share.
    r = client.post(f"/api/worlds/{wid}/play/pass-time", json={"days": 2})
    assert r.status_code == 400 and "real time" in r.json()["detail"]


def test_standing_is_per_hero(game):
    client, wid, pc, dm = game
    friend, hers = _friend_with_hero(client, wid)
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    friend.post(f"/api/worlds/{wid}/play/start", json={"character_id": hers["id"]})
    store = client.app.state.app.worlds.open(wid)
    town = store.get_meta("start")["settlement_id"]
    ADVENTURE.set(pc["id"])
    store.set_meta("reputation", {town: {"affinity": -70, "notoriety": 20}})
    ADVENTURE.set(hers["id"])
    assert store.get_meta("reputation") is None


def test_players_cant_take_up_each_others_heroes(game):
    client, wid, pc, dm = game
    friend, hers = _friend_with_hero(client, wid)
    assert friend.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]}).status_code == 403
    assert friend.post(f"/api/worlds/{wid}/play/switch", json={"character_id": pc["id"]}).status_code == 403
    # Not even the host plays a friend's hero: it's their story.
    assert client.post(f"/api/worlds/{wid}/play/start", json={"character_id": hers["id"]}).status_code == 403


def test_switching_heroes_picks_up_where_they_left_off(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    dm.turns.append(quiet_turn("The heron watches Ysolde."))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I watch the heron"})
    second = _hero(client, wid, "Corvin")
    state = client.post(f"/api/worlds/{wid}/play/start", json={"character_id": second["id"]}).json()
    assert state["character"]["id"] == second["id"]
    assert not any("heron" in m["text"] for m in state["messages"])
    listed = {c["name"]: c for c in client.get(f"/api/worlds/{wid}/characters").json()}
    assert listed["Ysolde"]["adventure"] and listed["Corvin"]["adventure"]
    back = client.post(f"/api/worlds/{wid}/play/switch", json={"character_id": pc["id"]}).json()
    assert back["character"]["id"] == pc["id"]
    assert any("heron" in m["text"] for m in back["messages"])
    # Starting a hero whose story is under way, without restart, is refused as before.
    assert client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]}).status_code == 400


def test_deleting_a_hero_ends_their_story(game):
    client, wid, pc, dm = game
    second = _hero(client, wid, "Corvin")
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": second["id"]})
    assert client.delete(f"/api/worlds/{wid}/characters/{second['id']}").status_code == 204
    assert client.get(f"/api/worlds/{wid}/play").json()["active"] is False
    store = client.app.state.app.worlds.open(wid)
    ADVENTURE.set(second["id"])
    assert store.get_meta("play") is None and store.list_messages() == []


def test_an_older_world_keeps_its_story(game):
    """Before this change a world had one adventure; it becomes its hero's own."""
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = client.app.state.app.worlds.open(wid)
    ADVENTURE.set(pc["id"])
    play, quests, party = store.get_meta("play"), store.get_meta("quests"), store.get_meta("party")
    told = store.list_messages()
    # Make it look like an old world: everything unscoped, no record of the split.
    store.forget_adventure(pc["id"])
    ADVENTURE.set("")
    store.set_world_meta("play", play)
    store.set_world_meta("quests", quests)
    store.set_world_meta("party", {"hex": [0, 0]})
    store.set_world_meta("active_heroes", {})
    store.set_world_meta(adventures.MIGRATED, False)
    for m in told:
        store.add_message(m["kind"], m["text"], m["data"], m["turn"])

    state = client.get(f"/api/worlds/{wid}/play").json()
    assert state["active"] and state["character"]["id"] == pc["id"]
    assert [m["text"] for m in state["messages"]] == [m["text"] for m in told]
    assert state["party"]["hex"] == [0, 0]  # where the old adventure had got to
    # The world's own start is fresh again for the next hero.
    assert store.get_world_meta("party")["hex"] == store.get_world_meta("start")["hex"]
    assert store.get_world_meta("play") is None
    assert party  # (the original was there)
