"""A player can make their own class: drafted from an idea, edited, saved with template numbers."""

from app.characters.homebrew import is_player_class, world_classes
from tests.test_characters import base_choices, world  # noqa: F401  (fixture)

FORM = {
    "name": "Tidecaller",
    "description": "Sailors who bargain with the drowned for favours.",
    "role": "caster",
    "key_ability": "WIS",
    "uses_magic": True,
    "magic_source": "pacts with the drowned",
    "features": [
        {"name": "Salt Ward", "description": "Brine wards off restless spirits."},
        {"name": "", "description": "an empty row the form left behind"},
    ],
}


def test_draft_gives_an_editable_form_and_saves_nothing(world):  # noqa: F811
    client, wid = world
    before = len(client.get(f"/api/worlds/{wid}/character-options").json()["classes"])
    r = client.post(f"/api/worlds/{wid}/classes/draft", json={"concept": "a sailor who talks to drowned ghosts"})
    assert r.status_code == 200, r.text
    form = r.json()["form"]
    assert set(form) == {"name", "description", "role", "key_ability", "uses_magic", "magic_source", "resource_name", "features",
                         "gimmick", "gimmick_word", "gimmick_lanes"}
    assert form["name"] and form["features"]
    assert len(client.get(f"/api/worlds/{wid}/character-options").json()["classes"]) == before
    assert client.post(f"/api/worlds/{wid}/classes/draft", json={"concept": ""}).status_code == 422


def test_saved_class_uses_the_role_template_and_plays(world):  # noqa: F811
    client, wid = world
    r = client.post(f"/api/worlds/{wid}/classes", json={"form": {**FORM, "hit_die": 12}})
    assert r.status_code == 201, r.text
    klass = r.json()
    d = klass["data"]
    assert d["created_by"] == "player"
    assert d["hit_die"] == 6  # the caster template, not the 12 the form asked for
    assert "WIS" in d["primary_abilities"] and d["saving_throws"]
    assert [f["name"] for f in d["features"]] == ["Salt Ward"]

    opts = client.get(f"/api/worlds/{wid}/character-options").json()
    assert klass["id"] in [c["id"] for c in opts["classes"]]
    lore = client.get(f"/api/worlds/{wid}/lore").json()
    assert any(e.get("entity_id") == klass["id"] for e in (lore if isinstance(lore, list) else lore.get("entries", [])))

    pc = client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts, class_id=klass["id"]))
    assert pc.status_code == 201, pc.text
    sheet = pc.json()
    assert sheet["class"]["id"] == klass["id"]
    assert sheet["max_hp"] >= 1


def test_name_clash_and_featureless_class_are_refused(world):  # noqa: F811
    client, wid = world
    existing = client.get(f"/api/worlds/{wid}/character-options").json()["classes"][0]["name"]
    r = client.post(f"/api/worlds/{wid}/classes", json={"form": {**FORM, "name": existing.upper()}})
    assert r.status_code == 400 and "already exists" in r.json()["detail"]
    r = client.post(f"/api/worlds/{wid}/classes", json={"form": {**FORM, "features": []}})
    assert r.status_code == 400
    r = client.post(f"/api/worlds/{wid}/classes", json={"form": {**FORM, "name": ""}})
    assert r.status_code == 400


def test_companions_never_take_a_player_class(world):  # noqa: F811
    client, wid = world
    client.post(f"/api/worlds/{wid}/classes", json={"form": FORM})
    store = client.app.state.app.worlds.open(wid)
    assert any(is_player_class(c) for c in store.list_entities("class"))
    pool = world_classes(store)
    assert pool and not any(is_player_class(c) for c in pool)
