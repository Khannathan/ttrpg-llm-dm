import random

import pytest

from app.play import combat as cmb
from app.rules import abilities as abl
from app.rules import leveling as lvl
from app.rules import levels as lv
from app.rules.dice import Dice
from tests.test_play import game, quiet_turn  # noqa: F401  (fixture)


def caster(level=1, ruleset="5e_like", role="caster"):
    """A hero at the start of rank ``level`` (the old ten-level scale classes are written for)."""
    level = lv.first_level(level)
    s = {
        "id": "pc:x",
        "name": "Ilse",
        "level": level,
        "xp": lvl.XP_TABLE[level - 1],
        "ruleset": ruleset,
        "class_role": role,
        "primary_abilities": ["INT"],
        "proficiency_bonus": lvl.proficiency_for(level),
        "hit_die": 6,
        "abilities": {a: {"score": 16 if a == "INT" else 12, "mod": 3 if a == "INT" else 1} for a in ["STR", "DEX", "CON", "INT", "WIS", "CHA"]},
        "save_proficiencies": [],
        "skill_proficiencies": [],
        "hp": 10,
        "max_hp": 10,
        "armor_class": 12,
        "initiative": 1,
        "inventory": [],
        "features": [],
    }
    abl.refresh_powers(s, abl.default_progression(role), ruleset, rest=True)
    return s


def test_progression_is_made_legal():
    drafts = [
        {"name": "Doom", "level": 1, "effect": "blast", "tier": 5, "area": True, "description": "x"},
        {"name": "doom", "level": 3, "effect": "attack", "tier": 1, "area": False, "description": "dupe"},
        {"name": "Glow", "level": 2, "effect": "nonsense", "tier": 1, "area": True, "description": "y"},
        {"name": "Blade", "level": 4, "effect": "strike", "tier": 2, "area": False, "description": "z"},
    ]
    prog = abl.build_progression("caster", drafts)
    names = [p["name"] for p in prog]
    doom = next(p for p in prog if p["name"] == "Doom")
    assert doom["tier"] == 1  # nothing above tier 1 at level 1
    assert names.count("Doom") == 1 and "doom" not in names
    glow = next(p for p in prog if p["name"] == "Glow")
    assert glow["effect"] == "utility" and glow["area"] is False
    # An at-will attack is added when the draft has none.
    assert any(p["level"] == 1 and p["tier"] == 0 for p in prog)
    assert all(p["kind"] == "spell" for p in prog)
    assert all(p["kind"] == "technique" for p in abl.build_progression("martial", drafts))
    # Half casters climb tiers more slowly.
    assert abl.max_tier(5, "half") == 1 and abl.max_tier(5) == 3 and abl.max_tier(10) == 5


def test_numbers_come_from_the_sheet():
    s = caster()
    spark = next(p for p in s["powers"] if p["name"] == "Spark")
    burst = next(p for p in s["powers"] if p["name"] == "Searing Burst")
    assert abl.numbers(spark, s) == {"ability": "INT", "mod": 3, "dc": 13, "dice": "1d10+3", "bonus": 5}
    n = abl.numbers(burst, s)
    assert n["dc"] == 13 and n["dice"] == "3d6" and n["save"] == "DEX"
    assert "Uses a 1st-tier slot" in burst["summary"]


@pytest.mark.parametrize("ruleset", ["5e_like", "homebrew", "narrative"])
def test_costs_follow_the_ruleset(ruleset):
    s = caster(ruleset=ruleset)
    burst = next(p for p in s["powers"] if p["tier"] == 1)
    spark = next(p for p in s["powers"] if p["tier"] == 0)
    res = s["resources"]
    for _ in range(2):
        abl.spend(burst, res)
    if ruleset == "homebrew":
        assert res["points"] == 0
    elif ruleset == "narrative":
        assert res["uses"][burst["id"]] == 0
    else:
        assert res["slots"]["1"] == 0
    assert not abl.can_use(burst, res)[0]
    assert abl.spend(spark, res) == ""  # at will
    # A long rest brings it all back.
    abl.refresh_powers(s, abl.default_progression("caster"), ruleset, rest=True)
    assert abl.can_use(burst, s["resources"])[0]


