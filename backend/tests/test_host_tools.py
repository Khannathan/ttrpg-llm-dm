"""Stage 8: trading between players, backups and undo, sending a player home, and renaming
a world's skills."""

import pytest

from app.play.hubs import travel as session_travel
from app.play import saves, session
from app.rules import items as itm
from app.skills import service
from tests.test_adventures import _friend_with_hero
from tests.test_play import game  # noqa: F401  (the fixture)


@pytest.fixture(autouse=True)
def _no_ambushes(monkeypatch):
    monkeypatch.setattr(session_travel, "roll_encounter", lambda *a, **k: None)


def _two(client, wid, pc):
    friend, hers = _friend_with_hero(client, wid)
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    friend.post(f"/api/worlds/{wid}/play/start", json={"character_id": hers["id"]})
    return friend, hers, client.app.state.app.worlds.open(wid)


def _item_of(store, hero_id, kind=None):
    hero = store.get_character(hero_id)
    return next(i for i in hero["inventory"] if not i["equipped"] and (kind is None or i["kind"] == kind))


# --- trading ------------------------------------------------------------------------------


def test_a_trade_needs_both_to_accept_and_swaps_at_once(game):
    client, wid, pc, dm = game
    friend, hers, store = _two(client, wid, pc)
    mine = _item_of(store, pc["id"])
    my_gold = store.get_character(pc["id"])["gold"]
    her_gold = store.get_character(hers["id"])["gold"]

    t = client.post(f"/api/worlds/{wid}/play/trade", json={"character_id": hers["id"]}).json()["trade"]
    assert t["theirs"]["name"] == "Tamsin"
    # She sees it too.
    assert friend.get(f"/api/worlds/{wid}/play/trade").json()["trade"]["id"] == t["id"]
    client.put(f"/api/worlds/{wid}/play/trade/{t['id']}", json={"items": [{"id": mine["id"], "qty": 1}], "gold": 0})
    friend.put(f"/api/worlds/{wid}/play/trade/{t['id']}", json={"items": [], "gold": 5})
    first = client.post(f"/api/worlds/{wid}/play/trade/{t['id']}/accept").json()
    assert not first["done"] and first["trade"]["mine"]["accepted"]
    # Changing an offer clears both acceptances.
    friend.put(f"/api/worlds/{wid}/play/trade/{t['id']}", json={"items": [], "gold": 6})
    again = client.get(f"/api/worlds/{wid}/play/trade").json()["trade"]
    assert not again["mine"]["accepted"] and again["theirs"]["gold"] == 6
    client.post(f"/api/worlds/{wid}/play/trade/{t['id']}/accept")
    done = friend.post(f"/api/worlds/{wid}/play/trade/{t['id']}/accept").json()
    assert done["done"] and done["trade"] is None

    me, her = store.get_character(pc["id"]), store.get_character(hers["id"])
    assert me["gold"] == my_gold + 6 and her["gold"] == her_gold - 6
    assert any(i["name"] == mine["name"] for i in her["inventory"])
    log = client.get(f"/api/worlds/{wid}/play").json()["messages"]
    assert any(m["kind"] == "trade" and "Tamsin" in m["text"] for m in log)


def test_trade_rules(game):
    client, wid, pc, dm = game
    friend, hers, store = _two(client, wid, pc)
    # Not with your own hero, not with someone elsewhere.
    assert client.post(f"/api/worlds/{wid}/play/trade", json={"character_id": pc["id"]}).status_code == 400
    t = client.post(f"/api/worlds/{wid}/play/trade", json={"character_id": hers["id"]}).json()["trade"]
    worn = next(i for i in store.get_character(pc["id"])["inventory"] if i["equipped"])
    r = client.put(f"/api/worlds/{wid}/play/trade/{t['id']}", json={"items": [{"id": worn["id"], "qty": 1}], "gold": 0})
    assert r.status_code == 400 and "Take off" in r.json()["detail"]
    r = client.put(f"/api/worlds/{wid}/play/trade/{t['id']}", json={"items": [], "gold": 10**6})
    assert r.status_code == 400
    # Cancelling ends it for both.
    client.delete(f"/api/worlds/{wid}/play/trade/{t['id']}")
    assert friend.get(f"/api/worlds/{wid}/play/trade").json()["trade"] is None


