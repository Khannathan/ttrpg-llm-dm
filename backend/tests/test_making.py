"""Skills II: making things from what you gather, and townsfolk's jobs."""

import pytest

from app.rules import items as itm
from app.skills import catalog as cat
from app.skills import jobs as jbs
from app.skills import recipes as rcp
from app.skills import service
from app.skills import training as trn
from tests.test_play import game  # noqa: F401  (the fixture)
from tests.test_skills import _always, _seq, _started


def _give(store, hero_id, kind, tier, qty):
    hero = store.get_character(hero_id)
    if kind == "bars":
        item = rcp.make_output(store, rcp.get(f"smithing:bar:{tier}"), "")
        item["qty"] = qty
    else:
        skill = next(s for s in cat.SKILLS if s.get("material") == kind and s["group"] == "gathering")
        item = trn.material_item(store, skill, tier, qty=qty)
    itm.add_item(hero, item)
    service.save(store, hero)


def _set_level(store, hero_id, skill, level):
    hero = store.get_character(hero_id)
    hero.setdefault("skill_xp", {})[skill] = cat.XP_AT[level]
    service.save(store, hero)


def test_recipe_book():
    assert rcp.get("smithing:bar:0")["inputs"] == [{"kind": "metals", "tier": 0, "qty": 2}]
    assert "smithing:plate:0" not in rcp.RECIPES and "smithing:plate:2" in rcp.RECIPES
    longsword = rcp.get("smithing:longsword:3")
    assert longsword["need"] == cat.TIER_LEVEL[3] + 6
    # Crafted gear never beats the best loot: rare (+2) at most.
    assert set(rcp.RARITY_BY_TIER) <= set(itm.RARITIES) and rcp.RARITY_BY_TIER[-1] == "rare"
    assert all(r["need"] <= cat.MAX_LEVEL for r in rcp.RECIPES.values())


def test_names_follow_the_worlds_materials(game):
    client, wid, pc, store = _started(game)
    store.set_world_meta("materials", {"metals": ["Brass"], "fish": ["Carp"], "herbs": ["Rue"]})
    assert rcp.output_name(store, rcp.get("smithing:bar:0")) == "Brass bar"
    assert rcp.output_name(store, rcp.get("smithing:longsword:0")) == "Brass longsword"
    assert rcp.output_name(store, rcp.get("cooking:fish:0")) == "Cooked carp"
    assert rcp.output_name(store, rcp.get("alchemy:potion:0")) == "Rue draught"
    sword = rcp.make_output(store, rcp.get("smithing:longsword:4"), "Ysolde")
    assert sword["kind"] == "weapon" and sword["rarity"] == "rare" and sword["bonus"] == 2 and sword["crafted_by"] == "Ysolde"


def test_smelt_then_forge_in_town(game):
    client, wid, pc, store = _started(game)
    _give(store, pc["id"], "metals", 0, 6)
    view = client.get(f"/api/worlds/{wid}/skills").json()
    bar = next(r for r in view["make"] if r["recipe"] == "smithing:bar:0")
    assert bar["ok"] and bar["can_make"] == 3 and bar["inputs"][0]["have"] == 6
    view = client.post(f"/api/worlds/{wid}/skills/make", json={"recipe": "smithing:bar:0", "count": 10}).json()
    t = view["training"]
    assert t["count"] == 3, "no more than the ore allows"
    service.settle(store, pc["id"], now=t["started"] + 60, rng=_always(0.1))
    hero = store.get_character(pc["id"])
    assert hero["training"]["status"] == "stopped" and hero["training"]["made"] == 3
    bars = next(i for i in hero["inventory"] if (i.get("material") or {}).get("kind") == "bars")
    assert bars["qty"] == 3 and not any((i.get("material") or {}).get("kind") == "metals" for i in hero["inventory"])
    assert hero["skill_xp"]["smithing"] > 0
    # Then a dagger from one bar.
    view = client.post(f"/api/worlds/{wid}/skills/make", json={"recipe": "smithing:dagger:0", "count": 1}).json()
    service.settle(store, pc["id"], now=view["training"]["started"] + 30, rng=_always(0.1))
    hero = store.get_character(pc["id"])
    dagger = next(i for i in hero["inventory"] if i.get("crafted_by") == "Ysolde")
    assert dagger["kind"] == "weapon" and dagger["damage"] == "1d4"
    log = client.get(f"/api/worlds/{wid}/play").json()["messages"]
    assert any(m["kind"] == "skill" and "make" in m["text"] for m in log)


def test_level_and_materials_gate_recipes(game):
    client, wid, pc, store = _started(game)
    r = client.post(f"/api/worlds/{wid}/skills/make", json={"recipe": "smithing:bar:0", "count": 1})
    assert r.status_code == 400 and "materials" in r.json()["detail"]
    _give(store, pc["id"], "metals", 2, 4)
    r = client.post(f"/api/worlds/{wid}/skills/make", json={"recipe": "smithing:bar:2", "count": 1})
    assert r.status_code == 400  # needs level 30 (and isn't even listed yet at level 1)
    _set_level(store, pc["id"], "smithing", 30)
    r = client.post(f"/api/worlds/{wid}/skills/make", json={"recipe": "smithing:bar:2", "count": 1})
    assert r.status_code == 200, r.text


