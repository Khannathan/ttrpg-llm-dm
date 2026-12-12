"""Accounts, invites, who may do what, and the live event stream."""

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from app.accounts import AccountError, AccountStore, check_password, hash_password
from app.api.access import HOST, LOGIN, OPEN, network_allowed, rule_for
from app.events import EventHub, stream

FRIEND = ("100.101.102.103", 50000)  # a Tailscale address
STRANGER = ("81.2.69.160", 50000)  # the open internet
NEIGHBOUR = ("192.168.1.20", 50000)  # the home network


def test_passwords_hash_and_check():
    stored = hash_password("swordfish")
    assert stored.startswith("scrypt$") and "swordfish" not in stored
    assert check_password("swordfish", stored)
    assert not check_password("swordfisH", stored)
    assert not check_password("anything", None)
    assert not check_password("anything", "garbage")


def test_account_store(tmp_path):
    store = AccountStore(tmp_path / "a.db")
    host = store.host()
    assert host["role"] == "host" and store.host()["id"] == host["id"]
    mira = store.create("Mira", "hunter22")
    assert mira["role"] == "player" and not mira["online"]
    with pytest.raises(AccountError, match="taken"):
        store.create("mira", "hunter22")
    with pytest.raises(AccountError):
        store.create("x", "hunter22")
    with pytest.raises(AccountError, match="at least"):
        store.create("Tobin", "abc")
    with pytest.raises(AccountError):
        store.authenticate("Mira", "wrong")
    assert store.authenticate("mira", "hunter22")["id"] == mira["id"]

    token = store.start_session(mira["id"])
    assert store.from_token(token)["id"] == mira["id"]
    assert store.from_token("nope") is None
    assert [a["name"] for a in store.online()] == ["Mira"]
    store.end_session(token)
    assert store.from_token(token) is None

    invite = store.make_invite("w1", host["id"])
    assert len(invite["code"]) == 8
    assert store.redeem(invite["code"].lower(), mira["id"]) == "w1"
    assert store.is_member(mira["id"], "w1")
    with pytest.raises(AccountError, match="already"):
        store.redeem(invite["code"], mira["id"])
    with pytest.raises(AccountError, match="exist"):
        store.peek_invite("ZZZZZZZZ")

    # A new password signs out other devices.
    token = store.start_session(mira["id"])
    with pytest.raises(AccountError, match="current password"):
        store.update(mira["id"], password="newpass1", current_password="bad")
    store.update(mira["id"], password="newpass1", current_password="hunter22")
    assert store.from_token(token) is None
    # The host starts with no password and can set one without the old one.
    assert store.update(host["id"], name="Aaron", password="hostpass")["has_password"]


def test_network_rules():
    assert network_allowed("127.0.0.1", False)
    assert network_allowed("::1", False)
    assert network_allowed("100.64.0.1", False)
    assert network_allowed("fd7a:115c:a1e0::1", False)
    assert not network_allowed("81.2.69.160", False)
    assert not network_allowed("192.168.1.20", False)
    assert network_allowed("192.168.1.20", True)
    assert not network_allowed("81.2.69.160", True)


def test_route_rules():
    assert rule_for("GET", "/") == OPEN
    assert rule_for("POST", "/api/auth/login") == OPEN
    assert rule_for("GET", "/api/worlds") == LOGIN
    assert rule_for("POST", "/api/worlds") == HOST
    assert rule_for("DELETE", "/api/worlds/w1") == HOST
    assert rule_for("GET", "/api/worlds/w1") == LOGIN
    assert rule_for("POST", "/api/worlds/w1/play/act") == LOGIN
    assert rule_for("PATCH", "/api/worlds/w1/editor/entities/x") == HOST
    assert rule_for("GET", "/api/worlds/w1/backups") == HOST
    assert rule_for("POST", "/api/worlds/w1/invites") == HOST
    assert rule_for("PUT", "/api/worlds/w1/classes/c/abilities") == HOST
    assert rule_for("GET", "/api/worlds/w1/classes/c/abilities") == LOGIN
    assert rule_for("PUT", "/api/settings") == HOST
    assert rule_for("POST", "/api/worlds/import") == HOST


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("TTRPG_FAKE_LLM", "1")
    from app.main import app

    with TestClient(app) as host:
        wid = host.post("/api/worlds", json={"prompt": "a world of rivers", "world_size": "small", "seed": 3}).json()["world_id"]
        for _ in range(200):
            if host.get(f"/api/worlds/{wid}").json()["status"] == "ready":
                break
            time.sleep(0.05)
        yield app, host, wid


