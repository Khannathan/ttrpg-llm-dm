"""Rework stage 12: story delves at map sites."""

from app.play import delves as dlv
from app.play import grind
from tests.test_grind import _cards, _play_out, _stand_on, _store, _sturdy
from tests.test_play import game  # noqa: F401  (fixture)

SPOT = {"id": "grind:r:0", "name": "Wolfden", "region": "North", "terrain": "forest", "level": 12, "band": [10, 15]}


def test_a_delve_is_three_to_six_steps_ending_in_a_boss_fight():
    for seed in range(30):
        d = dlv.plan(SPOT, seed)
        assert dlv.MIN_STEPS <= len(d["steps"]) <= dlv.MAX_STEPS
        assert d["steps"][-1] == {"kind": "fight", "boss": True, "state": "ahead"}
        assert d["steps"][0]["kind"] in ("check", "choice") and d["steps"][0]["state"] == "open"
        assert all(s["skill"] in dlv.SKILLS_BY_TERRAIN["forest"] for s in d["steps"] if s["kind"] == "check")


def test_bold_choices_toughen_the_next_fight_and_fatten_the_purse():
    d = dlv.plan(SPOT, 1)
    d["steps"] = [{"kind": "choice", "options": ["a", "b"], "state": "open"}, {"kind": "fight", "boss": True, "state": "ahead"}]
    assert dlv.chose(d, 0) == "a"
    assert d["steps"][1]["harder"] == 1 and dlv.fight_level(d, d["steps"][1]) == 17
    dlv.fought(d, True)
    assert d["over"] and d["result"] == "cleared"
    pay = dlv.payout(d)
    assert pay["card"] and pay["xp"] == round(dlv.XP_PER_STEP * 2 * 1.25)
    lost = dlv.plan(SPOT, 1)
    lost["steps"] = [{"kind": "fight", "boss": True, "state": "open"}]
    dlv.fought(lost, False)
    assert lost["result"] == "lost" and dlv.payout(lost)["xp"] == 0 and not dlv.payout(lost)["card"]


def test_a_delve_through_the_api(game):  # noqa: F811
    client, wid, pc, dm = game
    _cards(client, wid, pc)
    _sturdy(client, wid, pc)
    store = _store(client, wid)
    spot = next(s for s in grind.compute(store) if s["foes"])
    _stand_on(client, wid, pc, spot)
    assert client.post(f"/api/worlds/{wid}/play/delve", json={"action": "next"}).status_code == 400
    r = client.post(f"/api/worlds/{wid}/play/delve", json={"action": "start"})
    assert r.status_code == 200, r.text
    state = r.json()
    gold = state["character"]["gold"]
    for _ in range(12):
        d = state["play"]["delve"]
        if not d:
            break
        step = d["current"]
        if step["kind"] == "choice":
            state = client.post(f"/api/worlds/{wid}/play/delve", json={"action": "choose", "option": 1}).json()
        elif step["kind"] == "check":
            state = client.post(f"/api/worlds/{wid}/play/delve", json={"action": "next"}).json()
            while state["play"].get("challenge"):
                state = client.post(f"/api/worlds/{wid}/play/challenge", json={"cards": []}).json()
        else:
            state = _play_out(client, wid, client.post(f"/api/worlds/{wid}/play/delve", json={"action": "next"}).json())
    assert state["play"]["delve"] is None
    done = [m for m in state["messages"] if m["kind"] == "quest" and "steps." in m["text"]]
    assert done and state["character"]["gold"] >= gold
