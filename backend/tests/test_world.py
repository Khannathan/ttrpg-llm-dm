import pytest
"""The living world: ticks on rest, wars, towns, news, the codex, and Pass time."""

from conftest import as_hero
from app.play import clock

import random

from app.play import session
from app.play import shop as shp
from app.play import world as wld

from tests.test_play import game, quiet_turn  # noqa: F401  (fixture)


def _store(client, wid):
    return client.app.state.app.worlds.open(wid)


def _start(client, wid, pc):
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])
    return _store(client, wid)


def _configure(store, **kw):
    store.set_meta("settings", {**(store.get_meta("settings") or {}), **kw})


def _two_factions(store):
    factions = store.list_entities("faction")
    while len(factions) < 2:
        store.put_entity("faction", f"The Ferrymen {len(factions)}", {"name": "The Ferrymen", "kind": "guild"})
        factions = store.list_entities("faction")
    return factions[0]["id"], factions[1]["id"]


def _advance(store, days):
    clock = store.get_meta("clock") or {"day": 1}
    clock["day"] = int(clock.get("day", 1)) + days
    store.set_meta("clock", clock)


def test_state_is_built_from_the_world(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    w = wld.state(store)
    assert set(w["factions"]) == {f["id"] for f in store.list_entities("faction")}
    assert set(w["towns"]) == {t["id"] for t in store.list_entities("settlement")}
    assert all(1 <= f["power"] <= 10 for f in w["factions"].values())
    assert all(1 <= t["prosperity"] <= 5 and t["status"] == "standing" for t in w["towns"].values())
    # Old worlds have no pace setting: they get the defaults.
    assert wld.settings(store) == {"world_pace": "normal", "offscreen_fall": False}


def test_a_still_world_never_changes(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    _configure(store, world_pace="still")
    _advance(store, 30)
    assert wld.tick(store, random.Random(1), days=30) == []


def test_a_busy_world_makes_news_wars_and_codex_entries(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    _configure(store, world_pace="fast")
    kinds = set()
    for seed in range(4):
        _advance(store, 30)
        kinds |= {n["kind"] for n in wld.tick(store, random.Random(seed), days=30)}
    assert {"rivalry", "bandits"} & kinds and len(kinds) >= 4
    news = wld.news(store)
    assert news and all(n["text"] and n["day"] >= 1 for n in news)
    assert len(news) <= wld.NEWS_KEPT + 60
    # Somebody's codex entry now has a Recent events section, and the old text is a revision.
    touched = {eid for n in news for eid in n["about"]}
    entries = [e for e in store.list_lore(include_undiscovered=True) if e.get("entity_id") in touched]
    assert any("## Recent events" in e["body"] for e in entries)
    revised = next(e for e in entries if "## Recent events" in e["body"])
    assert store.lore_revisions(revised["id"])
    assert revised["body"].split("## Recent events")[1].count("\n- ") <= wld.CODEX_LINES
    # Without the setting, no town is razed and no one dies.
    assert not any(n["kind"] in ("razed", "death") for n in news)
    assert all(t["status"] == "standing" for t in wld.state(store)["towns"].values())


def test_wars_besiege_and_take_towns(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    a, b = _two_factions(store)
    towns = store.list_entities("settlement")
    w = wld.state(store)
    w["factions"][a]["power"], w["factions"][b]["power"] = 10, 7  # a clearly stronger attacker, so its battles become sieges
    for i, t in enumerate(towns):  # the defender holds one town, so its sieges land there
        w["towns"][t["id"]]["controller"] = b if i == 0 else a
    w["wars"] = [{"a": a, "b": b, "since": 1}]
    store.set_meta("world", w)
    _configure(store, world_pace="fast")
    seen = []
    for seed in range(30):
        _advance(store, 5)
        seen += wld.tick(store, random.Random(seed), days=5)
        if any(n["kind"] == "capture" for n in seen):
            break
    kinds = [n["kind"] for n in seen]
    assert "siege" in kinds and "capture" in kinds
    taken = next(n for n in seen if n["kind"] == "capture")
    town = store.get_entity(taken["about"][0])
    assert town["data"]["ruling_faction_id"] in (a, b)
    assert wld.overview(store)["towns"]


def test_besieged_towns_cost_more_and_roads_get_worse(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    town = shp.settlement_here(store)
    before = client.get(f"/api/worlds/{wid}/play/shop").json()
    w = wld.state(store)
    day = (store.get_meta("clock") or {"day": 1})["day"]
    w["towns"][town["id"]]["effects"] = [{"kind": "siege", "until": day + 3, "by": None}]
    store.set_meta("world", w)
    after = client.get(f"/api/worlds/{wid}/play/shop").json()
    assert after["terms"]["buy"] > before["terms"]["buy"]
    assert "a siege" in after["terms"]["conditions"]
    shelves = [i for i in after["items"] if i.get("source") == "shop"]
    assert len(shelves) < len([i for i in before["items"] if i.get("source") == "shop"])
    rid = town["data"].get("region_id")
    if rid:
        from app.play import lands

        with pytest.MonkeyPatch.context() as mp:  # a ruler's patrols may cancel it out
            mp.setattr(lands, "patrols", lambda f: 0)
            assert wld.danger_bonus(store).get(rid, 0) >= 1
    dm.turns.append(quiet_turn("The walls are manned."))
    client.post(f"/api/worlds/{wid}/play/act", json={"text": "I look around"})
    assert "WORLD NEWS" in dm.prompts[-1] and "a siege" in dm.prompts[-1]
    # It lifts when its days are up.
    _advance(store, 4)
    assert wld.price_factor(store, town) == 1.0


def test_offscreen_fall_razes_towns_but_spares_the_player(game, monkeypatch):
    client, wid, pc, dm = game
    monkeypatch.setattr(wld, "RAZE_ODDS", 1.0)
    store = _start(client, wid, pc)
    here = shp.settlement_here(store)
    a, b = _two_factions(store)
    _configure(store, world_pace="fast", offscreen_fall=True)
    w = wld.state(store)
    w["factions"][a]["power"], w["factions"][b]["power"] = 10, 9
    day = (store.get_meta("clock") or {"day": 1})["day"]
    for tid, t in w["towns"].items():
        t["controller"] = b
        t["prosperity"] = 1
        t["effects"] = [{"kind": "siege", "until": day + 30, "by": a}]
    w["wars"] = [{"a": a, "b": b, "since": 1}]
    store.set_meta("world", w)
    news = []
    for seed in range(20):
        _advance(store, 3)
        news += wld.tick(store, random.Random(seed), days=3, here_id=here["id"])
        if any(n["kind"] == "razed" for n in news):
            break
    razed = [n for n in news if n["kind"] == "razed"]
    assert razed, [n["text"] for n in news]
    gone = store.get_entity(razed[0]["about"][0])
    assert gone["id"] != here["id"] and gone["data"]["status"] == "ruined"
    assert wld.state(store)["towns"][here["id"]]["status"] != "ruined"
    dead = [n for n in store.list_entities("npc") if n["data"].get("settlement_id") == gone["id"]]
    assert all(n["data"]["status"] == "dead" for n in dead)


def test_the_clock_ticks_the_world(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    _configure(store, world_pace="fast")
    ticker = client.app.state.app.ticker
    ticker.rng = random.Random(4)  # a week with news in it, every run
    for _ in range(6):  # six real hours, as the background clock would run them
        ticker.run(wid, clock.REAL_SECONDS_PER_DAY)
    state = client.get(f"/api/worlds/{wid}/play").json()
    assert state["clock"]["day"] == 7
    assert wld.state(store)["ticked_day"] == 7
    news = [m for m in state["messages"] if m["kind"] == "news"]
    assert news and news[-1]["text"].startswith("News of the world")
    board = client.get(f"/api/worlds/{wid}/play/world").json()
    assert board["news"] and board["day"] == 7 and board["settings"]["world_pace"] == "fast"


def test_pass_time_rests_charges_lodging_and_moves_the_clock(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    _configure(store, world_pace="slow")
    character = session._require(store)[1]
    character["hp"] = 1
    character["gold"] = 50
    session._save_character(store, character)
    state = client.post(f"/api/worlds/{wid}/play/pass-time", json={"days": 5}).json()
    assert state["clock"]["day"] == 6
    assert state["character"]["hp"] == state["character"]["max_hp"]
    assert state["character"]["gold"] == 45
    rest = [m for m in state["messages"] if m["kind"] == "rest"][-1]
    assert "5 days" in rest["text"]
    assert not dm.prompts  # no DM call
    character = session._require(store)[1]
    character["gold"] = 2
    session._save_character(store, character)
    poor = client.post(f"/api/worlds/{wid}/play/pass-time", json={"days": 5})
    assert poor.status_code == 400 and "gold" in poor.text
    assert client.post(f"/api/worlds/{wid}/play/pass-time", json={"days": 30}).status_code == 422


def test_ruined_towns_have_no_market_or_recruits(game):
    client, wid, pc, dm = game
    store = _start(client, wid, pc)
    here = shp.settlement_here(store)
    store.put_entity("settlement", here["name"], {**here["data"], "status": "ruined"}, entity_id=here["id"])
    shop = client.get(f"/api/worlds/{wid}/play/shop")
    assert shop.status_code == 400 and "Nothing is left" in shop.text
    assert client.post(f"/api/worlds/{wid}/play/companion/find").status_code == 400
    assert client.post(f"/api/worlds/{wid}/play/pass-time", json={"days": 1}).status_code == 400