def _friend(app, address=FRIEND):
    return TestClient(app, client=address)


def _join(app, host, wid, name="Mira", password="hunter22"):
    code = host.post(f"/api/worlds/{wid}/invites").json()["code"]
    friend = _friend(app)
    r = friend.post("/api/auth/join", json={"code": code, "name": name, "password": password})
    assert r.status_code == 200, r.text
    assert r.json()["world_id"] == wid
    return friend


def test_this_pc_is_the_host_and_strangers_are_turned_away(server):
    app, host, wid = server
    me = host.get("/api/auth/me").json()
    assert me["account"]["role"] == "host" and me["local"]
    assert _friend(app, STRANGER).get("/api/health").status_code == 403
    assert _friend(app, NEIGHBOUR).get("/api/health").status_code == 403
    friend = _friend(app)
    assert friend.get("/api/health").status_code == 200
    assert friend.get("/api/auth/me").json()["account"] is None
    assert friend.get("/api/worlds").status_code == 401


def test_join_with_an_invite_and_what_players_may_do(server):
    app, host, wid = server
    code = host.post(f"/api/worlds/{wid}/invites").json()["code"]
    friend = _friend(app)
    peek = friend.post("/api/auth/invite", json={"code": code}).json()
    assert peek["world_id"] == wid and peek["world_name"]
    r = friend.post("/api/auth/join", json={"code": code, "name": "Mira", "password": "hunter22"})
    assert r.status_code == 200
    assert r.json()["account"]["name"] == "Mira"
    # The code is used up.
    other = _friend(app)
    assert other.post("/api/auth/join", json={"code": code, "name": "Tobin", "password": "hunter22"}).status_code == 410

    # Players see only their worlds, and can't run the server.
    assert [w["id"] for w in friend.get("/api/worlds").json()] == [wid]
    assert friend.get(f"/api/worlds/{wid}/map").status_code == 200
    assert friend.post("/api/worlds", json={"prompt": "mine"}).status_code == 403
    assert friend.delete(f"/api/worlds/{wid}").status_code == 403
    assert friend.get("/api/settings").status_code == 403
    assert friend.get(f"/api/worlds/{wid}/backups").status_code == 403
    assert friend.post(f"/api/worlds/{wid}/invites").status_code == 403

    # A world they weren't invited to doesn't exist for them.
    other_world = host.post("/api/worlds", json={"prompt": "elsewhere", "world_size": "small", "seed": 4}).json()["world_id"]
    assert friend.get(f"/api/worlds/{other_world}").status_code == 404

    # The host sees them in the player list.
    listing = host.get(f"/api/worlds/{wid}/members").json()
    names = [m["name"] for m in listing["members"]]
    assert "Mira" in names and names[0] == "Host"
    assert listing["invites"][0]["used_by_name"] == "Mira"

    # Logging in again from another browser works; a wrong password doesn't.
    again = _friend(app)
    assert again.post("/api/auth/login", json={"name": "mira", "password": "nope"}).status_code == 401
    assert again.post("/api/auth/login", json={"name": "mira", "password": "hunter22"}).status_code == 200
    assert again.get("/api/worlds").status_code == 200
    again.post("/api/auth/logout")
    assert again.get("/api/worlds").status_code == 401


