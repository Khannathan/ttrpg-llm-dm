from conftest import as_hero
"""Subclasses: chosen at level 3, drafted by the DM or picked from the world, on the balance curve."""

import pytest

from app.characters import subclass as sub_
from app.rules import abilities as abl
from tests.test_play import game  # noqa: F401  (the fixture)

FORM = {
    "name": "Order of the Lantern",
    "description": "Keepers of the old light.",
    "features": [{"name": "Steady Flame", "description": "Your light can't be put out by wind."}],
    "abilities": [
        {"name": "Beacon", "level": 3, "effect": "blast", "tier": 1, "area": True, "condition": "blinded", "description": "A flare."},
        {"name": "Hearthward", "level": 6, "effect": "shield", "tier": 2, "area": False, "condition": None, "description": "Warmth holds."},
    ],
}


def _hero(client, wid, pc, level):
    store = client.app.state.app.worlds.open(wid)
    hero = store.get_character(pc["id"])
    from app.rules.leveling import XP_TABLE

    hero["xp"] = XP_TABLE[level - 1]
    store.put_character(hero["name"], {k: v for k, v in hero.items() if k not in ("id", "owner", "name", "created_at")}, owner=hero["owner"], character_id=hero["id"])
    for _ in range(level - 1):
        body = {"hp": "average"}
        if client.get(f"/api/worlds/{wid}/play/level-up").json()["next"]["increase"]:
            body["increases"] = {"CON": 2}
        assert client.post(f"/api/worlds/{wid}/play/level-up", json=body).status_code == 200


def test_subclass_opens_at_level_three(game):  # noqa: F811
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    url = f"/api/worlds/{wid}/play/subclass"
    assert client.get(url).json()["due"] is False
    assert client.post(url, json={"form": FORM}).status_code == 400
    _hero(client, wid, pc, 11)
    state = client.get(f"/api/worlds/{wid}/play").json()
    assert state["leveling"]["subclass_due"] is True


def test_draft_then_choose_a_new_subclass(game):  # noqa: F811
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    _hero(client, wid, pc, 11)
    url = f"/api/worlds/{wid}/play/subclass"
    draft = client.post(url + "/draft", json={"concept": "keepers of lighthouses"})
    assert draft.status_code == 200, draft.text
    d = draft.json()
    assert d["name"] and d["features"] and d["abilities"]
    assert all(a["level"] >= 3 and a["summary"] for a in d["abilities"])
    assert client.get(url).json()["subclasses"] == []  # the draft isn't saved

    r = client.post(url, json={"form": FORM})
    assert r.status_code == 200, r.text
    hero = r.json()["character"]
    assert hero["subclass"]["name"] == "Order of the Lantern"
    assert "Beacon" in [p["name"] for p in hero["powers"]]  # level 3 ability arrives now
    assert "Hearthward" not in [p["name"] for p in hero["powers"]]  # level 6 waits
    assert "Steady Flame" in [f["name"] for f in hero["features"]]
    assert r.json()["leveling"]["subclass_due"] is False
    assert client.post(url, json={"form": {**FORM, "name": "Another"}}).status_code == 400  # only one

    # Others can preview it in the class's ability book, and it has a codex entry.
    book = client.get(f"/api/worlds/{wid}/classes/{pc['class']['id']}/abilities", params={"character_id": pc["id"]}).json()
    assert book["subclasses"][0]["name"] == "Order of the Lantern" and book["subclasses"][0]["mine"]
    lore = client.get(f"/api/worlds/{wid}/lore").json()
    assert any(e["title"] == "Order of the Lantern" for e in lore)


def test_subclass_abilities_arrive_on_level_up(game):  # noqa: F811
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    _hero(client, wid, pc, 11)
    client.post(f"/api/worlds/{wid}/play/subclass", json={"form": FORM})
    store = client.app.state.app.worlds.open(wid)
    hero = store.get_character(pc["id"])
    from app.rules.leveling import XP_TABLE

    hero["xp"] = XP_TABLE[25]
    store.put_character(hero["name"], {k: v for k, v in hero.items() if k not in ("id", "owner", "name", "created_at")}, owner=hero["owner"], character_id=hero["id"])
    for _ in range(15):
        body = {"hp": "average"}
        nxt = client.get(f"/api/worlds/{wid}/play/level-up").json()["next"]
        if nxt["increase"]:
            body["increases"] = {"CON": 2}
        state = client.post(f"/api/worlds/{wid}/play/level-up", json=body).json()
    assert state["character"]["level"] == 26  # rank 6, where Hearthward arrives
    assert "Hearthward" in [p["name"] for p in state["character"]["powers"]]


