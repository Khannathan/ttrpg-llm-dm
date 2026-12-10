"""Pets: tamed from the region's animals, bought, or found; one active pet fights as a small
ally, adds to one kind of check, fetches things, and levels up."""

import random

from app.play import pets as pet_
from app.play import rations as food
from app.play.cards import engine as eng
from app.worldgen import nature
from tests.conftest import as_hero
from tests.test_grind import _cards, _play_out, _store, _sturdy
from tests.test_play import game  # noqa: F401  (fixture)

WOLF = {"name": "Ash wolf", "tier": 2, "description": "A grey hound of the hills.", "attack_name": "snapping jaws", "temperament": "wary"}


def _with_animals(store, hex_):
    region = nature.region_at(store, hex_)
    meta = dict(store.get_world_meta(nature.META) or {})
    key = region["name"].strip().lower()
    meta[key] = {**(meta.get(key) or {}), "animals": [WOLF, {**WOLF, "name": "Moss hawk", "tier": 1}]}
    store.set_world_meta(nature.META, meta)


def test_a_pet_has_a_knack_grows_and_fights():
    pet = pet_.make(WOLF, "tamed")
    assert pet["knack"] == "nose" and pet["rarity"] == "uncommon" and pet["level"] == 1
    assert pet_.knack_of("Moss hawk") == "eyes"
    sheet = {"pets": {"owned": [pet], "active": pet["id"]}}
    assert pet_.check_bonus(sheet, "Survival") >= 1 and pet_.check_bonus(sheet, "Stealth") == 0
    weak = pet_.fighter(pet, 10)
    assert pet_.gain(pet, pet_.xp_for(10))
    assert pet["level"] == 10 and pet_.fighter(pet, 10)["max_hp"] > weak["max_hp"]
    assert weak["helper"] and weak["controlled"] == "ai" and weak["pet"] == pet["id"]


def test_the_active_pet_joins_every_fight_without_a_party_spot(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    _sturdy(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    sheet = store.get_character(pc["id"])
    pet = pet_.make(WOLF, "tamed")
    pet_.adopt(sheet, pet)
    keep = {k: v for k, v in sheet.items() if k not in ("id", "owner", "name", "created_at")}
    store.put_character(sheet["name"], keep, owner=sheet["owner"], character_id=sheet["id"])
    from app.play import grind

    spot = grind.compute(store)[0]
    store.set_meta("party", {"hex": spot["hex"]})
    state = client.post(f"/api/worlds/{wid}/play/grind/fight").json()
    battle = store.get_meta("play")["combat"]
    pets_in = [f for f in battle["fighters"] if f.get("pet")]
    assert [f["name"] for f in pets_in] == [pet["name"]]
    _play_out(client, wid, state)
    after = pet_.active(store.get_character(pc["id"]))
    assert after["xp"] > 0


def test_taming_buying_and_managing(game):
    client, wid, pc, _ = game
    _cards(client, wid, pc)
    store = _store(client, wid)
    as_hero(pc["id"])
    hex_ = store.get_meta("party")["hex"]
    _with_animals(store, hex_)
    view = client.get(f"/api/worlds/{wid}/play/pets").json()
    assert {a["name"] for a in view["wild"]} == {"Ash wolf", "Moss hawk"}
    assert all(a["dc"] >= 11 for a in view["wild"])
    before = food.rations_in(store.get_character(pc["id"]))
    tamed = False
    for _ in range(8):  # a few tries: each costs a ration
        r = client.post(f"/api/worlds/{wid}/play/pets/tame", json={"animal": "Moss hawk"})
        if r.status_code != 200:
            break
        if pet_.of(store.get_character(pc["id"]))["owned"]:
            tamed = True
            break
    assert food.rations_in(store.get_character(pc["id"])) < before
    if tamed:
        mine = client.get(f"/api/worlds/{wid}/play/pets").json()["pets"]
        assert mine[0]["active"] and mine[0]["skill"] == "Perception"
        pid = mine[0]["id"]
        v = client.post(f"/api/worlds/{wid}/play/pets/manage", json={"pet_id": pid, "action": "rename", "name": "Pip"}).json()
        assert v["pets"][0]["name"] == "Pip"
        v = client.post(f"/api/worlds/{wid}/play/pets/manage", json={"pet_id": pid, "action": "rest"}).json()
        assert not v["pets"][0]["active"]
        v = client.post(f"/api/worlds/{wid}/play/pets/manage", json={"pet_id": pid, "action": "release"}).json()
        assert v["pets"] == []
    assert client.post(f"/api/worlds/{wid}/play/pets/tame", json={"animal": "Dragon"}).status_code == 400


def test_sellers_and_drops():
    rng = random.Random(2)
    found = [pet_.roll_drop(rng, [{"threat": "boss"}], [WOLF]) for _ in range(2000)]
    got = [f for f in found if f]
    assert 10 <= len(got) <= 80 and got[0]["source"] == "found"
    assert pet_.roll_drop(rng, [{"threat": "boss"}], []) is None
    sheet = {}
    for _ in range(pet_.MAX_OWNED):
        pet_.adopt(sheet, pet_.make(WOLF, "x"))
    try:
        pet_.adopt(sheet, pet_.make(WOLF, "x"))
        raise AssertionError("adopted past the limit")
    except ValueError:
        pass
    assert eng is not None
