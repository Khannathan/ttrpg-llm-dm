"""The ability book: preview every ability, generate early, tweak within the balance curve."""

import pytest

from app.characters import book
from app.rules import abilities as abl
from tests.test_characters import base_choices, world  # noqa: F401  (fixture)


def _first_class(client, wid):
    return client.get(f"/api/worlds/{wid}/character-options").json()["classes"][0]


def test_preview_and_generate_before_any_hero(world):  # noqa: F811
    client, wid = world
    k = _first_class(client, wid)
    url = f"/api/worlds/{wid}/classes/{k['id']}/abilities"
    r = client.get(url).json()
    assert r["generated"] is False and r["abilities"] == []
    assert r["limits"]["max_tier"]["1"] <= 1
    r = client.post(url + "/generate").json()
    assert r["generated"] and len(r["abilities"]) >= 3
    assert all(a["summary"] for a in r["abilities"])  # locked ones included, numbers worked out
    assert max(a["level"] for a in r["abilities"]) > 1


def test_tweak_saves_and_reaches_heroes(world):  # noqa: F811
    client, wid = world
    opts = client.get(f"/api/worlds/{wid}/character-options").json()
    pc = client.post(f"/api/worlds/{wid}/characters", json=base_choices(opts)).json()
    url = f"/api/worlds/{wid}/classes/{pc['class']['id']}/abilities"
    abilities = client.get(url, params={"character_id": pc["id"]}).json()["abilities"]
    first = next(a for a in abilities if a["level"] == 1)
    edited = [{**a, "name": "Renamed Thing", "description": "New words."} if a is first else a for a in abilities]
    r = client.put(url, json={"abilities": edited})
    assert r.status_code == 200, r.text
    hero = client.get(f"/api/worlds/{wid}/characters/{pc['id']}").json()
    assert "Renamed Thing" in [p["name"] for p in hero["powers"]]
    # and the edit can be undone from the editor's history
    hist = client.get(f"/api/worlds/{wid}/editor/history").json()
    assert hist[0]["label"].endswith("abilities")
    client.post(f"/api/worlds/{wid}/editor/history/{hist[0]['id']}/undo")
    hero = client.get(f"/api/worlds/{wid}/characters/{pc['id']}").json()
    assert "Renamed Thing" not in [p["name"] for p in hero["powers"]]


def _base(role):
    return [dict(a) for a in abl.default_progression(role)]


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda xs: xs[-1].update(level=1, tier=5), "tier"),
        (lambda xs: xs[0].update(name=""), "name"),
        (lambda xs: xs[1].update(name=xs[0]["name"]), "Two abilities"),
        (lambda xs: [x.update(tier=1) for x in xs if x["level"] == 1 and x["tier"] == 0], "at-will"),
        (lambda xs: xs[0].update(effect="heal", condition="stunned"), "condition"),
        (lambda xs: xs.extend([{**xs[-1], "name": f"Extra {i}"} for i in range(12)]), "at most"),
    ],
)
def test_limits_are_kept(change, message):
    xs = _base("martial")
    change(xs)
    with pytest.raises(book.BookError, match=message):
        book.check("martial", xs)


def test_stun_needs_tier_two_and_casters_keep_a_level_one_spell():
    xs = _base("caster")
    strike = next(a for a in xs if a["effect"] in ("attack", "blast") and a["tier"] == 1)
    strike["condition"] = "stunned"
    with pytest.raises(book.BookError, match="stunning"):
        book.check("caster", xs)
    xs = [a for a in _base("caster") if not (a["level"] == 1 and a["tier"] >= 1)]
    with pytest.raises(book.BookError, match="tier 1 ability at level 1"):
        book.check("caster", xs)
    assert book.check("caster", _base("caster"))  # the defaults themselves are legal


def test_no_tweaks_mid_fight(world, monkeypatch):  # noqa: F811
    client, wid = world
    k = _first_class(client, wid)
    url = f"/api/worlds/{wid}/classes/{k['id']}/abilities"
    abilities = client.post(url + "/generate").json()["abilities"]
    monkeypatch.setattr("app.api.classes.get_play", lambda store: {"combat": {"round": 1}})
    assert client.put(url, json={"abilities": abilities}).status_code == 409


def test_redraft_is_not_saved(world):  # noqa: F811
    client, wid = world
    k = _first_class(client, wid)
    url = f"/api/worlds/{wid}/classes/{k['id']}/abilities"
    saved = client.post(url + "/generate").json()["abilities"]
    r = client.post(url + "/draft", json={"guidance": "more ice"})
    assert r.status_code == 200 and r.json()["abilities"]
    assert client.get(url).json()["abilities"] == saved