def test_picking_an_existing_subclass(game):  # noqa: F811
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = client.app.state.app.worlds.open(wid)
    made = sub_.save(store, pc["class"]["id"], FORM)
    _hero(client, wid, pc, 11)
    url = f"/api/worlds/{wid}/play/subclass"
    assert [s["id"] for s in client.get(url).json()["subclasses"]] == [made["id"]]
    other = next(c for c in store.list_entities("class") if c["id"] != pc["class"]["id"])
    wrong = sub_.save(store, other["id"], {**FORM, "name": "Elsewhere"})
    assert client.post(url, json={"subclass_id": wrong["id"]}).status_code == 400
    assert client.post(url, json={"subclass_id": made["id"]}).status_code == 200


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda f: f["abilities"][0].update(level=2), "between levels 11 and 46"),
        (lambda f: f["abilities"][0].update(tier=5), "tier"),
        (lambda f: f["abilities"][1].update(condition="stunned", effect="blast", tier=1), "stunning"),
        (lambda f: f.update(features=[]), "feature"),
        (lambda f: f.update(abilities=f["abilities"] * 2), "at most"),
        (lambda f: f.update(name=""), "Name"),
    ],
)
def test_limits(game, change, message):  # noqa: F811
    client, wid, pc, _ = game
    store = client.app.state.app.worlds.open(wid)
    form = {**FORM, "abilities": [dict(a) for a in FORM["abilities"]], "features": list(FORM["features"])}
    change(form)
    with pytest.raises(sub_.SubclassError, match=message):
        sub_.save(store, pc["class"]["id"], form)


def test_model_draft_is_pulled_inside_the_curve():
    built = sub_.build("martial", [
        {"name": "Too Early", "level": 1, "effect": "strike", "tier": 5},
        {"name": "Odd", "level": 9, "effect": "nonsense", "tier": 9},
    ])  # fmt: skip
    assert [a["level"] for a in built] == [3, 9]
    assert built[0]["tier"] <= abl.max_tier(3, "full") and built[1]["effect"] == "utility"
    assert all(a["id"].startswith("sub-") for a in built)


# ---- companions --------------------------------------------------------------------------

from tests.test_play import recruit  # noqa: E402


def _every_class_has_a_path(store):
    for c in store.list_entities("class"):
        sub_.save(store, c["id"], {**FORM, "name": f"Path of {c['name']}"})


def test_companion_who_joins_at_level_three_takes_an_existing_path(game):  # noqa: F811
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    _hero(client, wid, pc, 11)
    store = client.app.state.app.worlds.open(wid)
    _every_class_has_a_path(store)
    ally = recruit(client, wid)["companions"][0]
    assert ally["level"] == 11 and ally["subclass"]["name"] == f"Path of {ally['class']['name']}"
    assert "Beacon" in [p["name"] for p in ally["powers"]]
    assert "Steady Flame" in [f["name"] for f in ally["features"]]


def test_companion_with_no_path_gets_one_written_at_the_next_rest(game):  # noqa: F811
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    _hero(client, wid, pc, 11)
    ally = recruit(client, wid)["companions"][0]
    assert ally.get("subclass") is None and ally["subclass_pending"] is True
    state = client.post(f"/api/worlds/{wid}/play/rest").json()
    ally = state["companions"][0]
    assert ally["subclass"] and not ally.get("subclass_pending")
    store = client.app.state.app.worlds.open(wid)
    made = store.get_entity(ally["subclass"]["id"])
    assert made["data"]["created_by"] == "companion" and made["data"]["class_id"] == ally["class"]["id"]
    assert any("takes up the path" in m["text"] for m in state["messages"])


def test_companion_reaching_level_three_takes_a_path(game):  # noqa: F811
    from app.play import session

    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    as_hero(pc["id"])
    ally = recruit(client, wid)["companions"][0]
    store = client.app.state.app.worlds.open(wid)
    _every_class_has_a_path(store)
    hero = store.get_character(pc["id"])
    other = next(c for c in store.list_entities("subclass") if c["data"]["class_id"] == ally["class"]["id"])
    hero["subclass"] = {"id": other["id"], "name": other["name"]}  # the hero already walks the only path
    store.put_character(hero["name"], {k: v for k, v in hero.items() if k not in ("id", "owner", "name", "created_at")}, owner=hero["owner"], character_id=hero["id"])
    ally = store.get_character(ally["id"])
    from app.rules.leveling import XP_TABLE

    ally["xp"] = XP_TABLE[10]
    play = store.get_meta("play")
    session._companion_levels(store, play, ally)
    assert ally["level"] == 11 and ally["subclass"]["id"] == other["id"]  # shared when it's the only one
    assert "Beacon" in [p["name"] for p in ally["powers"]]
