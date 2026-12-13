"""Exercise the same endpoints as two real browser sessions."""

from app.play.cards import gear
from app.play.hubs import core
from tests.test_grind import _cards, _sturdy
from tests.test_parties import _phase, _together
from tests.test_play import fight_on, game  # noqa: F401


def act(c, wid, action, choice="", status=200, revision=None):
    path = f"/api/worlds/{wid}/play"
    if revision is None:
        revision = c.get(path).json()["play"].get("vesper", {}).get("revision", 0)
    r = c.post(path + "/vesperfall", json={"action": action, "choice": choice, "revision": revision})
    assert r.status_code == status, r.text
    return r.json()


def test_ore_and_forge(game):  # noqa: F811
    c, w, pc, _ = game
    _cards(c, w, pc)
    assert act(c, w, "mine")["character"]["vesper"]["ore"] >= 1
    act(c, w, "mine", status=400)
    act(c, w, "forge", status=400)
    store = c.app.state.app.worlds.open(w)
    h = store.get_character(pc["id"])
    h["vesper"].update(ore=3, silver=1)
    core._save_character(store, h)
    state = act(c, w, "forge")
    mantle = state["character"]["inventory"][-1]
    assert state["character"]["vesper"]["ore"] == 0
    assert state["character"]["skill_xp"]["smithing"] == 35
    assert 3 <= mantle["bell_roll"]["guard"] <= 6
    act(c, w, "share", "invented", 400)
    act(c, w, "share", mantle["id"])
    equipped = c.post(f"/api/worlds/{w}/play/equip", json={"item_id": mantle["id"], "equip": True}).json()
    assert {p["n"] for p in gear.passives_of(equipped["character"])} == {
        mantle["bell_roll"][k] for k in ("ward", "guard")
    }


def test_draft_resume_and_exit(game):  # noqa: F811
    c, w, pc, _ = game
    _cards(c, w, pc)
    _sturdy(c, w, pc)
    act(c, w, "boss", status=400)
    assert act(c, w, "ask", "I listen at the door")["play"]["vesper"]["clue"]
    run = act(c, w, "enter")["play"]["vesper"]["run"]
    act(c, w, "draft", "cheat", 400)
    act(c, w, "draft", run["offer"][0])
    act(c, w, "extract", status=400, revision=1)
    act(c, w, "mine", status=400)
    state = act(c, w, "shrine")
    assert state["combat"]
    resumed = c.get(f"/api/worlds/{w}/play").json()
    assert resumed["play"]["vesper"]["run"]["cards"] == [run["offer"][0]]
    s = fight_on(c, w, resumed)
    assert s["play"]["vesper"]["run"]["stage"] == "draft"
    gold = s["character"]["gold"]
    s = act(c, w, "extract")
    assert "run" not in s["play"]["vesper"] and s["character"]["gold"] == gold + 15
    act(c, w, "extract", status=400)
    assert "vesper:" not in str(s["character"].get("deck"))


def test_party_hunt_and_abbey(game):  # noqa: F811
    c, w, pc, dm = game
    friend, hers, _ = _together(c, w, pc, dm)
    path = f"/api/worlds/{w}/play"
    act(friend, w, "enter", status=403)
    for player in [pc, hers]:
        _sturdy(c, w, player)
    act(c, w, "hunt")
    for _ in range(8):
        _phase(c, w)
        if not _phase(friend, w)["combat"]:
            break
    for player in c, friend:
        assert player.get(path).json()["character"]["vesper"]["silver"] == 1
    act(c, w, "enter")
    assert friend.post(path + "/party/leave").status_code == 400
    for stage in ["crypt", "boss"]:
        store = c.app.state.app.worlds.open(w)
        for h in [pc, hers]:
            sheet = store.get_character(h["id"])
            sheet["hp"] = sheet["max_hp"] = 100
            core._save_character(store, sheet)
        offer = friend.get(path).json()["play"]["vesper"]["run"]["offer"]
        act(c, w, "draft", offer[0])
        act(c, w, stage)
        for _ in range(40):
            _phase(c, w)
            if not _phase(friend, w)["combat"]:
                break
    for player in c, friend:
        s = player.get(path).json()
        assert s["character"]["vesper"]["clears"] == 1
        assert s["character"]["inventory"][-1]["bell_roll"]["ward"] >= 4
        assert len(s["character"]["deck"]["offers"]) == 1


def test_defeat_keeps_bank_and_destroys_unsecured_loot(game):  # noqa: F811
    c, w, pc, _ = game
    _cards(c, w, pc)
    _sturdy(c, w, pc)
    offer = act(c, w, "enter")["play"]["vesper"]["run"]["offer"]
    act(c, w, "draft", offer[0])
    state = fight_on(c, w, act(c, w, "shrine"))
    run = state["play"]["vesper"]["run"]
    assert run["gold"] > 0
    act(c, w, "draft", run["offer"][0])
    store = c.app.state.app.worlds.open(w)
    hero = store.get_character(pc["id"])
    hero.update(hp=1, gold=100)
    core._save_character(store, hero)
    state = act(c, w, "boss")
    for _ in range(42):
        if not state["combat"]:
            break
        state = c.post(f"/api/worlds/{w}/play/cards", json={"move": "end"}).json()
    assert state["character"]["gold"] == 100
    assert state["character"]["hp"] == 1
    assert not state["play"]["vesper"].get("run")
    assert not any(i.get("bell_roll") for i in state["character"]["inventory"])


def test_position_is_ephemeral_and_scoped_to_party_and_room(game):  # noqa: F811
    c, w, pc, dm = game
    friend, _hers, _ = _together(c, w, pc, dm)
    path = f"/api/worlds/{w}/play/vesperfall/position"
    pos = {"x": 422, "y": 295, "abbey": False}
    assert c.post(path, json=pos).json() == {}
    assert friend.post(path, json=pos).json() == {pc["id"]: [422, 295]}
    assert friend.post(path, json={**pos, "abbey": True}).json() == {}
    assert c.post(path, json={**pos, "y": 900}).status_code == 422
    assert friend.post(f"/api/worlds/{w}/play/party/leave").status_code == 200
    assert c.post(path, json=pos).json() == {}
