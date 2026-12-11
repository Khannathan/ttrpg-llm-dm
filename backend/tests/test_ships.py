"""Ships: buy at ports, set sail as a fleet, cross water (open ocean only in sea-going
ships), sea trouble (storms, flotsam, beasts), repairs, sailors' wages, shipyards."""

import random

from app.play import naval, ships
from app.play import upkeep
from app.worldgen.hexmap import hex_distance, neighbors
from tests.conftest import as_hero
from tests.test_grind import _cards, _store
from tests.test_mounts import _put
from tests.test_play import game  # noqa: F401  (fixture)


def _strait(store, town):
    """Turn a line of hexes leading away from the town into sea, with land beyond."""
    size = store.get_meta("map_size")
    start = tuple(town["data"]["hex"])
    places = {tuple(e["data"]["hex"]) for k in ("settlement", "poi") for e in store.list_entities(k) if e["data"].get("hex")}
    def walk(line):  # a straight-ish line away from the town, clear of every place
        if len(line) == 7:
            return line
        for n in neighbors(*line[-1], size["cols"], size["rows"]):
            if hex_distance(n, start) == len(line) and n not in places:
                found = walk(line + [n])
                if found:
                    return found
        return None

    line = walk([start])
    if not line:
        return None
    cells = {(c["col"], c["row"]): c for c in store.get_hexes(line)}
    for h in line[1:6]:
        cells[h]["terrain"] = "ocean"
    cells[line[6]]["terrain"] = "plains"
    store.put_hexes(list(cells.values()))
    return line


def test_buy_sail_across_and_go_ashore(game, monkeypatch):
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
    assert line
    store.set_meta("party", {"hex": list(line[0])})
    sheet = store.get_character(pc["id"])
    sheet["gold"] = 5000
    _put(store, sheet)
    view = client.get(f"/api/worlds/{wid}/play/ships").json()
    assert view["port"] and {s["type"] for s in view["for_sale"]} >= {"rowboat", "sloop"}
    r = client.post(f"/api/worlds/{wid}/play/ships", json={"action": "buy", "kind": "rowboat", "name": "Duckling"})
    assert r.status_code == 200, r.text
    assert r.json()["can_sail"] == ""
    r = client.post(f"/api/worlds/{wid}/play/ships", json={"action": "sail"})
    assert r.status_code == 200, r.text
    monkeypatch.setattr(ships, "roll_sea", lambda rng, days: None)
    monkeypatch.setattr(naval, "roll", lambda rng, days, wanted: None)  # no pirates on this crossing
    row = ships.fleet([store.get_character(pc["id"])])
    assert ships.water_cost("ocean", row) is None and ships.water_cost("shallows", row) == 1.0
    # A sloop crosses open ocean (with hired sailors, without the Manpower add-on).
    client.post(f"/api/worlds/{wid}/play/ships", json={"action": "ashore"})
    client.post(f"/api/worlds/{wid}/play/ships", json={"action": "buy", "kind": "sloop", "name": "Gull"})
    gull = next(s for s in client.get(f"/api/worlds/{wid}/play/ships").json()["ships"] if s["name"] == "Gull")
    client.post(f"/api/worlds/{wid}/play/ships", json={"action": "choose", "ship_id": gull["id"]})
    daily = upkeep.daily(store, store.get_character(pc["id"]))
    assert any(x["label"] == "Hired sailors" for x in daily["lines"])
    r = client.post(f"/api/worlds/{wid}/play/ships", json={"action": "sail"})
    assert r.status_code == 200 and r.json()["sailing"]
    r = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": list(line[6])})
    assert r.status_code == 200, r.text
    assert store.get_meta("party")["hex"] == list(line[6])
    gull = next(s for s in store.get_character(pc["id"])["ships"] if s["name"] == "Gull")
    assert gull["hex"] == list(line[6])
    r = client.post(f"/api/worlds/{wid}/play/ships", json={"action": "ashore"})
    assert r.status_code == 200 and not r.json()["sailing"]


def test_sea_trouble_and_repairs():
    rng = random.Random(3)
    seen = {(ships.roll_sea(rng, 5) or {}).get("kind") for _ in range(200)}
    assert {"storm", "flotsam", "beast", None} <= seen
    sheet = {"name": "Y", "gold": 1000, "ships": [ships.make("brig", "Kestrel", [1, 1])]}
    sheet["ships"][0]["active"] = True
    hit = ships.storm([sheet], 0.5)
    assert hit and sheet["ships"][0]["hull"] == 60
    gold = ships.repair(sheet, sheet["ships"][0]["id"], [1, 1])
    assert gold == 60 * ships.REPAIR_GOLD and sheet["ships"][0]["hull"] == 120
    specs = ships.beast_specs({"foe": dict(ships.SEA_BEASTS[2])}, 5)
    assert specs[0]["count"] == 2


def test_a_sea_beast_starts_a_card_fight(game, monkeypatch):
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
    client.post(f"/api/worlds/{wid}/play/ships", json={"action": "buy", "kind": "sloop"})
    client.post(f"/api/worlds/{wid}/play/ships", json={"action": "sail"})
    monkeypatch.setattr(ships, "roll_sea", lambda rng, days: {"kind": "beast", "day": 1, "foe": dict(ships.SEA_BEASTS[0])})
    r = client.post(f"/api/worlds/{wid}/play/travel", json={"hex": list(line[6])})
    assert r.status_code == 200, r.text
    play = store.get_meta("play")
    assert play["mode"] == "combat" or any("Reef shark" in m["text"] for m in store.list_messages())
