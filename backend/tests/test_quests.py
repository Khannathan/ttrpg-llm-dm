"""Quests: offered by the DM, accepted in the log, ticked off by step, paid by code.
And people the DM names for the first time become codex entries."""

from conftest import as_hero

from app.play import quests as qst
from tests.test_play import game, quiet_turn  # noqa: F401  (the fixture)

OFFER = {
    "title": "The drowned bell",
    "giver": "Old Maren",
    "summary": "The chapel bell fell into the mere. Bring it back before the feast.",
    "objectives": ["Find where the bell sank", "Raise the bell", "Return it to the chapel"],
    "size": "medium",
}


def _act(client, wid, text="I listen"):
    r = client.post(f"/api/worlds/{wid}/play/act", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def _start(client, wid, pc):
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])


def test_rewards_scale_with_size_and_level():
    assert qst.reward("small", 1) == {"xp": 75, "gold": 15}
    assert qst.reward("large", 16) == {"xp": 300 * 4, "gold": 100 * 4}  # level 16 is span 4
    assert qst.reward("small", 2)["xp"] > qst.reward("small", 1)["xp"]  # a little more every level
    assert qst.reward("enormous", 2) == qst.reward("small", 2)


def test_a_quest_from_offer_to_reward(game):  # noqa: F811
    client, wid, pc, dm = game
    _start(client, wid, pc)
    dm.turns.append(
        quiet_turn(
            "An old woman grips your sleeve.",
            new_people=[{"name": "Old Maren", "role": "bell-ringer", "description": "Bent, wet-eyed, stubborn."}],
            quest_offer=OFFER,
        )
    )
    state = _act(client, wid)
    quest = state["quests"][0]
    assert quest["status"] == "offered" and quest["giver"] == "Old Maren"
    assert quest["giver_id"], "the new person was matched as the giver"
    assert quest["reward"] == {"xp": 150, "gold": 40}
    assert [m for m in state["messages"] if m["kind"] == "quest"]

    # The person joins the codex, marked as met in play.
    lore = client.get(f"/api/worlds/{wid}/lore").json()
    entries = lore if isinstance(lore, list) else lore.get("entries", [])
    maren = [e for e in entries if e["title"] == "Old Maren"]
    assert maren and maren[0]["category"] == "npc"

    # Accepting needs no model call, and the DM hears of it next turn.
    calls = len(dm.prompts)
    state = client.post(f"/api/worlds/{wid}/play/quests/{quest['id']}", json={"action": "accept"}).json()
    assert state["quests"][0]["status"] == "active" and len(dm.prompts) == calls
    _act(client, wid)
    assert "ACTIVE QUESTS" in dm.prompts[-1] and "The drowned bell" in dm.prompts[-1]

    # A step, then the whole thing.
    dm.turns.append(quiet_turn("Bubbles mark the spot.", quest_updates=[{"quest": "Drowned Bell", "step": 1, "outcome": "step_done"}]))
    state = _act(client, wid)
    assert [s["done"] for s in state["quests"][0]["objectives"]] == [True, False, False]
    xp, gold = state["character"]["xp"], state["character"]["gold"]
    dm.turns.append(quiet_turn("The bell rings again.", quest_updates=[{"quest": "The drowned bell", "step": 3, "outcome": "completed"}]))
    state = _act(client, wid)
    q = state["quests"][0]
    assert q["status"] == "completed" and all(s["done"] for s in q["objectives"])
    streak = sum(m["data"].get("xp", 0) for m in state["messages"] if m["data"].get("streak") and m["turn"] == state["play"]["turn"])
    assert state["character"]["xp"] == xp + 150 + streak and state["character"]["gold"] == gold + 40
    standing = client.get(f"/api/worlds/{wid}/play/standing").json()
    assert any(s["name"] == "Old Maren" and s["affinity"] > 0 for s in standing)


def test_declining_abandoning_and_the_cap(game):  # noqa: F811
    client, wid, pc, dm = game
    _start(client, wid, pc)
    dm.turns.append(quiet_turn("A plea.", quest_offer=OFFER))
    q = _act(client, wid)["quests"][0]
    state = client.post(f"/api/worlds/{wid}/play/quests/{q['id']}", json={"action": "decline"}).json()
    assert state["quests"] == []
    for i in range(qst.MAX_ACTIVE + 1):
        dm.turns.append(quiet_turn("Another plea.", quest_offer={**OFFER, "title": f"Errand number {i}"}))
        q = _act(client, wid)["quests"][-1]
        r = client.post(f"/api/worlds/{wid}/play/quests/{q['id']}", json={"action": "accept"})
        if i < qst.MAX_ACTIVE:
            assert r.status_code == 200
        else:
            assert r.status_code == 400 and "abandon" in r.json()["detail"]
    first = client.get(f"/api/worlds/{wid}/play").json()["quests"][0]
    state = client.post(f"/api/worlds/{wid}/play/quests/{first['id']}", json={"action": "abandon"}).json()
    assert state["quests"][0]["status"] == "abandoned"
    # Updates for quests that aren't active are ignored.
    dm.turns.append(quiet_turn("Nothing.", quest_updates=[{"quest": first["title"], "step": 1, "outcome": "completed"}]))
    assert _act(client, wid)["quests"][0]["status"] == "abandoned"


def test_failed_quests_and_unknown_titles(game):  # noqa: F811
    client, wid, pc, dm = game
    _start(client, wid, pc)
    dm.turns.append(quiet_turn("A plea.", quest_offer=OFFER))
    q = _act(client, wid)["quests"][0]
    client.post(f"/api/worlds/{wid}/play/quests/{q['id']}", json={"action": "accept"})
    dm.turns.append(quiet_turn("Hm.", quest_updates=[{"quest": "Something else entirely", "step": 2, "outcome": "completed"}]))
    assert _act(client, wid)["quests"][0]["status"] == "active"
    dm.turns.append(quiet_turn("The mere freezes over.", quest_updates=[{"quest": "drowned bell", "step": 0, "outcome": "failed"}]))
    assert _act(client, wid)["quests"][0]["status"] == "failed"


def test_known_people_are_not_added_twice(game):  # noqa: F811
    client, wid, pc, dm = game
    _start(client, wid, pc)
    person = {"name": "Tamsin Reed", "role": "ferrywoman", "description": "Calloused hands."}
    dm.turns.append(quiet_turn("A ferrywoman waves.", new_people=[person]))
    _act(client, wid)
    dm.turns.append(quiet_turn("Tamsin again.", new_people=[person]))
    _act(client, wid)
    lore = client.get(f"/api/worlds/{wid}/lore").json()
    entries = lore if isinstance(lore, list) else lore.get("entries", [])
    assert len([e for e in entries if e["title"] == "Tamsin Reed"]) == 1


def test_a_new_story_clears_the_quest_log(game):  # noqa: F811
    client, wid, pc, dm = game
    _start(client, wid, pc)
    dm.turns.append(quiet_turn("A plea.", quest_offer=OFFER))
    _act(client, wid)
    state = client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"], "restart": True}).json()
    assert state["quests"] == []