def test_a_trade_into_a_full_pack_fails_cleanly(game):
    client, wid, pc, dm = game
    friend, hers, store = _two(client, wid, pc)
    her = store.get_character(hers["id"])
    her["inventory"] += [itm.make_item("trinket", f"Pebble {n}") for n in range(40)]
    service.save(store, her)
    me = store.get_character(pc["id"])
    sword = itm.add_item(me, itm.make_item("dagger", "Spare dagger"))
    service.save(store, me)
    before = len(store.get_character(pc["id"])["inventory"])
    t = client.post(f"/api/worlds/{wid}/play/trade", json={"character_id": hers["id"]}).json()["trade"]
    client.put(f"/api/worlds/{wid}/play/trade/{t['id']}", json={"items": [{"id": sword["id"], "qty": 1}], "gold": 0})
    client.post(f"/api/worlds/{wid}/play/trade/{t['id']}/accept")
    r = friend.post(f"/api/worlds/{wid}/play/trade/{t['id']}/accept")
    assert r.status_code == 400 and "too full" in r.json()["detail"]
    assert len(store.get_character(pc["id"])["inventory"]) == before


# --- backups and undo ---------------------------------------------------------------------


def test_backups_daily_and_every_ten_minutes(game, monkeypatch):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = client.app.state.app.worlds.open(wid)
    t = [1_000_000.0]
    monkeypatch.setattr(saves.time, "time", lambda: t[0])
    assert saves.backups(store, started=t[0] - 5) == ["daily", "recent"]
    t[0] += 60
    assert saves.backups(store, started=t[0] - 65) == []
    for _ in range(8):
        t[0] += saves.RECENT_EVERY_S
        assert saves.backups(store, started=0) == ["recent"]
    kinds = [s["kind"] for s in saves.list_saves(store)]
    assert kinds.count("recent") == saves.KEEP["recent"] and kinds.count("daily") == 1
    # A restart takes a fresh daily backup.
    assert "daily" in saves.backups(store, started=t[0])


def test_undo_tells_everyone(game):
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = client.app.state.app.worlds.open(wid)
    saves.backups(store, started=0)
    recent = next(s for s in saves.list_saves(store) if s["kind"] == "recent")
    sent = []
    hub = client.app.state.app.events
    real = hub.publish
    hub.publish = lambda w, kind, data=None: (sent.append((kind, data)), real(w, kind, data))
    try:
        r = client.post(f"/api/worlds/{wid}/backups/{recent['id']}/restore")
    finally:
        hub.publish = real
    assert r.status_code == 200, r.text
    assert any(k == "rewound" and d["kind"] == "recent" for k, d in sent)


# --- sending a player home ----------------------------------------------------------------


def test_the_host_can_send_a_player_home(game):
    client, wid, pc, dm = game
    friend, hers = _friend_with_hero(client, wid)
    me = friend.get("/api/auth/me").json()
    account = me["account"]["id"]
    assert client.post(f"/api/worlds/{wid}/members/{account}/kick").status_code == 204
    assert friend.get(f"/api/worlds/{wid}/play").status_code == 401
    # Only the host can, and not themselves.
    host = client.app.state.app.accounts.host()["id"]
    assert client.post(f"/api/worlds/{wid}/members/{host}/kick").status_code == 400


# --- renaming skills ----------------------------------------------------------------------


def test_the_host_renames_a_skill(game):
    client, wid, pc, dm = game
    r = client.put(f"/api/worlds/{wid}/skills/names", json={"skills": [{"id": "fishing", "name": "Reef-diving", "text": ""}]})
    assert r.status_code == 200, r.text
    fishing = next(s for s in r.json() if s["id"] == "fishing")
    assert fishing["name"] == "Reef-diving" and fishing["text"] and fishing["group"] == "gathering"
    assert client.put(f"/api/worlds/{wid}/skills/names", json={"skills": [{"id": "flying", "name": "X"}]}).status_code == 400
    friend, _ = _friend_with_hero(client, wid)
    assert friend.put(f"/api/worlds/{wid}/skills/names", json={"skills": [{"id": "fishing", "name": "Mine"}]}).status_code == 403
