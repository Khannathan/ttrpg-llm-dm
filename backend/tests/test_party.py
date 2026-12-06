"""A party of two: reactions from both, their view of each other, personal quests revealed
at camp, and orders and tactics in a fight."""

import random

from app.play import combat as cmb
from app.play import companion as comp
from tests.test_play import game, quiet_turn, recruit  # noqa: F401  (the fixture)
from tests.test_tactics import Loaded, fight, fighter
from app.rules.dice import Dice


def two(client, wid, pc):
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    recruit(client, wid)
    return recruit(client, wid)


def party_turn(text, *reactions, **kw):
    return {**quiet_turn(text, **kw), "companions": list(reactions)}


def test_first_impressions_follow_alignment():
    good = {"alignment": "lawful good"}
    assert comp.initial_bond(good, {"alignment": "neutral good"}) == 10
    assert comp.initial_bond(good, {"alignment": "chaotic evil"}) == -35
    assert comp.initial_bond({"alignment": "true neutral"}, {"alignment": "true neutral"}) == 10


def test_bonds_clash_then_split():
    a = {"id": "a", "alignment": "true neutral", "companion": {"bonds": {"b": 0}}}
    b = {"id": "b", "alignment": "true neutral", "companion": {}}
    seen = [comp.apply_bond(a, b, -3) for _ in range(6)]
    assert [s["clash"] for s in seen].count(True) == 1  # the ultimatum comes once
    assert seen[-1]["split"] and a["companion"]["bonds"]["b"] <= comp.SPLIT_AT


def test_both_companions_react_by_name(game):  # noqa: F811
    client, wid, pc, dm = game
    a, b = two(client, wid, pc)["companions"]
    dm.turns.append(
        party_turn(
            "You spare the thief.",
            {"who": b["name"], "says": "Soft.", "approval": -2, "toward_other": 0},
            {"who": a["name"], "says": "Good.", "approval": 3, "toward_other": 0},
        )
    )
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I let him go"}).json()
    after = {c["id"]: c["companion"]["approval"] for c in state["companions"]}
    assert after[a["id"]] == a["companion"]["approval"] + 9
    assert after[b["id"]] == b["companion"]["approval"] - 6
    said = [m for m in state["messages"] if m["kind"] == "companion"][-2:]
    assert {m["data"]["name"] for m in said} == {a["name"], b["name"]}
    # Each sees the other in the brief.
    assert a["name"] in dm.prompts[-1] and b["name"] in dm.prompts[-1]


def test_companions_who_cant_stand_each_other_split_up(game):  # noqa: F811
    client, wid, pc, dm = game
    a, b = two(client, wid, pc)["companions"]
    state = None
    for _ in range(12):
        dm.turns.append(
            party_turn(
                "They bicker.",
                {"who": a["name"], "says": "", "approval": 1, "toward_other": -3},
                {"who": b["name"], "says": "", "approval": 0, "toward_other": -3},
            )
        )
        state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I ignore them"}).json()
        if len(state["companions"]) < 2:
            break
    assert any(m["kind"] == "companion_warn" and "choose" in m["text"] for m in state["messages"])
    assert len(state["companions"]) == 1
    left = b if state["companions"][0]["id"] == a["id"] else a
    assert left["id"] != state["companions"][0]["id"]
    assert state["messages"][-1]["kind"] == "companion_left"


def test_personal_quest_revealed_at_camp_and_rewarded(game):  # noqa: F811
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    state = recruit(client, wid)
    buddy = state["companions"][0]
    assert state["quests"] == []  # hidden until they bring it up
    state = client.post(f"/api/worlds/{wid}/play/rest").json()
    camp = [m for m in state["messages"] if m["kind"] == "camp"]
    assert camp and camp[-1]["data"]["name"] == buddy["name"]
    quest = state["quests"][0]
    assert quest["status"] == "active" and quest["giver"] == buddy["name"]
    approval = state["companions"][0]["companion"]["approval"]
    items = len(state["character"]["inventory"])
    dm.turns.append(
        party_turn(
            "It is done.",
            {"who": buddy["name"], "says": "", "approval": 0, "toward_other": 0},
            quest_updates=[{"quest": quest["title"], "step": 3, "outcome": "completed"}],
        )
    )
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "We finish it"}).json()
    assert state["quests"][0]["status"] == "completed"
    assert state["companions"][0]["companion"]["approval"] >= min(100, approval + comp.QUEST_APPROVAL)
    gifts = state["character"]["inventory"][items:]
    assert gifts and gifts[0]["source"] == buddy["name"]  # their heirloom (rare, if it can be)
    # Parting with them later doesn't touch a finished quest.
    client.post(f"/api/worlds/{wid}/play/companion/part", json={"companion_id": buddy["id"]})
    assert client.get(f"/api/worlds/{wid}/play").json()["quests"][0]["status"] == "completed"


def test_a_companion_who_leaves_takes_their_quest(game):  # noqa: F811
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    buddy = recruit(client, wid)["companions"][0]
    client.post(f"/api/worlds/{wid}/play/rest")
    state = client.post(f"/api/worlds/{wid}/play/companion/part", json={"companion_id": buddy["id"]}).json()
    assert state["quests"][0]["status"] == "abandoned"


# ---- tactics and orders ---------------------------------------------------------------


def ally(**kw):
    return fighter("ally1", controlled="ai", character_id="pc:ally", **kw)


def test_hold_back_keeps_a_companion_out_of_it():
    hero, friend, foe = fighter(), ally(), fighter("e1", "enemy")
    f = fight(hero, friend, foe)
    cmb.set_order(f, "pc:ally", "hold")
    cmb._ally_turn(Dice(Loaded(15)), f, friend)
    assert friend.dodging and f.log[-1]["type"] == "dodge" and foe.hp == foe.max_hp


def test_focus_sends_them_after_one_foe():
    hero, friend = fighter(), ally()
    weak, tough = fighter("e1", "enemy", hp=3), fighter("e2", "enemy", hp=30)
    f = fight(hero, friend, weak, tough)
    try:
        cmb.set_order(f, "ally1", "focus", "nobody")
        raise AssertionError("needs a living foe")
    except ValueError:
        pass
    cmb.set_order(f, "ally1", "focus", "e2")
    cmb._ally_turn(Dice(Loaded(15)), f, friend)
    assert tough.hp < 30 and weak.hp == 3
    # Once their mark falls they go back to their own judgment.
    tough.hp = 0
    cmb._ally_turn(Dice(Loaded(15)), f, friend)
    assert friend.order == "free" and weak.hp <= 0


def test_fighters_guard_the_wounded():
    hero = fighter(hp=5, max_hp=30)
    friend = ally(role="martial")
    foe = fighter("e1", "enemy")
    f = fight(hero, friend, foe)
    cmb._ally_turn(Dice(random.Random(1)), f, friend)
    assert friend.guarding == "pc"
    assert cmb._attack_mods(f, foe, hero, ranged=False)[1] is True
    cmb._begin_turn(Dice(Loaded(10)), f, friend)
    assert friend.guarding is None


def test_orders_only_go_to_companions():
    f = fight(fighter(), fighter("e1", "enemy"))
    for who in ("pc", "e1", "ghost"):
        try:
            cmb.set_order(f, who, "hold")
            raise AssertionError(who)
        except ValueError:
            pass
