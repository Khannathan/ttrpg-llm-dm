"""Card fights played through the game, and worlds from before them moved over."""

from tests.test_play import game, quiet_turn  # noqa: F401  (fixture)

BANDIT = {"name": "Bandit", "threat": "standard", "count": 2, "description": "A thug",
          "attack_name": "a club", "ranged": False}  # fmt: skip


def _cards_world(client, wid, pc):
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})


def _fight(client, wid, dm, enemies=None):
    dm.turns.append(quiet_turn("Bandits!", start_combat=True, enemies=enemies or [BANDIT]))
    return client.post(f"/api/worlds/{wid}/play/act", json={"text": "I draw my blade"}).json()


def _me(state):
    return next(f for f in state["combat"]["fighters"] if f["id"] == state["combat"]["me"])


def test_new_heroes_count_hp_on_the_card_scale(game):
    client, wid, pc, _ = game
    assert pc["hp_scale"] == 4


def test_a_world_from_before_card_fights_is_moved_over(game):
    client, wid, pc, _ = game
    _cards_world(client, wid, pc)
    store = client.app.state.app.worlds.open(wid)
    from conftest import as_hero

    from app.play.cards import style
    from app.rules.character import set_hp_scale

    as_hero(pc["id"])

    # Put it back the way an old classic world was: HP x1, the old setting, a dice fight on.
    hero = store.get_character(pc["id"])
    set_hp_scale(hero, 1)
    hero["hp"] = old_hp = hero["max_hp"] // 2
    style._save(store, hero)
    store.set_meta("settings", {**(store.get_meta("settings") or {}), "combat": "classic"})
    store.set_meta(style.SETTLED, None)
    play = store.get_meta("play")
    play.update(mode="combat", combat={"id": "old", "round": 2, "status": "active", "combatants": []})
    store.set_meta("play", play)

    state = client.get(f"/api/worlds/{wid}/play").json()
    assert state["play"]["mode"] == "explore" and state["combat"] is None
    assert "every fight is played with cards" in state["messages"][-1]["text"]
    hero = client.get(f"/api/worlds/{wid}/characters/{pc['id']}").json()
    assert hero["hp_scale"] == 4 and hero["hp"] == old_hp * 4  # same share of health
    assert "combat" not in store.get_meta("settings")


def test_a_card_fight_from_start_to_finish(game):
    client, wid, pc, dm = game
    _cards_world(client, wid, pc)
    state = _fight(client, wid, dm)
    assert state["play"]["mode"] == "combat"
    fight = state["combat"]
    assert fight["kind"] == "cards" and fight["round"] == 1
    me = _me(state)
    assert len(me["hand"]) == 5 and me["actions"] == 3
    foes = [f for f in fight["fighters"] if f["side"] == "foe"]
    assert foes and all(f["intent_text"] for f in foes)
    for _ in range(80):
        if state["play"]["mode"] != "combat":
            break
        me = _me(state)
        card = next((c for c in me["hand"] if c["playable"]), None)
        if card and me["actions"]:
            body = {"move": "play", "uid": card["uid"]}
            if card["target"] in ("foe", "row", "ally"):
                body["target_id"] = card["targets"][0] if card["targets"] else None
            r = client.post(f"/api/worlds/{wid}/play/cards", json=body)
            if r.status_code == 200:
                state = r.json()
                continue
        state = client.post(f"/api/worlds/{wid}/play/cards", json={"move": "end"}).json()
    assert state["play"]["mode"] == "explore" and state["combat"] is None
    texts = [m["text"] for m in state["messages"] if m["kind"] == "combat"]
    assert any(" plays " in t for t in texts)
    end = next(m for m in reversed(state["messages"]) if m["kind"] == "combat" and m["data"].get("event") == "end")
    hero = state["character"]
    if end["data"]["status"] == "victory":
        assert hero["xp"] > 0 and hero["hp"] >= 1
    else:
        assert hero["hp"] == 1


def test_card_moves_are_checked(game):
    client, wid, pc, dm = game
    _cards_world(client, wid, pc)
    _fight(client, wid, dm)
    r = client.post(f"/api/worlds/{wid}/play/cards", json={"move": "play", "uid": "nope"})
    assert r.status_code == 400 and "isn't in your hand" in r.json()["detail"]
    r = client.post(f"/api/worlds/{wid}/play/cards", json={"move": "surrender"})
    assert r.status_code == 400


def test_fleeing_a_card_fight(game):
    client, wid, pc, dm = game
    _cards_world(client, wid, pc)
    _fight(client, wid, dm)
    for _ in range(40):
        state = client.post(f"/api/worlds/{wid}/play/cards", json={"move": "flee"}).json()
        if state["play"]["mode"] != "combat":
            break
    assert state["play"]["mode"] == "explore"


def test_the_belt_uses_up_the_potion(game):
    client, wid, pc, dm = game
    _cards_world(client, wid, pc)
    store = client.app.state.app.worlds.open(wid)
    from app.play import session
    from app.rules import items as itm

    hero = store.get_character(pc["id"])
    potion = itm.add_item(hero, itm.make_item("healing_potion"))
    have = potion["qty"]
    hero["hp"] = 4
    session._save_character(store, hero)
    state = _fight(client, wid, dm)
    assert _me(state)["belt"]
    state = client.post(f"/api/worlds/{wid}/play/cards", json={"move": "belt", "index": 0}).json()
    hero = state["character"]
    left = next((i["qty"] for i in hero["inventory"] if i["id"] == potion["id"]), 0)
    assert left == have - 1
    assert hero["hp"] > 4


def test_the_hand_says_what_each_card_does_and_the_story_waits(game):
    client, wid, pc, dm = game
    _cards_world(client, wid, pc)
    state = _fight(client, wid, dm)
    for c in _me(state)["hand"]:
        assert c["text"] and "why" in c
    r = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I talk"})
    assert r.status_code == 400 and "play your cards" in r.json()["detail"]
