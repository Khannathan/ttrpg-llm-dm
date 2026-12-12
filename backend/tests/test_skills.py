"""Skills I: gathering, run by code on a timer, with banks and the world's own materials."""

import random

import pytest

from app.play.hubs import travel as session_travel
from app.play import parties, session
from app.skills import bank as bnk
from app.skills import catalog as cat
from app.skills import service
from app.skills import training as trn
from app.skills.spots import spots_at
from tests.conftest import as_hero
from tests.test_play import game  # noqa: F401  (the fixture)


@pytest.fixture(autouse=True)
def _no_ambushes(monkeypatch):
    monkeypatch.setattr(session_travel, "roll_encounter", lambda *a, **k: None)


def _seq(*values):
    """Hands out these rolls in turn."""
    rolls = iter(values)

    class R(random.Random):
        def random(self):
            return next(rolls)

        def randint(self, a, b):
            return a

    return R(1)


def _always(rng_value):
    class R(random.Random):
        def random(self):
            return rng_value

        def randint(self, a, b):
            return a

    return R(1)


# --- the curve ----------------------------------------------------------------------------


def test_the_xp_curve_follows_the_classic_table():
    assert cat.XP_AT[1] == 0 and cat.XP_AT[2] == 83 and cat.XP_AT[99] == 13_034_431
    assert cat.level_for(0) == 1 and cat.level_for(82) == 1 and cat.level_for(83) == 2
    assert cat.level_for(10**9) == 99
    p = cat.progress(83 + 10)
    assert p["level"] == 2 and 0 < p["pct"] < 100
    assert cat.progress(cat.XP_AT[99])["pct"] == 100


def test_better_skill_means_better_odds_but_never_certainty():
    assert cat.success_chance(1, 0) < cat.success_chance(20, 0) <= 0.95
    assert cat.success_chance(99, 0) == 0.95
    assert cat.success_chance(30, 2) == pytest.approx(0.45)
    assert cat.interval(5) > cat.interval(0)


# --- the world ----------------------------------------------------------------------------


def _land_with(store, skill_id=None):
    size = store.get_world_meta("map_size")
    for r in range(size["rows"]):
        for c in range(size["cols"]):
            found = spots_at(store, [c, r])
            if any(s["skill"] == skill_id for s in found) if skill_id else found:
                return [c, r], found
    raise AssertionError(f"no tile with {skill_id}")


def _put(store, hero_id, hex_):
    as_hero(parties.adventure_of(store, hero_id))
    party = dict(store.get_meta("party") or {})
    party["hex"] = list(hex_)
    store.set_meta("party", party)


def _started(game_):
    client, wid, pc, dm = game_
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = client.app.state.app.worlds.open(wid)
    return client, wid, pc, store


def test_spots_come_from_the_map_and_are_the_same_for_everyone(game):
    client, wid, pc, store = _started(game)
    hex_, found = _land_with(store)
    assert found == spots_at(store, hex_)
    assert all(0 <= s["tier"] < cat.TIERS for s in found)
    assert not any(cat.skill(store, s["skill"])["group"] == "making" for s in found)
    api = client.get(f"/api/worlds/{wid}/skills/spots", params={"col": hex_[0], "row": hex_[1]}).json()
    assert [s["skill"] for s in api] == [s["skill"] for s in found] and api[0]["name"]


def test_worlds_get_their_own_material_names(game):
    client, wid, pc, store = _started(game)
    names = cat.materials(store)
    assert set(names) >= {"metals", "woods", "fish", "herbs", "beasts"}
    assert all(len(v) == cat.TIERS for v in names.values())
    mining = cat.skill(store, "mining")
    assert cat.product(store, mining, 0).endswith(names["metals"][0]) or names["metals"][0] in cat.product(store, mining, 0)


def test_generated_skills_rename_the_twelve_templates(game):
    client, wid, pc, store = _started(game)
    store.set_world_meta("skill_names", [{"id": "mining", "name": "Delving", "text": "Cutting ore from the deep."}])
    s = cat.skill(store, "mining")
    assert s["name"] == "Delving" and s["group"] == "gathering"
    assert cat.skill(store, "fishing")["name"] == "Fishing"


# --- training -----------------------------------------------------------------------------


def _train_somewhere(client, wid, pc, store, skill_id="mining", minutes=5, away=True):
    hex_, _ = _land_with(store, skill_id)
    _put(store, pc["id"], hex_)
    body = {"skill": skill_id, "tier": 0, "minutes": minutes, "away": away}
    r = client.post(f"/api/worlds/{wid}/skills/train", json=body)
    assert r.status_code == 200, r.text
    return r.json(), hex_


