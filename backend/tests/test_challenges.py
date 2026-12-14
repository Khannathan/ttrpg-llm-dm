"""Rework stage 11: skill checks played as short challenges with the hero's deck."""

from app.play import challenge as chl
from app.play.cards import decks
from tests.balance import hero
from tests.test_play import game  # noqa: F401  (fixture)


def _hero(role="martial", rank=3):
    s = hero(role, rank)
    s.setdefault("id", "pc:x")
    s.setdefault("name", "Ilse")
    return s


def _run(check, s, bonus=0, seed=1):
    ch = chl.start(check, s, decks.build_deck(s), bonus, seed)
    while not ch["done"]:
        chl.play_round(ch, chl.best_pick(ch))
    return ch


def test_cards_count_by_their_ability():
    assert chl.ability_of("Athletics") == "STR" and chl.ability_of("wisdom") == "WIS"
    assert chl.points({"ability": "STR", "cost": 1}, "STR") == 3
    assert chl.points({"ability": "STR", "cost": 2, "upgraded": True}, "STR") == 5
    assert chl.points({"ability": "CON", "cost": 1}, "STR") == 1  # same kind: body
    assert chl.points({"ability": "INT", "cost": 1}, "STR") == 0
    assert chl.target(15) == 23


def test_a_challenge_runs_three_rounds_of_four_cards_one_played():
    s = _hero()
    ch = chl.start({"skill": "athletics", "label": "Athletics", "dc": 40, "mode": "normal"}, s, decks.build_deck(s), 0, 3)
    assert len(ch["hand"]) == 4 + chl.bonus_cards(s, "Athletics")
    try:
        chl.play_round(ch, [c["uid"] for c in ch["hand"][:2]])
        raise AssertionError("two cards should be refused")
    except chl.ChallengeError:
        pass
    for _ in range(3):
        chl.play_round(ch, chl.best_pick(ch))
    assert ch["done"] and ch["success"] is False and ch["round"] == 3
    adv = chl.start({"skill": "x", "label": "Arcana", "dc": 10, "mode": "advantage"}, s, decks.build_deck(s), 0, 3)
    assert len(adv["hand"]) == 5 + chl.bonus_cards(s, "Arcana")


def test_a_deck_built_for_the_check_passes_more():
    s = _hero("martial")
    strong = sum(_run({"skill": "a", "label": "Athletics", "dc": 15, "mode": "normal"}, s, 2, k)["success"] for k in range(30))
    weak = sum(_run({"skill": "a", "label": "Arcana", "dc": 15, "mode": "normal"}, s, 2, k)["success"] for k in range(30))
    assert strong > weak
    easy = sum(_run({"skill": "a", "label": "Perception", "dc": 10, "mode": "normal"}, s, 2, k)["success"] for k in range(30))
    hard = sum(_run({"skill": "a", "label": "Perception", "dc": 20, "mode": "normal"}, s, 2, k)["success"] for k in range(30))
    assert easy > hard


def test_the_stake_depends_on_the_scene():
    s = _hero()
    assert chl.stake("Athletics", s)["kind"] == "hp"
    assert chl.stake("Persuasion", s)["kind"] == "gold"
    assert chl.stake("History", s)["kind"] == "time"


def test_failing_costs_the_stake(game):  # noqa: F811
    client, wid, pc, dm = game
    from tests.test_play import quiet_turn

    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    dm.turns.append(quiet_turn("The guard folds his arms.", needs_check=True,
                               check={"skill": "Persuasion", "dc": 60, "reason": "talk your way in", "mode": "normal"}))  # fmt: skip
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I talk to the guard"}).json()
    stake = state["play"]["pending_check"]["stake"]
    assert stake["kind"] == "gold"
    store = client.app.state.app.worlds.open(wid)
    hero_ = store.get_character(pc["id"])
    hero_["gold"] = 500
    from app.play import session

    session._save_character(store, hero_)
    assert client.post(f"/api/worlds/{wid}/play/act", json={"text": "wait"}).status_code == 200  # no challenge yet
    dm.turns.append(quiet_turn("The guard folds his arms.", needs_check=True,
                               check={"skill": "Persuasion", "dc": 60, "reason": "talk your way in", "mode": "normal"}))  # fmt: skip
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I talk to the guard"})
    client.post(f"/api/worlds/{wid}/play/roll")
    assert client.post(f"/api/worlds/{wid}/play/act", json={"text": "never mind"}).status_code == 400
    dm.turns.append(quiet_turn("He shakes his head."))
    for _ in range(3):
        state = client.post(f"/api/worlds/{wid}/play/challenge", json={"cards": []}).json()
    assert state["play"]["challenge"] is None
    assert state["character"]["gold"] == 500 - stake["amount"]



def test_cards_decide_more_than_luck():
    """Cards of the check's ability beat an empty hand; disadvantage lowers the odds."""
    s = _hero("martial")
    check = {"skill": "a", "label": "Athletics", "dc": 15, "mode": "normal"}
    played = sum(_run(check, s, 2, k)["success"] for k in range(60))
    bare = 0
    for k in range(60):
        ch = chl.start(check, s, decks.build_deck(s), 2, k)
        while not ch["done"]:
            chl.play_round(ch, [])
        bare += ch["success"]
    worse = sum(_run({**check, "mode": "disadvantage"}, s, 2, k)["success"] for k in range(60))
    assert played > bare + 10
    assert worse <= played
