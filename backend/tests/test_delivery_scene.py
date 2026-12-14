"""A delivery is handed over once the scene allows it, and the parcel leaves the pack
(2026-12-13: done the moment the Exarch was named, with a guard in the way and a check
waiting; the parcel stayed in the pack)."""

import random

from app.play import board as brd
from app.play import quests as qst
from app.play import session
from app.rules import items as itm
from tests.test_play import game, quiet_turn  # noqa: F401  (the fixture)
from tests.test_quest_tracking import _start


def _delivery_here(client, wid, pc):
    store = _start(client, wid, pc)
    town = session.shop.settlement_here(store)
    giver = store.list_entities("npc")[0]
    to_id = store.put_entity("npc", "Exarch Quill", {"occupation": "refiner", "settlement_id": town["id"]})
    to = store.get_entity(to_id)
    job = brd._delivery(store, random.Random(4), town, giver)
    step = {"text": f"Give the parcel to {to['name']}", "done": False, "kind": "deliver", "target": to["name"],
            "target_id": to_id, "item": job["parcel"] if job else "Sealed parcel"}  # fmt: skip
    q = {"id": "quest:d", "title": "D", "giver": giver["name"], "giver_id": giver["id"], "summary": "", "size": "small",
         "reward": {"xp": 1, "gold": 1}, "status": "active", "marker": None, "objectives": [step]}  # fmt: skip
    store.save_quests([q])
    hero = store.get_character(pc["id"])
    itm.add_item(hero, itm.make_item("trinket", step["item"], description="Sealed."))
    from app.play.hubs.core import _save_character

    _save_character(store, hero)
    return store, step


def test_the_parcel_leaves_the_pack_when_delivered(game):  # noqa: F811
    client, wid, pc, dm = game
    store, step = _delivery_here(client, wid, pc)
    dm.turns.append(quiet_turn("He takes the parcel."))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I hand the parcel to Exarch Quill"})
    assert qst.all_quests(store)[0]["status"] == "completed"
    hero = store.get_character(pc["id"])
    assert not any(i["name"] == step["item"] for i in hero["inventory"])


def test_a_delivery_waits_for_a_check_the_scene_asks_for(game):  # noqa: F811
    client, wid, pc, dm = game
    store, step = _delivery_here(client, wid, pc)
    dm.turns.append(quiet_turn("A guard blocks the way.", needs_check=True,
                               check={"skill": "persuasion", "dc": 12, "reason": "to talk past the guard", "mode": "normal"}))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I look for Exarch Quill to give him the parcel"})
    assert store.get_meta("play")["pending_check"]
    assert qst.all_quests(store)[0]["status"] == "active"
    # Passing the check hands it over.
    client.post(f"/api/worlds/{wid}/play/roll")
    dm.turns.append(quiet_turn("The guard steps aside; the Exarch takes the parcel."))
    from app.play import challenge as chl

    ch = store.get_meta("play")["challenge"]
    ch["score"] = ch["target"]  # a sure pass
    play = store.get_meta("play")
    play["challenge"] = ch
    store.set_meta("play", play)
    client.post(f"/api/worlds/{wid}/play/challenge", json={"cards": []})
    assert qst.all_quests(store)[0]["status"] == "completed"
    assert not any(i["name"] == step["item"] for i in store.get_character(pc["id"])["inventory"])
    assert chl  # imported for the challenge's shape