def test_training_runs_by_the_clock_and_pays_out(game):
    client, wid, pc, store = _started(game)
    view, hex_ = _train_somewhere(client, wid, pc, store)
    t = view["training"]
    assert t["status"] == "active" and t["until"] - t["started"] == 5 * 60
    # Two minutes later, with every try a success.
    events = service.settle(store, pc["id"], now=t["started"] + 120, rng=_always(0.1))
    hero = store.get_character(pc["id"])
    tries = int(120 // cat.interval(0))
    assert hero["training"]["made"] == tries
    ore = next(i for i in hero["inventory"] if i["kind"] == "material")
    assert ore["qty"] == tries and ore["material"]["skill"] == "mining" and ore["price"] == cat.TIER_PRICE[0]
    assert hero["skill_xp"]["mining"] == pytest.approx(tries * cat.TIER_XP[0])
    assert any(e["type"] == "level" for e in events)
    # Past the end, it stops and says so in the story.
    service.settle(store, pc["id"], now=t["until"] + 60, rng=_always(0.1))
    hero = store.get_character(pc["id"])
    assert hero["training"]["status"] == "stopped"
    log = client.get(f"/api/worlds/{wid}/play").json()["messages"]
    assert any(m["kind"] == "skill" and "finish" in m["text"] for m in log)


def test_you_cant_train_beyond_your_level_or_away_from_a_spot(game):
    client, wid, pc, store = _started(game)
    hex_, _ = _land_with(store, "mining")
    _put(store, pc["id"], hex_)
    r = client.post(f"/api/worlds/{wid}/skills/train", json={"skill": "mining", "tier": 3, "minutes": 5})
    assert r.status_code == 400
    r = client.post(f"/api/worlds/{wid}/skills/train", json={"skill": "smithing", "tier": 0, "minutes": 5})
    assert r.status_code == 400 and "here" in r.json()["detail"]
    r = client.post(f"/api/worlds/{wid}/skills/train", json={"skill": "mining", "tier": 0, "minutes": 31})
    assert r.status_code == 422


def test_a_full_pack_stops_gathering(game):
    client, wid, pc, store = _started(game)
    view, _ = _train_somewhere(client, wid, pc, store)
    hero = store.get_character(pc["id"])
    hero["inventory"] = [i for i in hero["inventory"] if i.get("equipped")] + [
        {"id": f"junk{n}", "kind": "trinket", "name": f"Pebble {n}", "qty": 1, "equipped": False} for n in range(cat.PACK_SLOTS)
    ]
    service.save(store, hero)
    service.settle(store, pc["id"], now=view["training"]["started"] + 60, rng=_always(0.1))
    hero = store.get_character(pc["id"])
    assert hero["training"]["status"] == "stopped" and "full" in hero["training"]["reason"]


def test_stop_and_moving_end_training(game):
    client, wid, pc, store = _started(game)
    _train_somewhere(client, wid, pc, store)
    view = client.post(f"/api/worlds/{wid}/skills/stop").json()
    assert view["training"]["status"] == "stopped"
    view, hex_ = _train_somewhere(client, wid, pc, store)
    _put(store, pc["id"], [hex_[0] + 1, hex_[1]])
    service.settle(store, pc["id"])
    assert store.get_character(pc["id"])["training"]["reason"] == "You've moved on."


def test_a_fight_stops_training(game):
    client, wid, pc, store = _started(game)
    _train_somewhere(client, wid, pc, store)
    hero = store.get_character(pc["id"])
    session._stop_training(store, "A fight breaks out!", hero)
    assert hero["training"]["status"] == "stopped"  # the caller saves its own copy


def test_thieving_pays_in_gold_and_getting_caught_costs_standing():
    sheet = {"skill_xp": {}, "gold": 0, "inventory": []}

    class Store:
        def get_world_meta(self, key):
            return None

        get_meta = get_world_meta

    sheet["training"] = {"skill": "thieving", "tier": 0, "status": "active", "until": 100, "next_at": 0,
                         "made": 0, "tries": 0, "xp": 0, "gold": 0, "product": "", "label": ""}  # fmt: skip
    trn.advance(Store(), sheet, now=10, rng=_always(0.1))
    assert sheet["gold"] > 0 and sheet["training"]["gold"] == sheet["gold"]
    sheet["training"].update(status="active", next_at=0)
    sheet["skill_xp"] = {}
    events = trn.advance(Store(), sheet, now=10, rng=_seq(0.5, 0.9, 0.1))  # no interruption, a miss, noticed
    assert any(e["type"] == "caught" for e in events) and sheet["training"]["status"] == "stopped"


def test_training_not_set_to_go_on_stops_when_you_leave(game):
    client, wid, pc, store = _started(game)
    view, _ = _train_somewhere(client, wid, pc, store, away=False)
    host = client.app.state.app.accounts.host()["id"]
    out = service.tick_world(store, set(), host, now=view["training"]["started"] + 60)
    assert out[pc["id"]][0]["reason"] == "left"
    hero = store.get_character(pc["id"])
    assert hero["training"]["status"] == "stopped" and hero["training"]["made"] == 0


def test_training_goes_on_at_half_speed_for_six_hours_while_you_are_away(game):
    client, wid, pc, store = _started(game)
    view, _ = _train_somewhere(client, wid, pc, store, minutes=5)
    host = client.app.state.app.accounts.host()["id"]
    start = view["training"]["started"]
    left = start + 10
    service.tick_world(store, set(), host, now=left, rng=_always(0.1))
    t = store.get_character(pc["id"])["training"]
    assert t["status"] == "active" and t["offline"] and t["until"] == left + trn.AWAY_HOURS * 3600
    tries = t["tries"]
    # An hour away, ticked every minute: half as many tries as an hour here would make.
    for minute in range(1, 61):
        service.tick_world(store, set(), host, now=left + minute * 60, rng=_always(0.1))
    t = store.get_character(pc["id"])["training"]
    from app.skills import catalog as cat

    here_tries = 3600 / cat.interval(0)
    assert abs((t["tries"] - tries) - here_tries / trn.AWAY_SLOWER) <= 2
    # The server is off for two hours: that time doesn't count.
    before = t["tries"]
    service.tick_world(store, set(), host, now=left + 3 * 3600, rng=_always(0.1))
    t = store.get_character(pc["id"])["training"]
    assert t["tries"] - before <= 1 and t["until"] > left + trn.AWAY_HOURS * 3600
    # Coming back stops it, with the summary in the log.
    out = service.tick_world(store, {host}, host, now=left + 3 * 3600 + 30, rng=_always(0.1))
    assert out[pc["id"]][-1]["reason"] == "back"
    hero = store.get_character(pc["id"])
    assert hero["training"]["status"] == "stopped" and "while you were away" in hero["training"]["reason"]


def test_the_ticker_trains_heroes_whose_players_are_here(game):
    client, wid, pc, store = _started(game)
    view, _ = _train_somewhere(client, wid, pc, store)
    app = client.app.state.app
    host = app.accounts.host()["id"]
    out = service.tick_world(store, {host}, host, now=view["training"]["started"] + 30, rng=_always(0.1))
    assert pc["id"] in out
    assert store.get_character(pc["id"])["training"]["tries"] > 0


# --- banks --------------------------------------------------------------------------------


def test_bank_deposit_and_withdraw_in_town(game):
    client, wid, pc, store = _started(game)
    view = client.get(f"/api/worlds/{wid}/skills").json()
    assert view["bank"]["open"], "heroes start in a settlement"
    hero = store.get_character(pc["id"])
    trn_item = trn.material_item(store, cat.skill(store, "mining"), 0, qty=5)
    from app.rules import items as itm

    itm.add_item(hero, trn_item)
    service.save(store, hero)
    view = client.post(f"/api/worlds/{wid}/skills/bank/deposit", json={"item_id": trn_item["id"], "qty": 3}).json()
    assert view["bank"]["items"][0]["qty"] == 3
    left = next(i for i in view["inventory"] if i["kind"] == "material")
    assert left["qty"] == 2
    banked = view["bank"]["items"][0]["id"]
    view = client.post(f"/api/worlds/{wid}/skills/bank/withdraw", json={"item_id": banked}).json()
    assert not view["bank"]["items"]
    assert next(i for i in view["inventory"] if i["kind"] == "material")["qty"] == 5


def test_banks_are_per_player(game):
    client, wid, pc, store = _started(game)
    hero = store.get_character(pc["id"])
    item = trn.material_item(store, cat.skill(store, "fishing"), 0, qty=2)
    hero["inventory"].append(item)
    bnk.deposit(store, "host-acct", hero, item["id"])
    assert bnk.contents(store, "host-acct") and not bnk.contents(store, "someone-else")


# --- agility ------------------------------------------------------------------------------


def test_agility_makes_rough_country_quicker():
    assert trn.agility_factor(1) == 1.0
    assert trn.agility_factor(99) == pytest.approx(0.7)
    assert trn.agility_factor(50) < 1.0


def test_view_lists_all_twelve_skills(game):
    client, wid, pc, store = _started(game)
    view = client.get(f"/api/worlds/{wid}/skills").json()
    assert len(view["skills"]) == 12 and view["total_level"] == 12
    assert view["pack"]["slots"] == cat.PACK_SLOTS
    assert {s["group"] for s in view["skills"]} == {"gathering", "making", "other"}


def test_materials_step_names_them_for_old_worlds(game):
    client, wid, pc, store = _started(game)
    store.set_world_meta("materials", None)
    from app.llm.fake import FakeLLMService

    client.app.state.app.llm = FakeLLMService()
    r = client.post(f"/api/worlds/{wid}/skills/materials")
    assert r.status_code == 200, r.text
    assert store.get_world_meta("materials")