def test_techniques_spend_the_class_pool():
    s = caster(level=3, role="martial")
    pool = s["resources"]["pool"]
    assert pool == {"name": "Grit", "points": 4, "max": 4}
    blow = next(p for p in s["powers"] if p["kind"] == "technique" and p["tier"] == 1)
    assert "Costs 1 Grit." in blow["summary"]
    for _ in range(4):
        assert abl.spend(blow, s["resources"]) == "1 Grit"
    ok, why = abl.can_use(blow, s["resources"])
    assert not ok and "Grit" in why
    # The pool carries into a fight (it doesn't reset per fight), and a short rest refills it.
    member = cmb._party_member(s, "pc", "player")
    assert not abl.can_use(blow, member.resources)[0]
    assert abl.short_rest(s["resources"]) == 4
    assert abl.can_use(blow, s["resources"])[0]


def test_pool_sizes_and_names():
    assert [abl.pool_max(lv, "full") for lv in (1, 5, 10)] == [2, 6, 11]
    assert [abl.pool_max(lv, "half") for lv in (1, 4, 10)] == [2, 3, 6]
    assert abl.pool_max(5, None) == 0
    assert caster(level=3, role="hybrid")["resources"]["pool"]["name"] == "Focus"
    assert "pool" not in caster(level=3)["resources"]  # pure casters have slots only
    s = caster(level=2, role="skirmisher")
    s["pool_name"] = "Nerve"
    abl.refresh_powers(s, abl.default_progression("skirmisher"), "5e_like")
    assert s["resources"]["pool"]["name"] == "Nerve"
    assert "Costs 1 Nerve." in next(p for p in s["powers"] if p["tier"] == 1)["summary"]


def test_pool_grows_on_level_up_and_keeps_spent_points():
    s = caster(level=3, role="martial")
    s["resources"]["pool"]["points"] = 1
    s["level"] = lv.first_level(4)
    abl.refresh_powers(s, abl.default_progression("martial"), "5e_like")
    assert s["resources"]["pool"] == {"name": "Grit", "points": 2, "max": 5}


def test_old_saves_without_a_pool_fall_back_to_once_per_fight():
    s = caster(level=3, role="martial")
    del s["resources"]["pool"]
    blow = next(p for p in s["powers"] if p["kind"] == "technique" and p["tier"] == 1)
    abl.spend(blow, s["resources"])
    assert not abl.can_use(blow, s["resources"])[0]


def test_leveling_adds_slots_and_new_spells():
    s = caster(level=2)
    s["level"] = lv.first_level(3) - 1  # the last level of rank 2: the next one opens rank 3
    s["xp"] = lv.xp_for(lv.first_level(3))
    s["resources"]["slots"]["1"] = 0
    klass = {"name": "Mage", "data": {"abilities": abl.default_progression("caster"), "features": []}}
    preview = lvl.preview(s, klass)
    assert preview["resources"] == "+1 1st-tier slot, +2 2nd-tier slot"
    assert [p["name"] for p in preview["powers"]] == ["Piercing Ray"]
    got = lvl.level_up(s, klass, lvl.LevelUpChoice())
    assert [p["name"] for p in got["powers"]] == ["Piercing Ray"]
    assert s["resources"]["slots"] == {"1": 1, "2": 2}  # spent slots stay spent; new ones arrive


def fight_with(sheet, foes=2, seed=3):
    dice = Dice(random.Random(seed))
    f = cmb.start_combat(dice, sheet, [{"name": "Goblin", "threat": "minion", "count": foes}])
    return dice, f


