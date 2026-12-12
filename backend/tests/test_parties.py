"""Parties: friends' heroes banding together on one tile, sharing one story and one DM."""


import pytest

from app.play.hubs import travel as session_travel
from app.play import parties, session
from tests.test_adventures import _friend_with_hero
from tests.test_play import far_hex, game, quiet_turn  # noqa: F401  (the fixture)


@pytest.fixture(autouse=True)
def _no_ambushes(monkeypatch):
    """Journeys here are uneventful: a random ambush would put the party in a fight."""
    monkeypatch.setattr(session_travel, "roll_encounter", lambda *a, **k: None)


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
    from tests.test_play import play_out_challenge

    state = play_out_challenge(client, wid)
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


FOE = {"name": "Bandit", "threat": "standard", "count": 2, "description": "A thug.",
       "attack_name": "a club", "ranged": False}  # fmt: skip


def _sturdy(client, wid, *heroes):
    """Give heroes enough HP that the fight can't end before they act: two 7 HP level 1
    heroes can both drop to two lucky bandit swings before their first turn."""
    store = client.app.state.app.worlds.open(wid)
    for h in heroes:
        sheet = store.get_character(h["id"])
        sheet["hp"] = sheet["max_hp"] = 400
        keep = {k: v for k, v in sheet.items() if k not in ("id", "owner", "name", "created_at")}
        store.put_character(sheet["name"], keep, owner=sheet["owner"], character_id=sheet["id"])


def _fight(client, friend, wid, dm):
    dm.turns.append(quiet_turn("Bandits swing!", start_combat=True, enemies=[FOE]))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I draw steel"})
    return friend.post(f"/api/worlds/{wid}/play/act", json={"text": "I ready my bow"}).json()


def _phase(c, wid):
    """One player's part of a round: play what they can, then end their turn."""
    state = c.get(f"/api/worlds/{wid}/play").json()
    for _ in range(10):
        if not state["combat"]:
            return state
        me = next((f for f in state["combat"]["fighters"] if f["id"] == state["combat"]["me"]), None)
        card = next((x for x in (me or {}).get("hand", []) if x["playable"]), None) if me and me["actions"] else None
        if not card:
            break
        body = {"move": "play", "uid": card["uid"]}
        if card["target"] in ("foe", "row", "ally"):
            body["target_id"] = card["targets"][0] if card["targets"] else None
        r = c.post(f"/api/worlds/{wid}/play/cards", json=body)
        if r.status_code != 200:
            break
        state = r.json()
    r = c.post(f"/api/worlds/{wid}/play/cards", json={"move": "end"})
    return r.json() if r.status_code == 200 else c.get(f"/api/worlds/{wid}/play").json()


def _rounds(client, friend, wid, state, limit=40):
    """Both players play rounds until the fight is over (or ``limit`` rounds pass)."""
    for _ in range(limit):
        if not state["combat"]:
            break
        _phase(client, wid)
        state = _phase(friend, wid)
    return state


def test_gold_is_split_and_each_hero_finds_their_own_loot(game, monkeypatch):
    from app.play.hubs import fights as ses  # where the fight code looks it up
    from app.rules import items as itm

    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    monkeypatch.setattr(
        ses, "ordinary_loot", lambda dice, fight, level=1, hero_id="", chance=1.0: [itm.make_item("dagger", "Notched dagger", level=level)]
    )
    _sturdy(client, wid, pc, hers)  # so the party wins
    gold = {h["id"]: client.get(f"/api/worlds/{wid}/characters/{h['id']}").json()["gold"] for h in (pc, hers)}
    state = _rounds(client, friend, wid, _fight(client, friend, wid, dm))
    takes = [m for m in state["messages"] if m["kind"] == "loot" and "Notched dagger" in m["text"]]
    assert not state["play"].get("loot")  # nothing to need or pass: personal loot
    after = {h["id"]: client.get(f"/api/worlds/{wid}/characters/{h['id']}").json()["gold"] for h in (pc, hers)}
    mine, theirs = after[pc["id"]] - gold[pc["id"]], after[hers["id"]] - gold[hers["id"]]
    assert min(mine, theirs) > 0 and abs(mine - theirs) <= 1  # an odd coin goes to one of them
    assert any(m["text"].startswith("Tamsin takes Notched dagger") for m in takes)
    for h in (pc, hers):  # each hero has their own
        assert any(i["name"] == "Notched dagger" for i in client.get(f"/api/worlds/{wid}/characters/{h['id']}").json()["inventory"])


def test_with_friends_the_dm_sums_up_each_round(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    _sturdy(client, wid, pc, hers)
    state = _fight(client, friend, wid, dm)
    start_round = state["combat"]["round"] if state["combat"] else 1
    if state["combat"]:
        client.post(f"/api/worlds/{wid}/play/cards", json={"move": "end"})
        state = friend.post(f"/api/worlds/{wid}/play/cards", json={"move": "end"}).json()
    if state["combat"]:
        assert any(m["kind"] == "dm" and m["data"].get("round") == start_round for m in state["messages"])


def test_deleting_a_leader_breaks_up_the_party(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    store = client.app.state.app.worlds.open(wid)
    parties.forget(store, pc["id"])
    assert parties.party_of(store, hers["id"]) is None
    assert friend.get(f"/api/worlds/{wid}/play").json()["adventure"] == hers["id"]
