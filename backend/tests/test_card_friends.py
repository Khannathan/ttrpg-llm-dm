"""Card fights, stage 6: friends play their hands at the same time, then the foes act."""

import asyncio

import pytest

from app.play import session
from tests.test_parties import FOE, _together
from tests.test_play import game, quiet_turn  # noqa: F401  (the fixture)


@pytest.fixture(autouse=True)
def _no_ambushes(monkeypatch):
    monkeypatch.setattr(session, "roll_encounter", lambda *a, **k: None)


def _setup(client, wid, pc, dm):
    client.patch(f"/api/worlds/{wid}/settings", json={"combat": "cards"})
    friend, hers, _ = _together(client, wid, pc, dm)
    dm.turns.append(quiet_turn("Bandits swing!", start_combat=True, enemies=[FOE]))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I draw steel"})
    state = friend.post(f"/api/worlds/{wid}/play/act", json={"text": "I ready my bow"}).json()
    return friend, hers, state


def _me(state):
    c = state["combat"]
    return next(f for f in c["fighters"] if f["id"] == c["me"])


def test_both_players_choose_then_the_foes_move(game):
    client, wid, pc, dm = game
    friend, hers, state = _setup(client, wid, pc, dm)
    if not state["combat"]:
        return
    fight = state["combat"]
    assert fight["kind"] == "cards" and fight.get("phase_started")
    heroes = [f for f in fight["fighters"] if f["side"] == "party" and f["controlled"] == "player"]
    assert {h["character_id"] for h in heroes} == {pc["id"], hers["id"]}
    # Each player sees their own hand only.
    mine = client.get(f"/api/worlds/{wid}/play").json()
    theirs = friend.get(f"/api/worlds/{wid}/play").json()
    assert _me(mine)["character_id"] == pc["id"] and _me(theirs)["character_id"] == hers["id"]
    assert sum("hand" in f for f in mine["combat"]["fighters"]) == 1
    rnd = mine["combat"]["round"]
    after = client.post(f"/api/worlds/{wid}/play/cards", json={"move": "end"}).json()
    if after["combat"]:
        assert after["combat"]["round"] == rnd, "the foes wait for the friend"
        assert _me(after)["ready"]
        r = client.post(f"/api/worlds/{wid}/play/cards", json={"move": "end"})
        assert r.status_code == 400
        after = friend.post(f"/api/worlds/{wid}/play/cards", json={"move": "end"}).json()
        assert not after["combat"] or after["combat"]["round"] == rnd + 1


def test_when_time_runs_out_the_game_plays_for_whoever_is_still_choosing(game):
    from app.rules.dice import Dice
    from tests.conftest import as_hero

    client, wid, pc, dm = game
    friend, hers, state = _setup(client, wid, pc, dm)
    if not state["combat"]:
        return
    rnd = state["combat"]["round"]
    client.post(f"/api/worlds/{wid}/play/cards", json={"move": "end"})
    store = client.app.state.app.worlds.open(wid)
    as_hero(pc["id"])
    after = asyncio.run(session.combat_auto(client.app.state.app.llm, Dice(), store, None))
    assert after is not None
    assert not after["combat"] or after["combat"]["round"] > rnd
    assert any("Time's up" in m["text"] and "Tamsin" in m["text"] for m in after["messages"])


def test_an_away_friend_is_played_by_the_game(game, monkeypatch):
    from app.api import play as play_api

    client, wid, pc, dm = game
    client.patch(f"/api/worlds/{wid}/settings", json={"combat": "cards"})
    friend, hers, _ = _together(client, wid, pc, dm)
    real = play_api._present
    monkeypatch.setattr(play_api, "_present", lambda app, store, adv: [h for h in real(app, store, adv) if h != hers["id"]])
    dm.turns.append(quiet_turn("Bandits swing!", start_combat=True, enemies=[FOE]))
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I draw steel"}).json()
    if not state["combat"]:
        return
    tamsin = next(f for f in state["combat"]["fighters"] if f.get("character_id") == hers["id"])
    rnd = state["combat"]["round"]
    after = client.post(f"/api/worlds/{wid}/play/cards", json={"move": "end"}).json()
    assert not after["combat"] or after["combat"]["round"] > rnd, "nobody waits for an away player"
    assert tamsin["name"]