def test_casting_in_a_fight():
    s = caster(level=5)
    s["hp"] = s["max_hp"] = 40
    for seed in range(10):
        dice, f = fight_with(s, foes=3, seed=seed)
        if f.status != "active":
            continue
        pc = f.get("pc")
        burst = next(p for p in pc.powers if p["name"] == "Firestorm")
        cmb.player_action(dice, f, "ability", ability_id=burst["id"])
        entry = next(e for e in f.log if e["type"] == "power")
        assert entry["spent"] == "a 3rd-tier slot" and len(entry["targets"]) >= 2
        assert all("saved" in t and t["dc"] == 8 + 3 + 3 for t in entry["targets"])
        assert pc.resources["slots"]["3"] == 1
        assert "uses Firestorm" in cmb.describe_log_entry(entry)
        break
    else:
        pytest.fail("never got a turn")


def test_wards_soak_damage_and_heals_cap():
    a = cmb.Combatant(id="a", name="A", side="party", hp=5, max_hp=10, ac=10, attack_bonus=0, damage="1d4", attack_name="x", init_bonus=0, ward=4)
    assert cmb._hurt(None, a, 6) == 4 and a.hp == 3 and a.ward == 0
    s = caster(level=1, role="support")
    dice, f = fight_with(s, foes=1)
    pc = f.get("pc")
    pc.hp = pc.max_hp - 1
    heal = next(p for p in pc.powers if p["effect"] == "heal")
    entry = cmb.use_power(dice, f, pc, heal["id"], "pc")
    assert entry["targets"][0]["healed"] == 1 and pc.hp == pc.max_hp


def test_companions_heal_the_wounded():
    healer = caster(level=3, role="support")
    healer["id"] = "pc:healer"
    dice = Dice(random.Random(1))
    f = cmb.start_combat(dice, caster(level=3), [{"name": "Rat", "threat": "minion", "count": 1}], allies=[healer])
    ally = next(c for c in f.combatants if c.controlled == "ai")
    pc = f.get("pc")
    pc.hp = 1
    pick = cmb._best_power(ally, f)
    assert pick and pick[0]["effect"] == "heal" and pick[1] == "pc"


# ---- through the API ---------------------------------------------------------------


def test_heroes_get_their_class_abilities(game):  # noqa: F811
    client, wid, pc, _ = game
    assert pc["powers"] and pc["resources"]["ruleset"]
    store = client.app.state.app.worlds.open(wid)
    klass = store.get_entity(pc["class"]["id"])
    assert klass["data"]["abilities"]  # generated once and kept with the class
    assert {p["id"] for p in pc["powers"]} <= {a["id"] for a in klass["data"]["abilities"]}


def test_heroes_from_before_get_abilities_when_play_starts(game):  # noqa: F811
    client, wid, pc, _ = game
    store = client.app.state.app.worlds.open(wid)
    hero = store.get_character(pc["id"])
    for k in ("powers", "resources"):
        hero.pop(k)
    store.put_character(hero["name"], {k: v for k, v in hero.items() if k not in ("id", "owner", "name", "created_at")}, owner=hero["owner"], character_id=hero["id"])
    state = client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]}).json()
    assert state["character"]["powers"]


def test_abilities_outside_a_fight(game):  # noqa: F811
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    first = pc["powers"][0]
    dm.turns.append(quiet_turn("Sparks dance in the dark."))
    r = client.post(f"/api/worlds/{wid}/play/ability", json={"ability_id": first["id"]})
    assert r.status_code == 200, r.text
    assert first["name"] in dm.prompts[-1] and "already paid" in dm.prompts[-1]
    assert client.post(f"/api/worlds/{wid}/play/ability", json={"ability_id": "nope"}).status_code == 400


def test_full_casters_start_with_something_to_spend_slots_on():
    drafts = [{"name": "Bolt", "level": 1, "effect": "attack", "tier": 0, "area": False, "description": ""},
              {"name": "Flare", "level": 3, "effect": "blast", "tier": 1, "area": True, "description": ""}]
    prog = abl.build_progression("caster", drafts)
    assert next(p for p in prog if p["name"] == "Flare")["level"] == 1
    prog = abl.build_progression("support", drafts[:1])
    assert any(p["level"] == 1 and p["tier"] == 1 for p in prog)
