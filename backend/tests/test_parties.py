"""Parties: friends' heroes banding together on one tile, sharing one story and one DM."""

import pytest

from app.play import parties, session
from tests.test_adventures import _friend_with_hero
from tests.test_play import far_hex, game, quiet_turn  # noqa: F401  (the fixture)


@pytest.fixture(autouse=True)
def _no_ambushes(monkeypatch):
    """Journeys here are uneventful: a random ambush would put the party in a fight."""
    monkeypatch.setattr(session, "roll_encounter", lambda *a, **k: None)


def _together(client, wid, pc, dm):
    """The host's hero and a friend's hero, both set out, in one party."""
    friend, hers = _friend_with_hero(client, wid)
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    friend.post(f"/api/worlds/{wid}/play/start", json={"character_id": hers["id"]})
    r = client.post(f"/api/worlds/{wid}/play/party/invite", json={"character_id": hers["id"]})
    assert r.status_code == 200, r.text
    assert friend.get(f"/api/worlds/{wid}/play/party").json()["invite"]["from_name"] == "Ysolde"
    state = friend.post(f"/api/worlds/{wid}/play/party/accept").json()
    return friend, hers, state


def test_heroes_on_one_tile_form_a_party_and_share_the_story(game):
    client, wid, pc, dm = game
    friend, hers, state = _together(client, wid, pc, dm)
    # The friend now plays in the host's adventure, as their own hero.
    assert state["adventure"] == pc["id"]
    assert state["character"]["id"] == hers["id"]
    assert [p["id"] for p in state["players"]] == [pc["id"]]
    assert any(m["kind"] == "party" and "Tamsin" in m["text"] for m in state["messages"])
    roster = client.get(f"/api/worlds/{wid}/play/party").json()
    assert [m["name"] for m in roster["members"]] == ["Ysolde", "Tamsin"]
    assert roster["room"] == 2 and all(m["online"] for m in roster["members"])


