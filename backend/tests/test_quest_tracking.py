"""Quest steps the game follows itself, and the notice board's code-made jobs."""

from conftest import as_hero

from app.play.hubs import travel as session_travel
from app.play import board as brd
from app.play import quests as qst
from app.play import reputation as rep
from app.play import session
from app.play.dm import QuestOffer, QuestStep
from tests.test_play import game, quiet_turn  # noqa: F401  (the fixture)


def _start(client, wid, pc):
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])
    return client.app.state.app.worlds.open(wid)


def _other_town(client, wid, store, monkeypatch):
    """A second settlement the party can reach, with no ambush on the way."""
    home = store.get_meta("party")["hex"]
    monkeypatch.setattr(session_travel, "roll_encounter", lambda *a, **k: None)
    monkeypatch.setattr(rep, "BOUNTY_ODDS", 0.0)
    for town in store.list_entities("settlement"):
        h = town["data"].get("hex")
        if not h or h == home:
            continue
        store.set_meta("revealed", [*store.get_meta("revealed"), h])
        if client.get(f"/api/worlds/{wid}/play/route", params={"col": h[0], "row": h[1]}).status_code == 200:
            return town
    raise AssertionError("no reachable second town with people")


def test_steps_take_older_and_looser_answers():
    assert QuestStep.model_validate("Find the bell").do.value == "other"
    assert QuestStep.model_validate({"do": "Talk to", "text": "Ask Maren", "target": "Maren"}).do.value == "speak"
    assert QuestStep.model_validate({"do": "investigate", "text": "Look"}).do.value == "other"
    o = QuestOffer(title="Eggs", giver="Hessa", summary="Bring eggs.", objectives=["Find eggs"], size="small")
    assert o.objectives[0].text == "Find eggs"


def test_offered_steps_are_pinned_to_the_world(game):  # noqa: F811
    client, wid, pc, _ = game
    store = _start(client, wid, pc)
    town = store.list_entities("settlement")[-1]
    npc = store.list_entities("npc")[0]
    steps = [
        qst.make_step(store, QuestStep(do="go", text=f"Reach {town['name']}", target=town["name"])),
        qst.make_step(store, QuestStep(do="speak", text="Ask about it", target=npc["name"])),
        qst.make_step(store, QuestStep(do="go", text="Find Nowhere", target="Nowhere-in-particular")),
    ]
    assert steps[0]["kind"] == "go" and steps[0]["hex"] == town["data"]["hex"]
    assert steps[1]["kind"] == "speak" and steps[1]["target_id"] == npc["id"]
    assert steps[2]["kind"] == "other"  # the game can't follow it, so the DM judges it


def test_travel_and_talk_tick_steps_and_pay(game, monkeypatch):  # noqa: F811
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    town = _other_town(client, wid, store, monkeypatch)
    home = store.get_meta("party")["hex"]
    client.post(f"/api/worlds/{wid}/play/travel", json={"hex": town["data"]["hex"]})  # its people are written
    client.post(f"/api/worlds/{wid}/play/travel", json={"hex": home})
    npc = brd._people(store, town["id"])[0]
    offer = {
        "title": "A word in the right ear",
        "giver": "The headman",
        "summary": "Carry a warning.",
        "objectives": [
            {"do": "go", "text": f"Travel to {town['name']}", "target": town["name"]},
            {"do": "speak", "text": f"Warn {npc['name']}", "target": npc["name"]},
        ],
        "size": "small",
    }
    dm.turns.append(quiet_turn("The headman leans in.", quest_offer=offer))
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I listen"}).json()
    quest = state["quests"][0]
    assert [s["kind"] for s in quest["objectives"]] == ["go", "speak"]
    client.post(f"/api/worlds/{wid}/play/quests/{quest['id']}", json={"action": "accept"})
    assert "(game tracks)" in qst.brief(store)

    state = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": town["data"]["hex"]}).json()
    q = state["quests"][0]
    assert [s["done"] for s in q["objectives"]] == [True, False]

    xp = state["character"]["xp"]
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I look around the square"}).json()
    assert state["quests"][0]["status"] == "active"  # nobody named yet
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": f"I find {npc['name']} and warn them"}).json()
    q = state["quests"][0]
    assert q["status"] == "completed"
    assert state["character"]["xp"] == xp + q["reward"]["xp"]


