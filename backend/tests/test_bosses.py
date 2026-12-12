"""World bosses: a lair in every region and 1-3 world bosses, placed by the code, named once
by the model; a big card fight with no DM call, a trophy for every hero, and a lair that
stands empty for a while after its boss falls."""

import random
import time

from app.play import bosses, grind, loot
from app.play.cards import foes as foe_
from tests.conftest import as_hero
from tests.test_grind import _cards, _count_llm, _play_out, _stand_on, _store, _sturdy
from tests.test_play import game  # noqa: F401  (fixture)


def test_every_region_has_a_lair_and_the_world_has_world_bosses(game):
    client, wid, _, _ = game
    store = _store(client, wid)
    found = bosses.compute(store)
    assert found == bosses.compute(store)  # the same every time
    regional = [b for b in found if not b["world"]]
    world = [b for b in found if b["world"]]
    regions = store.list_entities("region")
    assert len(regional) == len({b["region_id"] for b in regional}) <= len(regions)
    assert 1 <= len(world) <= bosses.MAX_WORLD
    assert all(b["level"] == 100 for b in world)
    spots = {tuple(s["hex"]) for s in grind.compute(store)}
    cells = {(c["col"], c["row"]): c for c in store.all_hexes()}
    lairs = [tuple(b["hex"]) for b in found]
    assert len(set(lairs)) == len(lairs)  # one boss per lair
    for b in found:
        cell = cells[tuple(b["hex"])]
        assert cell["terrain"] not in grind.NO_SPOT and not cell["feature_id"]
        assert tuple(b["hex"]) not in spots and cell["region_id"] == b["region_id"]
        _, hi = grind.band(b["danger"])
        assert b["world"] or b["level"] == min(100, hi + 2)
        assert b["name"] and b["title"] and b["description"] and b["attack_name"] and b["alive"]


def test_the_model_names_the_bosses_once_and_the_codex_has_them(game):
    client, wid, _, _ = game
    store = _store(client, wid)
    named = store.get_world_meta("world_bosses")
    assert named
    found = {b["id"]: b for b in bosses.compute(store)}
    for bid, n in named.items():
        assert found[bid]["name"] == n["name"]
    pages = [e for e in store.list_lore() if e["category"] == "boss"]
    assert {p["title"] for p in pages} == {b["name"] for b in found.values()}


def test_a_boss_has_many_times_a_bosss_hp():
    rng = random.Random(1)
    plain = foe_.build({"name": "X", "threat": "boss", "traits": []}, "e1", 10, 1.0, "normal", rng)
    big = foe_.build({"name": "X", "threat": "boss", "traits": [], "hp_mult": bosses.WORLD_HP}, "e1", 10, 1.0, "normal", rng)
    assert big["hp"] == round(plain["hp"] * bosses.WORLD_HP)


def test_a_trophy_is_at_least_the_floor():
    rng = random.Random(3)
    order = [r for r, _ in loot.RARITY_ODDS]
    for _ in range(50):
        item = loot.trophy(rng, 20, "h1", "epic", {"name": "Old Wyrm", "attack_name": "a bite"})
        assert order.index(item["rarity"]) >= order.index("epic")
        assert item["level"] >= 20  # a rarity can ask for a higher level


def test_a_boss_fight_never_calls_the_dm_drops_a_trophy_and_empties_the_lair(game, monkeypatch):
    client, wid, pc, dm = game
    _cards(client, wid, pc)
    _sturdy(client, wid, pc)
    store = _store(client, wid)
    boss = min((b for b in bosses.compute(store) if not b["world"]), key=lambda b: b["level"])
    _stand_on(client, wid, pc, boss)
    lair = client.get(f"/api/worlds/{wid}/play/grind").json()["lair"]
    assert lair["id"] == boss["id"] and lair["alive"]
    before = len(store.get_character(pc["id"]).get("inventory") or [])
    calls = _count_llm(monkeypatch, dm)
    state = client.post(f"/api/worlds/{wid}/play/boss/fight").json()
    battle = store.get_meta("play")["combat"]
    assert battle["world_boss"]["id"] == boss["id"] and battle["level"] == boss["level"]
    foes = [f for f in battle["fighters"] if f["side"] == "foe"]
    assert [f["name"] for f in foes] == [boss["name"]]
    state = _play_out(client, wid, state)
    assert calls == []
    assert state["messages"][-1]["data"].get("stock")
    assert any(m["data"].get("slain") for m in state["messages"])
    inv = store.get_character(pc["id"]).get("inventory") or []
    assert len(inv) > before
    order = [r for r, _ in loot.RARITY_ODDS] + ["unique"]
    assert any(order.index(i.get("rarity", "common")) >= order.index("rare") for i in inv)
    again = bosses.get(store, boss["id"])
    assert not again["alive"] and again["back_at"]
    r = client.post(f"/api/worlds/{wid}/play/boss/fight")
    assert r.status_code == 400 and "empty" in r.json()["detail"]
    # A day later something new claims the lair.
    bosses.slain(store, boss["id"], when=time.time() - bosses.REGION_RESPAWN - 1)
    assert bosses.get(store, boss["id"])["alive"]


def test_no_lair_no_fight(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    lairs = {tuple(b["hex"]) for b in bosses.compute(store)}
    free = next(c for c in store.all_hexes() if (c["col"], c["row"]) not in lairs)
    store.set_meta("party", {"hex": [free["col"], free["row"]]})
    assert client.post(f"/api/worlds/{wid}/play/boss/fight").status_code == 400


def test_the_map_shows_seen_lairs(game):
    client, wid, _, _ = game
    store = _store(client, wid)
    boss = bosses.compute(store)[0]
    store.set_meta("revealed", [boss["hex"]])
    data = client.get(f"/api/worlds/{wid}/map").json()
    assert [b["id"] for b in data["bosses"]] == [boss["id"]]
