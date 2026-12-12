"""A party of two: reactions from both, their view of each other, personal quests revealed
at camp, and orders and tactics in a fight."""


from app.play import companion as comp
from tests.conftest import as_hero
from tests.test_play import game, quiet_turn, recruit  # noqa: F401  (the fixture)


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
    # The DM gives them a voice; only recorded deeds move approval (rework stage 14).
    assert after == {a["id"]: a["companion"]["approval"], b["id"]: b["companion"]["approval"]}
    said = [m for m in state["messages"] if m["kind"] == "companion"][-2:]
    assert {m["data"]["name"] for m in said} == {a["name"], b["name"]}
    # Each sees the other in the brief.
    assert a["name"] in dm.prompts[-1] and b["name"] in dm.prompts[-1]


def test_companions_who_cant_stand_each_other_split_up(game):  # noqa: F811
    from app.play.hubs import companions as cmp
    from tests.test_grind import _store

    client, wid, pc, dm = game
    a, b = two(client, wid, pc)["companions"]
    store = _store(client, wid)
    as_hero(pc["id"])
    for cid, deeds in ((a["id"], {"likes": ["kindness"], "dislikes": []}), (b["id"], {"likes": [], "dislikes": ["kindness"]})):
        c = store.get_character(cid)
        c["companion"]["deeds"] = deeds
        store.put_character(c["name"], {k: v for k, v in c.items() if k not in ("id", "owner", "name", "created_at")},
                            owner=c["owner"], character_id=cid)  # fmt: skip
    play = store.get_meta("play")
    for _ in range(30):
        cmp.deed(store, play, "kindness", "a good word earned")
        if len(play["companions"]) < 2:
            break
    store.set_meta("play", play)
    state = client.get(f"/api/worlds/{wid}/play").json()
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
