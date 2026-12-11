"""Grinding while you're away: the game fights at a grind spot once every player has gone,
at half pace, for up to 12 hours, only while the server is on, never letting a hero die."""

import pytest

from app.play import away, grind
from tests.conftest import as_hero
from tests.test_grind import _cards, _stand_on, _store, _sturdy
from tests.test_play import game  # noqa: F401  (fixture)

T0 = 1_800_000_000.0


@pytest.fixture
def spot_here(game, monkeypatch):
    client, wid, pc, dm = game
    _cards(client, wid, pc)
    _sturdy(client, wid, pc)
    spot = min(grind.compute(_store(client, wid)), key=lambda s: s["level"])
    _stand_on(client, wid, pc, spot)
    return client, wid, pc, spot


def _ticks(store, adventure, start, end, step=60):
    """The ticker, every minute (a longer gap would read as the server being off)."""
    t = start
    while t <= end:
        away.tick(store, adventure, present=False, now=t, rng=_rng())
        t += step


def _rng():
    import random

    return random.Random(4)


def test_the_party_must_be_strong_enough_to_be_left(spot_here, monkeypatch):
    client, wid, pc, spot = spot_here
    monkeypatch.setattr(grind, "OFFLINE_FACTOR", 50.0)
    r = client.post(f"/api/worlds/{wid}/play/away")
    assert r.status_code == 400 and "card power" in r.json()["detail"]
    monkeypatch.setattr(grind, "OFFLINE_FACTOR", 0.25)
    r = client.post(f"/api/worlds/{wid}/play/away")
    assert r.status_code == 200, r.text
    run = r.json()["play"]["away"]
    assert run["status"] == "active" and run["spot"] == spot["id"] and not run["began"]
    assert client.post(f"/api/worlds/{wid}/play/away").status_code == 400  # already set
    assert wid in client.app.state.app.ticker.background if client.app.state.app.ticker else True


def _leave(client, wid, monkeypatch):
    monkeypatch.setattr(grind, "OFFLINE_FACTOR", 0.25)
    assert client.post(f"/api/worlds/{wid}/play/away").status_code == 200


def test_fights_come_every_four_minutes_once_everyone_has_gone(spot_here, monkeypatch):
    client, wid, pc, spot = spot_here
    _leave(client, wid, monkeypatch)
    store = _store(client, wid)
    as_hero(pc["id"])
    xp0 = store.get_character(pc["id"])["xp"]
    assert not away.tick(store, pc["id"], present=True, now=T0)  # still here: waits
    away.tick(store, pc["id"], present=False, now=T0)
    for minute in range(1, 61):
        away.tick(store, pc["id"], present=False, now=T0 + minute * 60, rng=_rng())
    run = store.get_meta("play")["away"]
    assert run["fights"] == 3600 // away.FIGHT_EVERY_S
    assert run["won"] == run["fights"] and run["xp"] > 0
    hero = store.get_character(pc["id"])
    assert hero["xp"] == xp0 + run["xp"] and hero["hp"] > 0
    assert store.get_meta("play")["mode"] != "combat"  # nothing left open in the story


def test_server_off_time_does_not_count_and_twelve_hours_is_the_most(spot_here, monkeypatch):
    client, wid, pc, spot = spot_here
    _leave(client, wid, monkeypatch)
    store = _store(client, wid)
    as_hero(pc["id"])
    away.tick(store, pc["id"], present=False, now=T0)
    away.tick(store, pc["id"], present=False, now=T0 + 60)
    away.tick(store, pc["id"], present=False, now=T0 + 3 * 3600)  # three hours off
    run = store.get_meta("play")["away"]
    assert run["fights"] == 0 and run["until"] > T0 + away.MAX_HOURS * 3600
    # Ticks every 4 minutes for 13 hours: it ends at 12 hours of the server being on.
    t = T0 + 3 * 3600
    while run["status"] == "active" and t < T0 + 20 * 3600:
        t += 60
        away.tick(store, pc["id"], present=False, now=t, rng=_rng())
        run = store.get_meta("play")["away"]
    assert run["status"] == "done"
    assert run["fights"] <= away.MAX_HOURS * 3600 // away.FIGHT_EVERY_S


