"""Quest markers: where a quest points on the map, from the DM, the giver, or the player."""

from app.play import quests as qst
from tests.test_play import game, quiet_turn  # noqa: F401  (the fixture)
from tests.test_quests import OFFER, _act, _start


def _offer(client, wid, dm, **extra):
    dm.turns.append(
        quiet_turn(
            "An old woman grips your sleeve.",
            new_people=[{"name": "Old Maren", "role": "bell-ringer", "description": "Bent, wet-eyed."}],
            quest_offer={**OFFER, **extra},
        )
    )
    return _act(client, wid)["quests"][0]


def test_dm_names_the_place(game):  # noqa: F811
    client, wid, pc, dm = game
    _start(client, wid, pc)
    poi = client.get(f"/api/worlds/{wid}/entities", params={"kind": "poi"}).json()[0]
    quest = _offer(client, wid, dm, where=poi["name"].upper())
    assert quest["marker"]["place_id"] == poi["id"] and quest["marker"]["source"] == "dm"
    assert quest["marker"]["hex"] == poi["data"]["hex"]
    marks = client.get(f"/api/worlds/{wid}/map").json()["quests"]
    assert [m["quest_id"] for m in marks] == [quest["id"]] and marks[0]["status"] == "offered"
    client.post(f"/api/worlds/{wid}/play/quests/{quest['id']}", json={"action": "accept"})
    _act(client, wid)
    assert f"at {poi['name']}" in dm.prompts[-1]


def test_falls_back_to_the_giver_and_regions_get_a_middle_hex(game):  # noqa: F811
    client, wid, pc, dm = game
    _start(client, wid, pc)
    quest = _offer(client, wid, dm, where="somewhere nobody has heard of")
    assert quest["marker"] is None or quest["marker"]["source"] == "giver"
    region = client.get(f"/api/worlds/{wid}/entities", params={"kind": "region"}).json()[0]
    r = client.post(f"/api/worlds/{wid}/play/quests/{quest['id']}/marker", json={"place_id": region["id"]})
    assert r.status_code == 200, r.text
    m = r.json()["quests"][0]["marker"]
    assert m["source"] == "player" and m["place"] == region["name"]
    cell = next(h for h in client.get(f"/api/worlds/{wid}/map").json()["hexes"] if [h["col"], h["row"]] == m["hex"])
    assert cell["region_id"] == region["id"]


def test_player_can_clear_and_closed_quests_drop_off(game):  # noqa: F811
    client, wid, pc, dm = game
    _start(client, wid, pc)
    town = client.get(f"/api/worlds/{wid}/entities", params={"kind": "settlement"}).json()[0]
    quest = _offer(client, wid, dm, where=town["name"])
    url = f"/api/worlds/{wid}/play/quests/{quest['id']}"
    assert client.post(url + "/marker", json={"place_id": "npc:nobody"}).status_code == 400
    state = client.post(url + "/marker", json={"place_id": None}).json()
    assert state["quests"][0]["marker"] is None
    assert client.get(f"/api/worlds/{wid}/map").json()["quests"] == []
    client.post(url + "/marker", json={"place_id": town["id"]})
    client.post(url, json={"action": "accept"})
    client.post(url, json={"action": "abandon"})
    assert client.get(f"/api/worlds/{wid}/map").json()["quests"] == []


def test_old_quests_point_at_their_giver(game):  # noqa: F811
    client, wid, pc, dm = game
    _start(client, wid, pc)
    quest = _offer(client, wid, dm)
    store = client.app.state.app.worlds.open(wid)
    old = [{k: v for k, v in q.items() if k != "marker"} for q in qst.all_quests(store)]
    store.set_meta("quests", old)
    marks = qst.markers(store)
    assert marks and marks[0]["source"] == "giver"  # Old Maren lives in the town where she was met