def test_workbench_needs_a_town_but_a_fire_doesnt(game):
    client, wid, pc, store = _started(game)
    sheet = {"inventory": [], "skill_xp": {}}
    herbs = trn.material_item(store, cat.skill(store, "herbalism"), 0, qty=2)
    fish = trn.material_item(store, cat.skill(store, "fishing"), 0, qty=1)
    sheet["inventory"] += [herbs, fish]
    away = {o["recipe"]: o for o in rcp.options(store, sheet, False, trn.levels(sheet))}
    assert not away["alchemy:potion:0"]["ok"] and "workbench" in away["alchemy:potion:0"]["why"]
    assert away["cooking:fish:0"]["ok"]
    home = {o["recipe"]: o for o in rcp.options(store, sheet, True, trn.levels(sheet))}
    assert home["alchemy:potion:0"]["ok"]


def test_cooking_can_burn_and_food_heals(game):
    client, wid, pc, store = _started(game)
    _give(store, pc["id"], "fish", 0, 2)
    view = client.post(f"/api/worlds/{wid}/skills/make", json={"recipe": "cooking:fish:0", "count": 2}).json()
    # The first try burns, the second cooks.
    service.settle(store, pc["id"], now=view["training"]["started"] + 20, rng=_seq(0.99, 0.1))
    hero = store.get_character(pc["id"])
    t = hero["training"]
    assert t["lost"] == 1 and t["made"] == 1 and t["status"] == "stopped"
    food = next(i for i in hero["inventory"] if i.get("food"))
    assert food["kind"] == "consumable" and food["heal"] == rcp.FOOD_HEAL[0]
    # Eat it.
    hero["hp"] = 1
    service.save(store, hero)
    state = client.post(f"/api/worlds/{wid}/play/use", json={"item_id": food["id"]})
    assert state.status_code == 200, state.text
    assert any(m["text"].startswith("You eat") for m in state.json()["messages"])


def test_jobs_pay_once_and_raise_standing(game):
    client, wid, pc, store = _started(game)
    view = client.get(f"/api/worlds/{wid}/skills").json()
    assert view["jobs"], "every settlement posts jobs"
    job = view["jobs"][0]
    assert job["gold"] > 0 and job["have"] == 0
    r = client.post(f"/api/worlds/{wid}/skills/jobs", json={"job_id": job["id"]})
    assert r.status_code == 400
    # Bring the goods.
    hero = store.get_character(pc["id"])
    for _ in range(job["qty"]):
        itm.add_item(hero, {**itm.make_item("material", job["item"]), "material": {"kind": "x", "tier": 0}})
    gold = hero["gold"]
    service.save(store, hero)
    view = client.post(f"/api/worlds/{wid}/skills/jobs", json={"job_id": job["id"]}).json()
    done = next(j for j in view["jobs"] if j["id"] == job["id"])
    assert done["done_by"] == "Ysolde"
    hero = store.get_character(pc["id"])
    assert hero["gold"] == gold + job["gold"] and hero["skill_xp"][job["skill"]] == job["xp"]
    assert client.post(f"/api/worlds/{wid}/skills/jobs", json={"job_id": job["id"]}).status_code == 400


def test_job_board_is_the_same_for_everyone_and_changes_daily(game):
    client, wid, pc, store = _started(game)
    town = next(e for e in store.list_entities("settlement"))
    assert jbs.board(store, town, 3) == jbs.board(store, town, 3)
    assert [j["id"] for j in jbs.board(store, town, 3)] != [j["id"] for j in jbs.board(store, town, 4)]


def test_full_pack_stops_making_without_losing_materials(game):
    client, wid, pc, store = _started(game)
    _give(store, pc["id"], "bars", 0, 2)
    hero = store.get_character(pc["id"])
    hero["inventory"] += [{"id": f"j{n}", "base": "trinket", "kind": "gear", "name": f"Pebble {n}", "rarity": "common", "qty": 1, "equipped": False, "description": ""} for n in range(trn.free_slots(hero))]
    service.save(store, hero)
    hero = store.get_character(pc["id"])
    assert trn.free_slots(hero) == 0
    trn.start_make(store, hero, None, True, "smithing:dagger:0", 2, now=100)
    trn.advance(store, hero, now=200, rng=_always(0.1))
    # The bars stack held 2; one dagger would need a new slot once 1 bar is left.
    assert hero["training"]["status"] == "stopped" and "full" in hero["training"]["reason"]
    assert rcp.have(hero, "bars", 0) == 2


@pytest.mark.parametrize("tier", range(cat.TIERS))
def test_potions_heal_more_at_higher_tiers(tier):
    assert rcp.POTION_HEAL[tier] and (tier == 0 or rcp.POTION_HEAL[tier] != rcp.POTION_HEAL[tier - 1])
