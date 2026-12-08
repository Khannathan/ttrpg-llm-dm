"""Parties: friends' heroes banding together on one tile, sharing one story and one DM."""

import random

import pytest

from app.play import parties, session
from app.rules.dice import Dice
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


def _who(state):
    fight = state["combat"]
    return next(c for c in fight["combatants"] if c["id"] == fight["current"])


def test_each_player_takes_their_own_turns(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    _sturdy(client, wid, pc, hers)
    state = _fight(client, friend, wid, dm)
    heroes = [c for c in state["combat"]["combatants"] if c["side"] == "party" and c["controlled"] == "player"]
    assert {c["character_id"] for c in heroes} == {pc["id"], hers["id"]}
    for _ in range(12):
        if not state["combat"]:
            break
        current = _who(state)
        mine, theirs = (client, friend) if current["character_id"] == pc["id"] else (friend, client)
        r = theirs.post(f"/api/worlds/{wid}/play/combat", json={"action": "dodge"})
        assert r.status_code == 400 and f"{current['name']}'s turn" in r.json()["detail"]
        state = mine.post(f"/api/worlds/{wid}/play/combat", json={"action": "attack"}).json()
    # Each hero's sheet carries its own wounds.
    for hero in (pc, hers):
        sheet = client.get(f"/api/worlds/{wid}/characters/{hero['id']}").json()
        assert sheet["hp"] <= sheet["max_hp"]


def test_a_hero_whose_player_is_away_is_played_by_the_game(game, monkeypatch):
    from app.api import play as play_api

    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    _sturdy(client, wid, pc, hers)
    # Fixed dice: with real ones the host could win (or the bandits flee) before the
    # friend's hero ever got a turn, leaving nothing to check.
    monkeypatch.setattr(play_api, "dice", Dice(random.Random(2)))
    # The friend walks away from the table; the host's hero gets into a fight.
    real = play_api._present
    monkeypatch.setattr(play_api, "_present", lambda app, store, adv: [h for h in real(app, store, adv) if h != hers["id"]])
    dm.turns.append(quiet_turn("Bandits swing!", start_combat=True, enemies=[FOE]))
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I draw steel"}).json()
    for _ in range(12):
        if not state["combat"]:
            break
        assert _who(state)["character_id"] == pc["id"], "the friend's turns are played for them"
        state = client.post(f"/api/worlds/{wid}/play/combat", json={"action": "attack"}).json()
    tamsin = next((c for c in (state["combat"] or {"combatants": []})["combatants"] if c.get("character_id") == hers["id"]), None)
    assert tamsin is None or tamsin["auto"]
    assert any("player is away" in m["text"] for m in state["messages"])


def test_gold_is_split_and_each_hero_finds_their_own_loot(game, monkeypatch):
    from app.play import session as ses
    from app.rules import items as itm

    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    monkeypatch.setattr(
        ses, "ordinary_loot", lambda dice, fight, level=1, hero_id="": [itm.make_item("dagger", "Notched dagger", level=level)]
    )
    _sturdy(client, wid, pc, hers)  # so the party wins
    gold = {h["id"]: client.get(f"/api/worlds/{wid}/characters/{h['id']}").json()["gold"] for h in (pc, hers)}
    state = _fight(client, friend, wid, dm)
    for _ in range(60):
        if not state["combat"]:
            break
        mine = client if _who(state)["character_id"] == pc["id"] else friend
        state = mine.post(f"/api/worlds/{wid}/play/combat", json={"action": "attack"}).json()
    takes = [m for m in state["messages"] if m["kind"] == "loot" and "Notched dagger" in m["text"]]
    assert not state["play"].get("loot")  # nothing to need or pass: personal loot
    after = {h["id"]: client.get(f"/api/worlds/{wid}/characters/{h['id']}").json()["gold"] for h in (pc, hers)}
    mine, theirs = after[pc["id"]] - gold[pc["id"]], after[hers["id"]] - gold[hers["id"]]
    assert min(mine, theirs) > 0 and abs(mine - theirs) <= 1  # an odd coin goes to one of them
    assert any(m["text"].startswith("Tamsin takes Notched dagger") for m in takes)
    for h in (pc, hers):  # each hero has their own
        assert any(i["name"] == "Notched dagger" for i in client.get(f"/api/worlds/{wid}/characters/{h['id']}").json()["inventory"])


def test_foes_are_sized_for_the_whole_party(game):
    from app.play import combat as cmb
    from app.rules.dice import Dice

    import random

    from tests.balance import hero

    def sheet(level):
        return {**hero("martial", level), "id": f"h{level}", "name": f"H{level}"}

    specs = [{"name": "Ogre", "threat": "elite", "count": 4}]
    alone = cmb.fit_budget(specs, 1, party_size=1)
    four = cmb.fit_budget(specs, 1, party_size=4)
    assert sum(cmb.THREATS[e["threat"]]["xp"] for e in four) > sum(cmb.THREATS[e["threat"]]["xp"] for e in alone)
    fight = cmb.start_combat(Dice(random.Random(1)), sheet(1), [{"name": "Wolf", "threat": "minion", "count": 1}], players=[sheet(5)])
    assert sum(c.side == "party" and c.controlled == "player" for c in fight.combatants) == 2


def test_with_friends_the_dm_sums_up_each_round(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    _sturdy(client, wid, pc, hers)
    state = _fight(client, friend, wid, dm)
    start_round = state["combat"]["round"] if state["combat"] else 1
    for _ in range(12):
        if not state["combat"] or state["combat"]["round"] > start_round:
            break
        mine = client if _who(state)["character_id"] == pc["id"] else friend
        state = mine.post(f"/api/worlds/{wid}/play/combat", json={"action": "dodge"}).json()
    if state["combat"]:
        assert any(m["kind"] == "dm" and m["data"].get("round") == start_round for m in state["messages"])


def test_deleting_a_leader_breaks_up_the_party(game):
    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    store = client.app.state.app.worlds.open(wid)
    parties.forget(store, pc["id"])
    assert parties.party_of(store, hers["id"]) is None
    assert friend.get(f"/api/worlds/{wid}/play").json()["adventure"] == hers["id"]


def test_a_turn_left_too_long_is_played_by_the_game(game):
    import asyncio

    from app.play import session as ses
    from app.rules.dice import Dice
    from tests.conftest import as_hero

    client, wid, pc, dm = game
    friend, hers, _ = _together(client, wid, pc, dm)
    _sturdy(client, wid, pc, hers)
    state = _fight(client, friend, wid, dm)
    if not state["combat"]:
        return
    before = _who(state)
    store = client.app.state.app.worlds.open(wid)
    as_hero(pc["id"])
    after = asyncio.run(ses.combat_auto(client.app.state.app.llm, Dice(), store, None))
    assert after is not None
    fight = after["combat"]
    assert not fight or fight["current"] != before["id"] or fight["round"] > state["combat"]["round"]
    assert any(before["name"] + " hesitates too long" in m["text"] for m in after["messages"])
