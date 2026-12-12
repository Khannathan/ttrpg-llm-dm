"""The world editor: fields, undo, the map, AI drafts, links, settings, export and import."""

from app.editor import fields as fl

from tests.test_play import game  # noqa: F401  (fixture)


def _store(client, wid):
    return client.app.state.app.worlds.open(wid)


def _lore(store, eid):
    return [e for e in store.list_lore(include_undiscovered=True) if e.get("entity_id") == eid]


def test_schema_lists_every_kind(game):
    client, wid, pc, dm = game
    s = client.get("/api/editor/schema").json()
    assert set(s["kinds"]) == {"region", "settlement", "poi", "faction", "npc", "race", "class", "subclass", "deity"}
    town = {f["key"]: f for f in s["fields"]["settlement"]}
    assert town["region_id"]["type"] == "ref" and town["kind"]["options"]


def test_edit_renames_everywhere_and_can_be_undone(game):
    client, wid, pc, dm = game
    store = _store(client, wid)
    npc = next(n for n in store.list_entities("npc") if store.get_entity(n["data"].get("settlement_id") or ""))
    town = store.get_entity(npc["data"]["settlement_id"])
    r = client.patch(
        f"/api/worlds/{wid}/editor/entities/{town['id']}",
        json={"form": {"name": "Gullhaven", "description": "Gulls everywhere.", "notable_places": ["The Pier", " "]}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Gullhaven" and r.json()["data"]["notable_places"] == ["The Pier"]
    entry = _lore(store, town["id"])[0]
    assert entry["title"] == "Gullhaven" and "Gulls everywhere." in entry["body"]
    assert store.lore_revisions(entry["id"])  # the old text is kept
    # The person who lives there now names the new town.
    assert store.get_entity(npc["id"])["data"]["settlement"] == "Gullhaven"
    assert "Gullhaven" in _lore(store, npc["id"])[0]["body"]

    history = client.get(f"/api/worlds/{wid}/editor/history", params={"target": town["id"]}).json()
    assert history[0]["label"] == "Edited Gullhaven"
    client.post(f"/api/worlds/{wid}/editor/history/{history[0]['id']}/undo")
    assert store.get_entity(town["id"])["name"] == town["name"]
    assert store.get_entity(npc["id"])["data"]["settlement"] == town["name"]


def test_bad_forms_are_refused(game):
    client, wid, pc, dm = game
    store = _store(client, wid)
    town = store.list_entities("settlement")[0]
    url = f"/api/worlds/{wid}/editor/entities/{town['id']}"
    assert client.patch(url, json={"form": {"kind": "metropolis"}}).status_code == 400
    assert client.patch(url, json={"form": {"region_id": "region:nowhere"}}).status_code == 400
    assert client.patch(url, json={"form": {"name": "  "}}).status_code == 400
    region = store.list_entities("region")[0]
    r = client.patch(f"/api/worlds/{wid}/editor/entities/{region['id']}", json={"form": {"danger_level": 99}})
    assert r.json()["data"]["danger_level"] == 5


def test_class_and_people_numbers_follow_the_templates(game):
    client, wid, pc, dm = game
    store = _store(client, wid)
    klass = store.list_entities("class")[0]
    r = client.patch(f"/api/worlds/{wid}/editor/entities/{klass['id']}", json={"form": {"role": "caster", "key_ability": "INT"}})
    d = r.json()["data"]
    assert d["hit_die"] == 6 and d["armor_training"] == "none" and d["saving_throws"][0] == "INT"
    race = store.list_entities("race")[0]
    r = client.patch(f"/api/worlds/{wid}/editor/entities/{race['id']}", json={"form": {"best_ability": "DEX", "second_ability": "INT", "size": "small"}})
    d = r.json()["data"]
    assert d["ability_bonuses"] == [{"ability": "DEX", "bonus": 2}, {"ability": "INT", "bonus": 1}]
    assert d["speed"] == 25


def test_create_and_delete_and_bring_back(game):
    client, wid, pc, dm = game
    store = _store(client, wid)
    r = client.post(f"/api/worlds/{wid}/editor/entities", json={"kind": "faction", "form": {"name": "The Lamplighters", "goals": ["Keep the lights on"]}})
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    assert _lore(store, fid)
    client.delete(f"/api/worlds/{wid}/editor/entities/{fid}")
    assert store.get_entity(fid) is None and not _lore(store, fid)
    removed = client.get(f"/api/worlds/{wid}/editor/history", params={"target": fid}).json()[0]
    assert removed["action"] == "delete"
    client.post(f"/api/worlds/{wid}/editor/history/{removed['id']}/undo")
    assert store.get_entity(fid)["name"] == "The Lamplighters" and _lore(store, fid)
    # Towns go on the map, not through the plain form.
    assert client.post(f"/api/worlds/{wid}/editor/entities", json={"kind": "settlement", "form": {"name": "X"}}).status_code == 400


def _land(client, wid, free=True):
    m = client.get(f"/api/worlds/{wid}/map").json()
    return [
        (h["col"], h["row"])
        for h in m["hexes"]
        if h["terrain"] not in ("ocean", "shallows", "lake") and (not free or not h["feature_id"])
    ], m


def test_painting_and_undo(game):
    client, wid, pc, dm = game
    store = _store(client, wid)
    cells, m = _land(client, wid)
    c = cells[len(cells) // 2]
    r = client.post(f"/api/worlds/{wid}/editor/map/paint", json={"hex": list(c), "brush": 1, "terrain": "swamp"})
    assert r.status_code == 200 and r.json()["changed"] >= 1
    assert store.get_hexes([c])[0]["terrain"] == "swamp"
    client.post(f"/api/worlds/{wid}/editor/history/{r.json()['edit_id']}/undo")
    before = next(h for h in m["hexes"] if (h["col"], h["row"]) == c)
    assert store.get_hexes([c])[0]["terrain"] == before["terrain"]
    # Places stay on land.
    town = store.list_entities("settlement")[0]
    r = client.post(f"/api/worlds/{wid}/editor/map/paint", json={"hex": town["data"]["hex"], "brush": 0, "terrain": "ocean"})
    assert r.json()["changed"] == 0
    region = store.list_entities("region")[-1]
    r = client.post(f"/api/worlds/{wid}/editor/map/paint", json={"hex": list(c), "brush": 0, "region_id": region["id"]})
    assert store.get_hexes([c])[0]["region_id"] == region["id"]


def test_move_and_add_places_and_roads(game):
    client, wid, pc, dm = game
    store = _store(client, wid)
    cells, _ = _land(client, wid)
    towns = store.list_entities("settlement")
    a = towns[0]
    dest = cells[0]
    r = client.post(f"/api/worlds/{wid}/editor/map/move", json={"entity_id": a["id"], "hex": list(dest)})
    assert r.status_code == 200, r.text
    moved = store.get_entity(a["id"])
    assert moved["data"]["hex"] == list(dest)
    assert store.get_hexes([dest])[0]["feature_id"] == a["id"]
    assert store.get_hexes([tuple(a["data"]["hex"])])[0]["feature_id"] is None
    # Can't stack two places.
    other = towns[1]
    assert client.post(f"/api/worlds/{wid}/editor/map/move", json={"entity_id": other["id"], "hex": list(dest)}).status_code == 400
    # Undo puts it back.
    client.post(f"/api/worlds/{wid}/editor/history/{r.json()['edit_id']}/undo")
    assert store.get_entity(a["id"])["data"]["hex"] == a["data"]["hex"]

    spot = cells[-1]
    r = client.post(f"/api/worlds/{wid}/editor/map/place", json={"kind": "poi", "name": "The Sunken Bell", "place_kind": "ruin", "hex": list(spot)})
    assert r.status_code == 201, r.text
    bell = r.json()["entity"]
    assert store.get_hexes([spot])[0]["feature_id"] == bell["id"] and _lore(store, bell["id"])

    roads = len(client.get(f"/api/worlds/{wid}/map").json()["roads"])
    r = client.post(f"/api/worlds/{wid}/editor/map/roads", json={"from_id": towns[0]["id"], "to_id": bell["id"]})
    if r.status_code == 200:  # unless the bell is across water
        m = client.get(f"/api/worlds/{wid}/map").json()
        assert len(m["roads"]) == roads + 1
        assert all(h["road"] for h in m["hexes"] if [h["col"], h["row"]] in m["roads"][-1]["path"])
        client.delete(f"/api/worlds/{wid}/editor/map/roads/{roads}")
        assert len(client.get(f"/api/worlds/{wid}/map").json()["roads"]) == roads


def test_regenerate_is_a_draft(game):
    client, wid, pc, dm = game
    store = _store(client, wid)
    npc = store.list_entities("npc")[0]
    r = client.post(f"/api/worlds/{wid}/editor/regenerate/{npc['id']}", json={"guidance": "Make them a retired smuggler."})
    assert r.status_code == 200, r.text
    form = r.json()["form"]
    assert form["name"] and set(form) >= {f["key"] for f in fl.FIELDS["npc"]}
    assert store.get_entity(form["race_id"])["kind"] == "race"
    assert store.get_entity(npc["id"])["data"] == npc["data"]  # nothing saved
    saved = client.patch(f"/api/worlds/{wid}/editor/entities/{npc['id']}", json={"form": form})
    assert saved.status_code == 200, saved.text


def test_link_checker_finds_and_fixes(game):
    client, wid, pc, dm = game
    store = _store(client, wid)
    npc = next(n for n in store.list_entities("npc") if store.get_entity(n["data"].get("settlement_id") or ""))
    town = store.get_entity(npc["data"]["settlement_id"])
    assert client.get(f"/api/worlds/{wid}/editor/links").json() == []
    # Break a link behind the editor's back, as an old bug or a hand edit might.
    store.put_entity("npc", npc["name"], {**npc["data"], "settlement_id": "settlement:gone", "settlement": town["name"]}, entity_id=npc["id"])
    issues = client.get(f"/api/worlds/{wid}/editor/links").json()
    issue = next(i for i in issues if i["entity_id"] == npc["id"])
    assert issue["field"] == "settlement_id" and issue["fixes"][0]["label"] == f"Link to {town['name']}"
    left = client.post(f"/api/worlds/{wid}/editor/links/fix", json={"issue_id": issue["id"], "choice": 0}).json()
    assert not [i for i in left if i["entity_id"] == npc["id"]]
    assert store.get_entity(npc["id"])["data"]["settlement_id"] == town["id"]

    # Removing a region leaves towns pointing at nothing: the checker offers another region.
    region = store.get_entity(town["data"]["region_id"])
    client.delete(f"/api/worlds/{wid}/editor/entities/{region['id']}")
    issues = client.get(f"/api/worlds/{wid}/editor/links").json()
    assert any(i["field"] == "region_id" and i["entity_id"] == town["id"] for i in issues)


def test_world_settings_change_and_undo(game):
    client, wid, pc, dm = game
    store = _store(client, wid)
    r = client.patch(f"/api/worlds/{wid}/settings", json={"world_pace": "fast", "offscreen_fall": True})
    assert r.status_code == 200 and r.json()["world_pace"] == "fast" and r.json()["offscreen_fall"] is True
    assert client.patch(f"/api/worlds/{wid}/settings", json={"world_pace": "warp"}).status_code == 422
    edit = client.get(f"/api/worlds/{wid}/editor/history", params={"target": "settings"}).json()[0]
    client.post(f"/api/worlds/{wid}/editor/history/{edit['id']}/undo")
    from app.play import world as wld

    assert wld.settings(store)["world_pace"] == "normal"


def test_export_and_import(game):
    client, wid, pc, dm = game
    store = _store(client, wid)
    r = client.get(f"/api/worlds/{wid}/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert ".ttrpgworld.zip" in r.headers["content-disposition"]
    back = client.post("/api/worlds/import", content=r.content, headers={"content-type": "application/zip"})
    assert back.status_code == 201, back.text
    new_id = back.json()["world_id"]
    assert new_id != wid
    copy = _store(client, new_id)
    assert len(copy.list_entities()) == len(store.list_entities())
    assert copy.get_character(pc["id"])["name"] == pc["name"]
    assert client.get(f"/api/worlds/{new_id}").json()["status"] == "ready"
    bad = client.post("/api/worlds/import", content=b"not a zip", headers={"content-type": "application/zip"})
    assert bad.status_code == 400