def test_it_never_lets_a_hero_die_and_stops_below_a_quarter(spot_here, monkeypatch):
    client, wid, pc, spot = spot_here
    _leave(client, wid, monkeypatch)
    store = _store(client, wid)
    as_hero(pc["id"])
    sheet = store.get_character(pc["id"])
    sheet["hp"] = int(sheet["max_hp"] * 0.2)
    gold = sheet["gold"]
    keep = {k: v for k, v in sheet.items() if k not in ("id", "owner", "name", "created_at")}
    store.put_character(sheet["name"], keep, owner=sheet["owner"], character_id=sheet["id"])
    _ticks(store, pc["id"], T0, T0 + away.FIGHT_EVERY_S + 60)
    run = store.get_meta("play")["away"]
    assert run["status"] == "done" and run["fights"] == 0 and "quarter" in run["reason"]
    assert store.get_character(pc["id"])["gold"] == gold


def test_a_lost_fight_ends_the_run_with_everyone_on_a_quarter(spot_here, monkeypatch):
    from app.play.cards import engine as ceng

    client, wid, pc, spot = spot_here
    _leave(client, wid, monkeypatch)

    def lose(battle, rng):
        for f in ceng.party(battle):
            f["hp"] = 0
        battle["status"] = "defeat"

    monkeypatch.setattr(ceng, "advance", lose)
    store = _store(client, wid)
    as_hero(pc["id"])
    gold = store.get_character(pc["id"])["gold"]
    _ticks(store, pc["id"], T0, T0 + 2 * away.FIGHT_EVERY_S)
    run = store.get_meta("play")["away"]
    assert run["status"] == "done" and run["fights"] == 1 and run["won"] == 0
    hero = store.get_character(pc["id"])
    assert hero["hp"] >= away.STOP_BELOW * hero["max_hp"] and hero["gold"] == gold


def test_coming_back_stops_it_with_a_report(spot_here, monkeypatch):
    client, wid, pc, spot = spot_here
    _leave(client, wid, monkeypatch)
    store = _store(client, wid)
    as_hero(pc["id"])
    _ticks(store, pc["id"], T0, T0 + 3 * away.FIGHT_EVERY_S + 1)
    assert away.tick(store, pc["id"], present=True, now=T0 + 3 * away.FIGHT_EVERY_S + 30)
    state = client.get(f"/api/worlds/{wid}/play").json()
    run = state["play"]["away"]
    assert run["status"] == "done" and run["fights"] == 3 and "back" in run["reason"]
    assert any(m["data"].get("away") == "report" and "While you were away" in m["text"] for m in state["messages"])
    assert not store.get_world_meta(away.RUNS)
    state = client.post(f"/api/worlds/{wid}/play/away/seen").json()
    assert not state["play"].get("away")


def test_calling_the_party_back_or_travelling_cancels_it(spot_here, monkeypatch):
    client, wid, pc, spot = spot_here
    _leave(client, wid, monkeypatch)
    state = client.delete(f"/api/worlds/{wid}/play/away").json()
    assert state["play"]["away"]["status"] == "done"
    client.post(f"/api/worlds/{wid}/play/away/seen")
    _leave(client, wid, monkeypatch)
    store = _store(client, wid)
    other = next(s for s in grind.compute(store) if s["id"] != spot["id"])
    as_hero(pc["id"])
    store.set_meta("revealed", (store.get_meta("revealed") or []) + [other["hex"]])
    assert client.post(f"/api/worlds/{wid}/play/travel", json={"hex": other["hex"]}).status_code == 200
    assert not (store.get_meta("play") or {}).get("away")


def test_the_ticker_grinds_for_a_world_nobody_is_in(spot_here, monkeypatch):
    from app.ticker import Ticker

    client, wid, pc, spot = spot_here
    _leave(client, wid, monkeypatch)
    app = client.app.state.app
    ticker = Ticker(app)
    ticker.find_background()
    assert wid in ticker.background
    monkeypatch.setattr(app.accounts, "online", lambda extra=None: [])
    app.visits.pop(wid, None)
    for second in range(0, away.FIGHT_EVERY_S + 61, 60):
        ticker.tick(now=T0 + second)
    store = _store(client, wid)
    as_hero(pc["id"])
    assert store.get_meta("play")["away"]["fights"] == 1