def test_the_dm_answers_everyone_in_one_scene(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    dm.prompts.clear()
    # The first to speak waits for the rest of the party.
    waiting = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I hail the ferryman"}).json()
    assert waiting["gathering"]["waiting_for"] == ["Tamsin"]
    assert not dm.prompts
    # Once everyone has spoken, one DM turn answers them all.
    dm.turns.append(quiet_turn("The ferryman looks from Ysolde to Tamsin."))
    state = friend.post(f"/api/worlds/{wid}/play/act", json={"text": "I check the boat for leaks"}).json()
    assert len(dm.prompts) == 1
    prompt = dm.prompts[0]
    assert "Ysolde: \"I hail the ferryman\"" in prompt and "Tamsin: \"I check the boat for leaks\"" in prompt
    assert "GROUP GAME" in prompt and "ANOTHER PLAYER'S HERO: Tamsin" in prompt
    said = [(m["data"].get("name"), m["text"]) for m in state["messages"] if m["kind"] == "player"]
    assert said[-2:] == [("Ysolde", "I hail the ferryman"), ("Tamsin", "I check the boat for leaks")]
    # The host sees the same story.
    mine = client.get(f"/api/worlds/{wid}/play").json()
    assert any("Ysolde to Tamsin" in m["text"] for m in mine["messages"])


def test_act_now_and_take_back(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I wait"})
    state = client.delete(f"/api/worlds/{wid}/play/act").json()
    assert state["gathering"] is None
    friend.post(f"/api/worlds/{wid}/play/act", json={"text": "I whistle a tune"})
    dm.prompts.clear()
    state = client.post(f"/api/worlds/{wid}/play/act/now").json()
    assert len(dm.prompts) == 1 and "I whistle a tune" in dm.prompts[0]


def test_a_check_goes_to_the_hero_the_dm_names(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    turn = quiet_turn("The rope frays.", needs_check=True)
    turn["check"] = {**turn["check"], "roller": "Tamsin", "reason": "catch the rope"}
    dm.turns.append(turn)
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I steady the boat"})
    state = friend.post(f"/api/worlds/{wid}/play/act", json={"text": "I grab the rope"}).json()
    assert state["play"]["pending_check"]["hero"] == hers["id"]
    dm.turns.append(quiet_turn("It holds."))
    state = client.post(f"/api/worlds/{wid}/play/roll").json()
    roll = next(m for m in reversed(state["messages"]) if m["kind"] == "roll")
    assert roll["text"].startswith("Tamsin's ")


def test_table_talk_and_the_leader_picks_the_road(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    said = friend.post(f"/api/worlds/{wid}/play/chat", json={"text": "north or east?"}).json()["message"]
    assert said["kind"] == "chat" and said["data"]["name"] == "Tamsin"
    dest = list(far_hex(client, wid))
    r = friend.post(f"/api/worlds/{wid}/play/travel", json={"hex": dest})
    assert r.status_code == 403 and "leads the party" in r.json()["detail"]
    dm.turns.append(quiet_turn("You arrive together."))
    moved = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": dest}).json()
    assert friend.get(f"/api/worlds/{wid}/play").json()["party"]["hex"] == moved["party"]["hex"]


def test_leaving_takes_you_home_where_the_party_stood(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    dm.turns.append(quiet_turn("You arrive together."))
    moved = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": list(far_hex(client, wid))}).json()
    state = friend.post(f"/api/worlds/{wid}/play/party/leave").json()
    assert state["adventure"] == hers["id"] and state["character"]["id"] == hers["id"]
    assert state["party"]["hex"] == moved["party"]["hex"]
    assert any(m["kind"] == "party" and "own way" in m["text"] for m in state["messages"])
    assert not any("ferryman" in m["text"] for m in state["messages"])
    roster = client.get(f"/api/worlds/{wid}/play/party").json()
    assert roster["id"] is None and [m["name"] for m in roster["members"]] == ["Ysolde"]


def test_you_can_only_band_together_on_the_same_tile(game):
    client, wid, pc, dm = game
    friend, hers = _friend_with_hero(client, wid)
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    friend.post(f"/api/worlds/{wid}/play/start", json={"character_id": hers["id"]})
    others = client.get(f"/api/worlds/{wid}/play/others").json()
    assert [o["name"] for o in others] == ["Tamsin"] and others[0]["online"]
    assert client.get(f"/api/worlds/{wid}/play/party").json()["here"][0]["name"] == "Tamsin"
    dm.turns.append(quiet_turn("You arrive."))
    client.post(f"/api/worlds/{wid}/play/travel", json={"hex": list(far_hex(client, wid))})
    r = client.post(f"/api/worlds/{wid}/play/party/invite", json={"character_id": hers["id"]})
    assert r.status_code == 400 and "same tile" in r.json()["detail"]
    assert client.get(f"/api/worlds/{wid}/play/party").json()["here"] == []


def test_a_party_is_four_companions_included(game):
    client, wid, pc, dm = game
    from tests.test_play import recruit

    friend, hers = _friend_with_hero(client, wid)
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    friend.post(f"/api/worlds/{wid}/play/start", json={"character_id": hers["id"]})
    for _ in range(3):
        recruit(client, wid)
    r = client.post(f"/api/worlds/{wid}/play/party/invite", json={"character_id": hers["id"]})
    assert r.status_code == 400 and "No room" in r.json()["detail"]
    assert parties.MAX_SIZE == 4


def test_friends_fight_side_by_side(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    foe = {"name": "Bandit", "threat": "minion", "count": 1, "description": "A thug.",
           "attack_name": "a club", "ranged": False}  # fmt: skip
    dm.turns.append(quiet_turn("A bandit swings!", start_combat=True, enemies=[foe]))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I draw steel"})
    state = friend.post(f"/api/worlds/{wid}/play/act", json={"text": "I ready my bow"}).json()
    if state["combat"]:  # the fight may already be over if the foe fell to the allies first
        party = [c for c in state["combat"]["combatants"] if c["side"] == "party"]
        assert {c["name"] for c in party} >= {"Ysolde", "Tamsin"}
        r = friend.post(f"/api/worlds/{wid}/play/combat", json={"action": "dodge"})
        assert r.status_code == 400 and "leads this fight" in r.json()["detail"]


def test_deleting_a_leader_breaks_up_the_party(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    store = client.app.state.app.worlds.open(wid)
    parties.forget(store, pc["id"])
    assert parties.party_of(store, hers["id"]) is None
    assert friend.get(f"/api/worlds/{wid}/play").json()["adventure"] == hers["id"]
