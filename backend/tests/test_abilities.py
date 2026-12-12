
from app.rules import abilities as abl
from app.rules import leveling as lvl
from app.rules import levels as lv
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
    assert "Costs 1 Focus." in burst["summary"]


def test_focus_pays_for_low_tiers_in_a_fight():
    s = caster()
    burst = next(p for p in s["powers"] if p["tier"] == 1)
    spark = next(p for p in s["powers"] if p["tier"] == 0)
    res = abl.fresh_focus(s["resources"])
    assert res["focus"] == {"name": "Focus", "points": 4, "max": 4}
    for _ in range(4):
        assert abl.spend(burst, res) == "1 Focus"
    ok, why = abl.can_use(burst, res)
    assert not ok and "Focus" in why
    assert abl.spend(spark, res) == ""  # at will
    # Outside a fight a Focus ability is free; every new fight starts full.
    assert abl.can_use(burst, res, in_fight=False)[0] and abl.spend(burst, res, in_fight=False) == ""
    assert abl.fresh_focus(res)["focus"]["points"] == 4
    assert abl.short_rest(res) == 4


def test_every_class_uses_focus():
    s = caster(level=3, role="martial")
    assert s["resources"]["focus"] == {"name": "Focus", "points": 4, "max": 4}
    blow = next(p for p in s["powers"] if p["kind"] == "technique" and p["tier"] == 1)
    assert "Costs 1 Focus." in blow["summary"]
    assert [abl.focus_max(r, "caster") for r in (1, 5, 10)] == [4, 12, 22]
    assert [abl.focus_max(r, "hybrid") for r in (1, 5, 10)] == [4, 10, 17]
    assert [abl.focus_max(r, "martial") for r in (1, 5, 10)] == [2, 6, 11]
    assert abl.pool_name(caster(level=3, role="skirmisher")) == "Focus"


def test_big_abilities_are_limited_uses_back_at_camp():
    s = caster(level=5)
    big = next(p for p in s["powers"] if p["tier"] >= abl.LIMITED_FROM)
    assert "Limited:" in big["summary"] and "make camp" in big["summary"]
    res = s["resources"]
    n = res["uses"][big["id"]]
    assert n == abl.uses_per_camp(big) >= 1
    for _ in range(n):
        assert abl.spend(big, res) == "a use"
    assert not abl.can_use(big, res)[0] and not abl.can_use(big, res, in_fight=False)[0]
    assert abl.fresh_focus(res)["uses"][big["id"]] == 0  # a new fight doesn't bring them back
    abl.refresh_powers(s, abl.default_progression("caster"), "", rest=True)
    assert abl.can_use(big, s["resources"])[0]


def test_level_up_brings_new_abilities_ready_and_keeps_spent_uses():
    s = caster(level=5)
    big = next(p for p in s["powers"] if p["tier"] >= abl.LIMITED_FROM)
    s["resources"]["uses"][big["id"]] = 0
    s["level"] = lv.first_level(6) - 1
    s["xp"] = lv.xp_for(lv.first_level(6))
    klass = {"name": "Mage", "data": {"abilities": abl.default_progression("caster"), "features": []}}
    preview = lvl.preview(s, klass)
    assert preview["resources"] == "+2 Focus"
    got = lvl.level_up(s, klass, lvl.LevelUpChoice())
    assert s["resources"]["uses"][big["id"]] == 0
    assert all(s["resources"]["uses"].get(p["id"]) == abl.uses_per_camp(p) for p in got["powers"] if abl.limited(p))
    assert s["resources"]["focus"]["max"] == 14


# ---- through the API ---------------------------------------------------------------


def test_heroes_get_their_class_abilities(game):  # noqa: F811
    client, wid, pc, _ = game
    assert pc["powers"] and pc["resources"]["focus"]["max"] >= 1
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
