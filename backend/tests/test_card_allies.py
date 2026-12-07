"""Card fights, stage 4: companions show their plan, take orders, and friends send help."""

import random

from app.play.cards import decks
from app.play.cards import engine as eng
from app.play.cards import policy
from tests.test_cards import brace, strike
from tests.test_play import game, quiet_turn, recruit  # noqa: F401  (fixture)

BANDITS = [{"name": "Bandit", "threat": "standard", "count": 3}]


def _party(seed=3, specs=None):
    rng = random.Random(seed)
    me = eng.hero("Mira", 60, 60, [brace() for _ in range(10)])
    pal = eng.hero("Oren", 60, 60, [strike(5) for _ in range(6)] + [brace() for _ in range(4)],
                   uid="ally1", controlled="ai")  # fmt: skip
    b = eng.start_battle(rng, [me, pal], specs or BANDITS)
    return b, rng


def _hits_on(b, start, actor):
    return {e["target"] for e in b["log"][start:] if e["type"] == "card" and e["actor"] == actor and e.get("target")}


def test_a_companion_shows_what_it_will_play_and_then_plays_it():
    b, rng = _party()
    view = eng.view(b, "pc")
    pal = next(f for f in view["fighters"] if f["id"] == "ally1")
    assert pal["plan"] and pal["order"] == "free"
    start = len(b["log"])
    eng.end_turn(b, random.Random(0), "pc")
    played = [e["card"] for e in b["log"][start:] if e["type"] == "card" and e["actor"] == "Oren"]
    assert played == [p["card"] for p in pal["plan"]]


def test_focus_keeps_a_companion_on_one_foe():
    b, rng = _party()
    target = eng.foes(b)[2]
    eng.set_order(b, "ally1", "focus", target["id"])
    plan = policy.preview(b, "ally1")
    assert {p["target"] for p in plan if p["target"]} <= {target["id"]}
    start = len(b["log"])
    eng.end_turn(b, rng, "pc")
    assert _hits_on(b, start, "Oren") <= {target["name"]}


def test_a_focus_order_lapses_when_the_foe_falls():
    b, rng = _party()
    target = eng.foes(b)[0]
    eng.set_order(b, "ally1", "focus", target["id"])
    target["hp"] = 0
    policy.preview(b, "ally1")
    assert policy._focus(b, eng.get(b, "ally1")) is None


def test_holding_back_means_no_attacks():
    b, rng = _party()
    eng.set_order(b, "ally1", "hold")
    start = len(b["log"])
    eng.end_turn(b, rng, "pc")
    assert not _hits_on(b, start, "Oren")
    assert any(e["type"] == "card" and e["actor"] == "Oren" and e["card"] == "Brace" for e in b["log"][start:])


def test_orders_are_checked():
    b, _ = _party()
    for bad in (("pc", "hold", None), ("ally1", "charge", None), ("ally1", "focus", "ally1"), ("ally1", "focus", None)):
        try:
            eng.set_order(b, *bad)
        except eng.CardError:
            continue
        raise AssertionError(f"{bad} should be refused")


def test_a_faction_helper_is_extra_help_not_a_reason_for_more_foes():
    rng = random.Random(1)
    alone = eng.start_battle(random.Random(1), [eng.hero("Mira", 40, 40, [strike()] * 10)], BANDITS)
    helped = eng.start_battle(rng, [eng.hero("Mira", 40, 40, [strike()] * 10)], BANDITS,
                              helpers=[decks.helper("A sworn blade of the Wardens", 1)])  # fmt: skip
    assert len(eng.foes(helped)) == len(eng.foes(alone))
    blade = eng.get(helped, "help1")
    assert blade["controlled"] == "ai" and len(blade["hand"]) == 5 and blade["max_hp"] >= 30
    assert any(e["type"] == "reinforcement" for e in helped["log"])


def test_orders_through_the_game(game):
    client, wid, pc, dm = game
    client.patch(f"/api/worlds/{wid}/settings", json={"combat": "cards"})
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    recruit(client, wid)
    dm.turns.append(quiet_turn("Bandits!", start_combat=True, enemies=[
        {"name": "Bandit", "threat": "standard", "count": 2, "description": "A thug",
         "attack_name": "a club", "ranged": False}]))  # fmt: skip
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I draw my blade"}).json()
    pal = next(f for f in state["combat"]["fighters"] if f["side"] == "party" and f["controlled"] == "ai")
    assert "plan" in pal
    foe_id = next(f["id"] for f in state["combat"]["fighters"] if f["side"] == "foe")
    r = client.post(f"/api/worlds/{wid}/play/combat/order", json={"ally_id": pal["id"], "order": "focus", "target_id": foe_id})
    assert r.status_code == 200, r.text
    pal = next(f for f in r.json()["combat"]["fighters"] if f["id"] == pal["id"])
    assert pal["order"] == "focus" and pal["focus_id"] == foe_id
    r = client.post(f"/api/worlds/{wid}/play/combat/order", json={"ally_id": "pc", "order": "hold"})
    assert r.status_code == 400
