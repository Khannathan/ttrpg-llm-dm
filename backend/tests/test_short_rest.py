"""Short rests: twice a day, heal a hit die and refill the technique pool, never spell slots."""

from app.characters import powers as pw
from app.play import session
from app.rules import abilities as abl

from tests.test_play import game  # noqa: F401  (fixture)


def _store(client, wid):
    return client.app.state.app.worlds.open(wid)


def _fighter(client, wid, pc):
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = _store(client, wid)
    hero = store.get_character(pc["id"])
    hero.update(class_role="martial", pool_name="Grit", level=3)
    abl.refresh_powers(hero, pw.progression_of(store, hero), pw.ruleset_of(store, hero), rest=True)
    session._save_character(store, hero)
    return store, hero


def test_short_rest_refills_the_pool_and_heals(game):
    client, wid, pc, dm = game
    store, hero = _fighter(client, wid, pc)
    hero = store.get_character(pc["id"])
    hero["resources"]["focus"]["points"] = 0
    hero["hp"] = 1
    session._save_character(store, hero)
    state = client.post(f"/api/worlds/{wid}/play/short-rest").json()
    after = state["character"]
    assert after["resources"]["focus"]["points"] == after["resources"]["focus"]["max"]
    assert after["hp"] > 1
    assert state["short_rests_left"] == 1
    note = [m for m in state["messages"] if m["kind"] == "rest"][-1]["text"]
    assert note.startswith("You take a short rest.") and "Focus" in note


def test_two_short_rests_a_day_then_a_new_day_resets(game):
    client, wid, pc, dm = game
    _fighter(client, wid, pc)
    for _ in range(2):
        assert client.post(f"/api/worlds/{wid}/play/short-rest").status_code == 200
    r = client.post(f"/api/worlds/{wid}/play/short-rest")
    assert r.status_code == 400 and "two short rests" in r.text
    from app.play import clock

    clock.advance(client.app.state.app.worlds.open(wid), clock.REAL_SECONDS_PER_DAY)
    assert client.get(f"/api/worlds/{wid}/play").json()["short_rests_left"] == 2


def test_limited_uses_wait_for_camp(game):
    client, wid, pc, dm = game
    store, hero = _fighter(client, wid, pc)
    hero = store.get_character(pc["id"])
    hero.update(class_role="caster")
    abl.refresh_powers(hero, pw.progression_of(store, hero), pw.ruleset_of(store, hero), rest=True)
    res = hero["resources"]
    res["uses"] = {k: 0 for k in res["uses"]}
    before = dict(res["uses"])
    abl.short_rest(res)
    assert res["uses"] == before
