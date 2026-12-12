"""What standing earns or costs: titles, allies, bounties, shut gates, guards, fines,
quests withheld, the back room of a friendly shop, and haggling."""

from conftest import as_hero

from app.play.hubs import travel as session_travel
from app.play import reputation as rep
from app.play import session
from app.play import shop as shp
from app.rules.dice import Roll

from tests.test_play import far_hex, game, quiet_turn  # noqa: F401  (fixture)


def _store(client, wid):
    return client.app.state.app.worlds.open(wid)


def _set(store, entity_id, affinity):
    """Set how someone sees the player; a town's rulers feel the same (a town's standing is
    pulled toward its rulers')."""
    book = store.get_meta("reputation") or {}
    book[entity_id] = {"affinity": affinity, "notoriety": 20, "history": []}
    ent = store.get_entity(entity_id)
    ruler = ent and ent["kind"] == "settlement" and ent["data"].get("ruling_faction_id")
    if ruler:
        book[ruler] = {"affinity": affinity, "notoriety": 20, "history": []}
    store.set_meta("reputation", book)


def _start(client, wid, pc):
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])
    return _store(client, wid)


def _town_here(store):
    return shp.settlement_here(store)


def test_titles_follow_affinity():
    assert rep.title_for(90) == "Champion of"
    assert rep.title_for(60) == "Sworn ally of"
    assert rep.title_for(30) == "Friend of"
    assert rep.title_for(29) is None


def test_fine_cost_scales_with_ill_will_and_level():
    assert rep.fine_cost(-70, 1) == 140
    assert rep.fine_cost(-70, 21) == 420  # rank 5
    assert rep.fine_cost(-2, 1) == 10  # a floor


def test_sworn_allies_send_help(game, monkeypatch):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    faction = store.list_entities("faction")[0]
    _set(store, faction["id"], 70)
    titles = rep.titles(store)
    assert titles[0]["title"] == f"Sworn ally of {faction['name']}"
    assert rep.allies(store) and "Sworn ally" in rep.standing_brief(store)

    monkeypatch.setattr(rep, "ALLY_ODDS", 1.0)
    dm.turns.append(
        quiet_turn(
            "Bandits leap out.",
            start_combat=True,
            enemies=[{"name": "Bandit", "threat": "minion", "count": 2, "description": "ragged",
                      "attack_name": "a club", "ranged": False}],
        )
    )
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I walk on"}).json()
    told = " ".join(m["text"] for m in state["messages"]) + str(state["combat"])
    assert f"A sworn blade of {faction['name']} joins the fight on your side" in told
    fight = state["combat"]
    if fight:  # the help arrives before anyone strikes, and may win the fight outright
        helper = next(c for c in fight["fighters"] if c["name"].startswith("A sworn blade"))
        assert helper["side"] == "party" and helper["controlled"] == "ai"
    else:
        assert "Victory" in told or "victory" in told
    view = client.get(f"/api/worlds/{wid}/play").json()
    assert view["titles"][0]["faction"] == faction["name"]


def test_bounty_hunters_find_the_wanted(game, monkeypatch):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    faction = store.list_entities("faction")[0]
    _set(store, faction["id"], -75)
    assert rep.wanted_by(store)[0]["id"] == faction["id"]
    monkeypatch.setattr(rep, "BOUNTY_ODDS", 1.0)
    monkeypatch.setattr(session_travel, "roll_encounter", lambda *a, **k: None)
    dm.turns.append(quiet_turn("Steel glints on the road.", start_combat=True))
    state = client.post(
        f"/api/worlds/{wid}/play/travel", json={"hex": list(far_hex(client, wid))}
    ).json()
    travel = next(m for m in state["messages"] if m["kind"] == "travel")
    assert "bounty hunters" in travel["text"] and faction["name"] in travel["text"]
    # The hunters attack (the fight may already be over if they act first and win).
    start = next(m for m in state["messages"] if m["kind"] == "combat" and m["data"].get("event") == "start")
    assert "Bounty hunter" in start["text"] or "Hunt captain" in start["text"]


def test_hostile_towns_shut_their_gates(game, monkeypatch):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    here = store.get_meta("party")["hex"]
    towns = [
        t for t in store.list_entities("settlement")
        if t["data"].get("hex") and t["data"]["hex"] != here
    ]
    monkeypatch.setattr(session_travel, "roll_encounter", lambda *a, **k: None)
    monkeypatch.setattr(rep, "BOUNTY_ODDS", 0.0)  # a hated town also hunts you; not today
    for town in towns:
        store.set_meta("revealed", [*store.get_meta("revealed"), town["data"]["hex"]])
        if client.get(
            f"/api/worlds/{wid}/play/route",
            params={"col": town["data"]["hex"][0], "row": town["data"]["hex"][1]},
        ).status_code == 200:
            break
    else:
        raise AssertionError("no reachable second town")
    _set(store, town["id"], -70)
    dm.turns.append(quiet_turn("The gates stay closed."))
    state = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": town["data"]["hex"]}).json()
    travel = next(m for m in state["messages"] if m["kind"] == "travel")
    assert "gates are shut" in travel["text"]
    assert state["party"]["hex"] != town["data"]["hex"]


