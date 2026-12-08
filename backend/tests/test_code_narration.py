"""Routine moments the game writes itself: return trips and ordinary fight endings."""

import random

from conftest import as_hero

from app.play import combat as cmb
from app.play import narrate as nar
from app.play import reputation as rep
from app.play import session
from app.rules.dice import Dice
from tests.test_play import game, quiet_turn, sheet  # noqa: F401  (the fixture)


def foe(name, threat="minion", out="", hp=0):
    return cmb.Combatant(
        id=name, name=name, side="enemy", hp=hp, max_hp=5, ac=10, attack_bonus=2,
        damage="1d4", attack_name="a club", init_bonus=0, threat=threat, out=out,
    )  # fmt: skip


class Fight:
    def __init__(self, status, *foes):
        self.status = status
        self.combatants = list(foes)


# ---- the lines ---------------------------------------------------------------------------


def test_foes_read_as_a_phrase():
    assert nar.plural("Wolf") == "Wolves" and nar.plural("Giant spider") == "Giant spiders"
    assert nar.plural("Ash fly") == "Ash flies" and nar.plural("Marsh witch") == "Marsh witches"
    assert nar.plural("Bogman") == "Bogmen"
    fight = Fight("victory", foe("Bandit 1"), foe("Bandit 2"), foe("Hound"))
    assert nar.foe_phrase(fight) == "the bandits and the hound"


def test_foe_kind_picks_fitting_lines():
    assert nar.foe_kind(["Grey wolf", "Wolf"]) == "beast"
    assert nar.foe_kind(["Restless skeleton"]) == "undead"
    assert nar.foe_kind(["Road bandit", "Cutthroat"]) == "people"
    assert nar.foe_kind(["Glimmerkin"]) == "other"


def test_stock_aftermath_lines():
    rng = random.Random(1)
    win = nar.aftermath_line(rng, Fight("victory", foe("Wolf 1"), foe("Wolf 2", out="fled", hp=3)))
    assert "the wolves" in win and ("got away" in win or "fled" in win)
    lost = nar.aftermath_line(rng, Fight("defeat", foe("Bandit")))
    assert "the bandit" in lost.lower()
    ran = nar.aftermath_line(rng, Fight("fled", foe("Bandit")))
    assert "the bandit" in ran


def test_which_fights_get_the_dm():
    plain = Fight("victory", foe("Rat 1"), foe("Rat 2"))
    assert not nar.aftermath_needs_dm(plain, False, [], [1, 1])
    assert nar.aftermath_needs_dm(Fight("victory", foe("Rat"), foe("Rat king", "boss")), False, [], None)
    assert nar.aftermath_needs_dm(Fight("victory", foe("Bandit", out="surrendered", hp=2)), False, [], None)
    assert nar.aftermath_needs_dm(Fight("defeat", foe("Bandit")), True, [], None)
    assert not nar.aftermath_needs_dm(Fight("defeat", foe("Bandit")), False, [], None)
    quest = {"title": "Clear the cellar", "summary": "", "objectives": [{"text": "Kill the rats", "done": False}]}
    assert nar.aftermath_needs_dm(plain, False, [quest], None)
    there = {"title": "Errand", "summary": "", "objectives": [], "marker": {"hex": [4, 5]}}
    assert nar.aftermath_needs_dm(plain, False, [there], [4, 5])
    assert not nar.aftermath_needs_dm(plain, False, [there], [1, 1])


# ---- in play -----------------------------------------------------------------------------


def spy_on(dm):
    asked = []
    real = dm.generate_json

    async def spy(role, schema, messages, *, temperature=None):
        asked.append(schema.__name__)
        return await real(role, schema, messages, temperature=temperature)

    dm.generate_json = spy
    return asked


def test_first_arrival_gets_a_short_scene_and_return_trips_none(game, monkeypatch):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])
    store = client.app.state.app.worlds.open(wid)
    home = store.get_meta("party")["hex"]
    monkeypatch.setattr(session, "roll_encounter", lambda *a, **k: None)
    monkeypatch.setattr(rep, "BOUNTY_ODDS", 0.0)
    for town in store.list_entities("settlement"):
        h = town["data"].get("hex")
        if not h or h == home:
            continue
        store.set_meta("revealed", [*store.get_meta("revealed"), h])
        if client.get(f"/api/worlds/{wid}/play/route", params={"col": h[0], "row": h[1]}).status_code == 200:
            break
    else:
        raise AssertionError("no reachable second town")

    asked = spy_on(dm)
    state = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": h}).json()
    # The town's people are written on this first visit, then a short scene: no full DM turn.
    assert [a for a in asked if a != "StorySummary"] == ["NPCList", "Scene"]
    assert not store.get_entity(town["id"])["data"].get("npcs_pending")
    assert [n for n in store.list_entities("npc") if n["data"].get("settlement_id") == town["id"]]
    assert state["messages"][-1]["kind"] == "dm"
    assert state["play"]["suggestions"]  # the game still offers a lead

    asked.clear()
    state = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": home}).json()
    back = state["messages"][-1]
    assert back["kind"] == "travel" and "day" in back["text"].lower()
    assert [a for a in asked if a != "StorySummary"] == []  # the start town counts as visited

    state = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": h}).json()
    assert [a for a in asked if a != "StorySummary"] == []  # and so does the town seen once


def test_an_ordinary_fight_ends_without_a_dm_call(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    rat = {"name": "Cellar rat", "threat": "minion", "count": 1, "description": "", "attack_name": "", "ranged": False}
    dm.turns.append(quiet_turn("A rat!", start_combat=True, enemies=[rat]))
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I kick the crate"}).json()
    asked = spy_on(dm)
    for _ in range(60):
        if state["play"]["mode"] == "explore":
            break
        target = next(c["id"] for c in state["combat"]["combatants"] if c["side"] == "enemy" and c["hp"] > 0)
        state = client.post(f"/api/worlds/{wid}/play/combat", json={"action": "attack", "target_id": target}).json()
    assert state["play"]["mode"] == "explore"
    assert "Aftermath" not in asked and "PartyAftermath" not in asked
    last = [m for m in state["messages"] if m["kind"] != "loot"][-1]
    assert last["kind"] == "dm" and last["data"].get("stock")


def test_a_boss_fight_still_gets_the_dm(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])
    store = client.app.state.app.worlds.open(wid)
    play = session.get_play(store)
    character = store.get_character(pc["id"])
    boss = {"name": "Ogre chief", "threat": "boss", "count": 1, "description": "Big",
            "attack_name": "a great maul", "ranged": False}  # fmt: skip
    fight = cmb.start_combat(Dice(random.Random(2)), sheet(level=41, hp=200, max_hp=200), [boss])
    for c in fight.combatants:
        if c.side == "enemy":
            c.hp = 0
    fight.status = "victory"
    asked = spy_on(dm)
    client.portal.call(session._end_combat, dm, store, play, character, fight, Dice(random.Random(1)))
    assert "Aftermath" in asked