def _character(client, wid, name):
    opts = client.get(f"/api/worlds/{wid}/character-options").json()
    choices = {
        "name": name,
        "pronouns": "they/them",
        "race_id": opts["races"][0]["id"],
        "class_id": opts["classes"][0]["id"],
        "alignment": "neutral good",
        "method": "standard_array",
        "base_scores": dict(zip(opts["abilities"], opts["standard_array"])),
        "skills": ["Perception", "Stealth", "History"],
    }
    r = client.post(f"/api/worlds/{wid}/characters", json=choices)
    assert r.status_code == 201, r.text
    return r.json()


def test_heroes_and_codex_entries_belong_to_their_player(server):
    app, host, wid = server
    friend = _join(app, host, wid)
    hers = _character(friend, wid, "Ysolde")
    mine = _character(host, wid, "Corvin")
    listed = {c["name"]: c for c in friend.get(f"/api/worlds/{wid}/characters").json()}
    assert listed["Ysolde"]["player_name"] == "Mira" and listed["Ysolde"]["mine"]
    assert listed["Corvin"]["player_name"] == "Host" and not listed["Corvin"]["mine"]

    assert friend.delete(f"/api/worlds/{wid}/characters/{mine['id']}").status_code == 403
    assert friend.post(f"/api/worlds/{wid}/play/start", json={"character_id": mine["id"]}).status_code == 403
    assert friend.post(f"/api/worlds/{wid}/play/start", json={"character_id": hers["id"]}).status_code == 200

    entry = friend.post(f"/api/worlds/{wid}/lore", json={"title": "Mira's notes", "body": "The river sings."}).json()
    assert friend.patch(f"/api/worlds/{wid}/lore/{entry['id']}", json={"body": "It hums."}).status_code == 200
    world_entry = next(e for e in host.get(f"/api/worlds/{wid}/lore").json() if e["source"] == "generated")
    assert friend.patch(f"/api/worlds/{wid}/lore/{world_entry['id']}", json={"body": "Mine now"}).status_code == 403
    assert host.patch(f"/api/worlds/{wid}/lore/{entry['id']}", json={"body": "Host edit"}).status_code == 200


def test_the_server_fills_up(server):
    app, host, wid = server
    settings = host.get("/api/settings").json()
    settings["server"]["max_players"] = 2
    host.put("/api/settings", json=settings)
    _join(app, host, wid, "Mira")  # the host + Mira = 2
    code = host.post(f"/api/worlds/{wid}/invites").json()["code"]
    late = _friend(app)
    r = late.post("/api/auth/join", json={"code": code, "name": "Tobin", "password": "hunter22"})
    assert r.status_code == 403 and "full" in r.json()["detail"]
    settings["server"]["lift_cap"] = True
    host.put("/api/settings", json=settings)
    assert late.post("/api/auth/join", json={"code": code, "name": "Tobin", "password": "hunter22"}).status_code == 200


def test_changes_are_announced(server):
    app, host, wid = server
    hub = app.state.app.events
    sub = hub.subscribe(wid, "someone")
    host.post(f"/api/worlds/{wid}/lore", json={"title": "A note", "body": "Text."})
    event = sub.queue.get_nowait()
    assert event["kind"] == "changed" and event["area"] == "lore" and event["who"] == "Host"
    hub.unsubscribe(wid, sub)


def test_event_stream():
    async def run():
        hub = EventHub()
        gone = False
        seen = []

        async def disconnected():
            return gone

        gen = stream(hub, "w", "a1", disconnected, lambda: seen.append(sorted(hub.watching("w"))), heartbeat=0.05)
        first = await gen.__anext__()
        assert first.startswith("event: hello")
        assert hub.watching("w") == {"a1"}
        hub.publish("w", "live", {"text": "The door creaks"})
        got = await gen.__anext__()
        assert got.startswith("event: live") and json.loads(got.split("data: ")[1])["text"] == "The door creaks"
        assert (await gen.__anext__()).startswith(": ping")
        await gen.aclose()
        assert hub.watching("w") == set()
        assert seen == [["a1"], []]

    asyncio.run(run())