def test_the_watch_attacks_the_loathed_once_a_day(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    town = _town_here(store)
    _set(store, town["id"], -85)
    dm.turns.append(quiet_turn("Heads turn in the square."))
    state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I look around"}).json()
    start = next(m for m in state["messages"] if m["kind"] == "combat" and m["data"].get("event") == "start")
    assert "guard" in start["text"].lower() or "crossbow" in start["text"].lower()
    assert any(m["kind"] == "reputation" and "watch" in m["text"] for m in state["messages"])
    assert state["play"]["guards_day"] == state["clock"]["day"]


def test_fines_buy_back_goodwill(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    town = _town_here(store)
    _set(store, town["id"], -70)
    row = next(r for r in client.get(f"/api/worlds/{wid}/play/standing").json() if r["id"] == town["id"])
    assert row["wanted"] and row["fine"]["ready"] and row["fine"]["after"] == -30
    cost = row["fine"]["cost"]

    character = session._require(store)[1]
    character["gold"] = cost - 1
    session._save_character(store, character)
    poor = client.post(f"/api/worlds/{wid}/play/standing/fine", json={"entity_id": town["id"]})
    assert poor.status_code == 400 and "gold" in poor.text

    character["gold"] = cost + 5
    session._save_character(store, character)
    paid = client.post(f"/api/worlds/{wid}/play/standing/fine", json={"entity_id": town["id"]})
    assert paid.status_code == 200, paid.text
    body = paid.json()
    assert body["state"]["character"]["gold"] == 5
    assert rep.standing(store, town["id"])["affinity"] == -30
    again = client.post(f"/api/worlds/{wid}/play/standing/fine", json={"entity_id": town["id"]})
    assert again.status_code == 400 and "recently" in again.text

    # Nothing to settle with people who already like you.
    _set(store, town["id"], 10)
    assert rep.fine_terms(store, town["id"], 1, 1) is None


def test_disliked_givers_offer_no_quests(game):
    from app.play import quests as qst

    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    npc = store.list_entities("npc")[0]
    _set(store, npc["id"], -40)
    from app.play.dm import QuestOffer

    o = QuestOffer(title="Fetch the eggs", giver=npc["name"], summary="Bring eggs.",
                   objectives=["Find eggs"], size="small")
    result = qst.offer(store, o, level=1, turn=1)
    assert result is None
    assert not [q for q in (store.get_meta("quests") or []) if q.get("status") == "offered"]


def test_friends_see_the_back_room(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    town = _town_here(store)
    _set(store, town["id"], 0)
    plain = client.get(f"/api/worlds/{wid}/play/shop").json()
    assert not [i for i in plain["items"] if i.get("source") == "favoured"]
    _set(store, town["id"], 35)
    friendly = [i for i in client.get(f"/api/worlds/{wid}/play/shop").json()["items"] if i.get("source") == "favoured"]
    assert len(friendly) == 1 and friendly[0]["rarity"] == "uncommon"
    _set(store, town["id"], 65)
    trusted = [i for i in client.get(f"/api/worlds/{wid}/play/shop").json()["items"] if i.get("source") == "favoured"]
    assert len(trusted) == 2 and {i["rarity"] for i in trusted} == {"uncommon"}  # shops sell up to uncommon

    character = session._require(store)[1]
    character["gold"] = 100000
    session._save_character(store, character)
    bought = client.post(
        f"/api/worlds/{wid}/play/shop/buy", json={"item_id": trusted[0]["id"]}
    )
    assert bought.status_code == 200, bought.text
    got = [i for i in bought.json()["state"]["character"]["inventory"] if i["name"] == trusted[0]["name"]]
    assert got and "min_affinity" not in got[0]
    left = client.get(f"/api/worlds/{wid}/play/shop").json()["items"]
    assert trusted[0]["id"] not in {i["id"] for i in left}


def _roll(total, natural):
    return Roll("1d20", [natural], [natural], total - natural, total, "")


def test_haggle_outcomes(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    character = session._require(store)[1]
    assert shp.haggle(store, character, _roll(16, 12))["factor"] == shp.HAGGLE_WIN
    try:
        shp.haggle(store, character, _roll(16, 12))
        raise AssertionError("haggled twice in a day")
    except shp.ShopError:
        pass
    shop = shp.get_shop(store)
    shop["haggle"] = None
    shp._save(store, shop)
    assert shp.haggle(store, character, _roll(14, 20))["factor"] == shp.HAGGLE_LOSE  # total decides, not the 20
    shop = shp.get_shop(store)
    shop["haggle"] = None
    shp._save(store, shop)
    assert shp.haggle(store, character, _roll(25, 15))["factor"] == shp.HAGGLE_GREAT


def test_haggle_endpoint_changes_prices_for_the_day(game):
    client, wid, pc, dm = game
    _start(client, wid, pc)
    before = client.get(f"/api/worlds/{wid}/play/shop").json()["terms"]
    assert not before["haggled"]
    res = client.post(f"/api/worlds/{wid}/play/shop/haggle")
    assert res.status_code == 200, res.text
    terms = res.json()["shop"]["terms"]
    assert terms["haggled"] and terms["deal"] in (shp.HAGGLE_WIN, shp.HAGGLE_GREAT, shp.HAGGLE_LOSE)
    assert abs(terms["buy"] - round(before["buy"] * terms["deal"], 3)) < 1e-6
    roll = [m for m in res.json()["state"]["messages"] if m["kind"] == "roll"][-1]
    assert roll["data"]["check"]["label"] == "Persuasion"
    assert client.post(f"/api/worlds/{wid}/play/shop/haggle").status_code == 400
