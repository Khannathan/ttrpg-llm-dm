"""Naval combat: ships fight as card fighters (hull as HP, deck from guns and crew),
pirates and navies at sea, boarding a battered ship turns into a fight with its crew."""

import random

from app.play import naval
from app.play import ships
from app.play.cards import engine as eng
from tests.test_mounts import _put
from tests.test_play import game  # noqa: F401  (fixture)
from tests.test_ships import _strait
from tests.conftest import as_hero
from tests.test_grind import _cards, _store


def test_ship_decks_and_hull():
    row = ships.make("rowboat", "Duck")
    gal = ships.make("galleon", "Crown")
    assert any(c["key"] == "ship:hooks" for c in naval.deck(row, 5))
    big = naval.deck(gal, 5)
    assert sum(c["key"] == "ship:broadside" for c in big) == 6 and any(c["key"] == "ship:chain" for c in big)
    assert any(c["key"] == "ship:volley" for c in big)
    assert naval.hull_of(naval.hp_of(120, 10), 10) == 120
    assert naval.hp_of(250, 10) > naval.hp_of(60, 10)
    rng = random.Random(2)
    kinds = {(naval.roll(rng, 4, [{"name": "The Crown"}]) or {}).get("kind") for _ in range(300)}
    assert {"pirates", "navy", None} <= kinds


def test_pirates_at_sea_then_board(game, monkeypatch):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    line = None
    for town in store.list_entities("settlement"):
        if town["data"].get("hex") and town["data"].get("kind") in ("town", "city"):
            line = _strait(store, town)
            if line:
                break
    store.set_meta("party", {"hex": list(line[0])})
    sheet = store.get_character(pc["id"])
    sheet["gold"] = 5000
    _put(store, sheet)
    client.post(f"/api/worlds/{wid}/play/ships", json={"action": "buy", "kind": "brig", "name": "Kestrel"})
    client.post(f"/api/worlds/{wid}/play/ships", json={"action": "sail"})
    monkeypatch.setattr(naval, "roll", lambda rng, days, wanted: {"kind": "pirates", "day": 1, "specs": [dict(naval.PIRATES[0])]})
    r = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": list(line[6])})
    assert r.status_code == 200, r.text
    state = r.json()
    assert state["combat"] and state["combat"].get("naval", {}).get("kind") == "pirates"
    me = next(f for f in state["combat"]["fighters"] if f["id"] == state["combat"]["me"])
    assert me["name"] == "Kestrel"
    # Batter the pirate down to half, then board.
    play = store.get_meta("play")
    foe = next(f for f in play["combat"]["fighters"] if f["side"] != "party")
    r = client.post(f"/api/worlds/{wid}/play/naval/board", json={"target_id": foe["id"]})
    assert r.status_code == 400
    foe["hp"] = foe["max_hp"] // 3
    store.set_meta("play", play)
    r = client.post(f"/api/worlds/{wid}/play/naval/board", json={"target_id": foe["id"]})
    assert r.status_code == 200, r.text
    combat = r.json()["combat"]
    assert combat and not combat.get("naval")
    assert any("Pirate" in f["name"] for f in combat["fighters"] if f["side"] != "party")
    # The ship took no harm from the boarding switch; its hull is still on the sheet.
    kes = next(s for s in store.get_character(pc["id"])["ships"] if s["name"] == "Kestrel")
    assert 1 <= kes["hull"] <= kes["max_hull"]


def test_naval_defeat_leaves_ships_afloat(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    sheet = store.get_character(pc["id"])
    sheet["ships"] = [dict(ships.make("sloop", "Gull", [0, 0]), active=True)]
    sheet["gold"] = 400
    f = naval.fighter(sheet, "pc")
    battle = eng.start_battle(random.Random(1), [f], naval.foe_specs({"specs": [dict(naval.PIRATES[1])]}))
    battle["naval"] = {"kind": "pirates"}
    battle["fighters"][0]["hp"] = 0
    naval.sync_hulls(battle, [sheet])
    assert sheet["ships"][0]["hull"] == 1