def test_speaking_needs_the_person_to_be_here(game):  # noqa: F811
    client, wid, pc, _ = game
    store = _start(client, wid, pc)
    here = store.get_meta("party")["hex"]
    town = next(t for t in store.list_entities("settlement") if t["data"].get("hex") not in (None, here))
    away = store.get_entity(store.put_entity("npc", "Quillon Darrow", {"occupation": "ferryman", "settlement_id": town["id"]}))
    q = {"id": "quest:t", "title": "T", "giver": "x", "giver_id": None, "summary": "", "size": "small",
         "reward": {"xp": 1, "gold": 1}, "status": "active", "marker": None,
         "objectives": [{"text": "Talk", "done": False, "kind": "speak", "target": away["name"], "target_id": away["id"]}]}  # fmt: skip
    store.save_quests([q])
    hero = store.get_character(pc["id"])
    qst.track(store, "speak", hero, [], 1, text=f"Hello {away['name']}", here="somewhere-else")
    assert qst.all_quests(store)[0]["objectives"][0]["done"] is False
    qst.track(store, "speak", hero, [], 1, text=f"Hello {away['name']}", here=away["data"]["settlement_id"])
    assert qst.all_quests(store)[0]["status"] == "completed"


def test_notice_board_jobs(game, monkeypatch):  # noqa: F811
    client, wid, pc, _ = game
    store = _start(client, wid, pc)
    board = client.get(f"/api/worlds/{wid}/play/board").json()
    assert board["town"] and board["jobs"], "the start town posts something"
    town = session.shop.settlement_here(store)
    again = brd.postings(store, town, 1)
    assert [j["id"] for j in again] == [j["id"] for j in board["jobs"]]  # the same all day, for everyone
    for job in board["jobs"]:
        assert job["steps"] and job["reward"]["xp"] > 0
        assert all(s["kind"] in (*qst.TRACKED, "delve") for s in job["steps"]), job["steps"]  # delves end when cleared

    job = board["jobs"][0]
    state = client.post(f"/api/worlds/{wid}/play/board/{job['id']}").json()
    q = next(q for q in state["quests"] if q.get("job_id") == job["id"])
    assert q["status"] == "active" and q["objectives"][0]["kind"] == job["steps"][0]["kind"]
    if job.get("parcel"):
        assert any(i["name"] == job["parcel"] for i in state["character"]["inventory"])
    assert client.post(f"/api/worlds/{wid}/play/board/{job['id']}").status_code == 400
    assert client.get(f"/api/worlds/{wid}/play/board").json()["jobs"][0]["taken"] is True


def test_a_delivery_needs_its_parcel(game, monkeypatch):  # noqa: F811
    client, wid, pc, _ = game
    store = _start(client, wid, pc)
    import random

    town = session.shop.settlement_here(store)
    giver = store.list_entities("npc")[0]
    for other in store.list_entities("settlement"):  # people elsewhere to deliver to
        if other["id"] != town["id"]:
            store.put_entity("npc", f"Quill {other['name']}", {"occupation": "clerk", "settlement_id": other["id"]})

    job = brd._delivery(store, random.Random(4), town, giver)
    assert job and job["steps"][0]["kind"] == "deliver"
    step = job["steps"][0]
    to = store.get_entity(step["target_id"])
    q = {"id": "quest:d", "title": "D", "giver": giver["name"], "giver_id": giver["id"], "summary": "", "size": "small",
         "reward": {"xp": 1, "gold": 1}, "status": "active", "marker": None, "objectives": [dict(step)]}  # fmt: skip
    store.save_quests([q])
    hero = store.get_character(pc["id"])
    qst.track(store, "speak", hero, [], 1, text=f"For {to['name']}", here=to["data"]["settlement_id"])
    assert qst.all_quests(store)[0]["status"] == "active"  # no parcel in the pack
    from app.rules import items as itm

    itm.add_item(hero, itm.make_item("trinket", job["parcel"], description="Sealed."))
    qst.track(store, "speak", hero, [], 1, text=f"For {to['name']}", here=to["data"]["settlement_id"])
    assert qst.all_quests(store)[0]["status"] == "completed"
    assert not any(i["name"] == job["parcel"] for i in hero["inventory"])
