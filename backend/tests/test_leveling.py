import copy
import random

import pytest

from app.rules import leveling as lvl
from app.rules.dice import Dice
from tests.test_play import game  # noqa: F401  (fixture)

KLASS = {
    "id": "class:warden",
    "name": "Warden",
    "data": {
        "features": [
            {"name": "Oathbound", "description": "One."},
            {"name": "Root Stance", "description": "Two."},
            {"name": "Thorn Ward", "description": "Three."},
        ]
    },
}


def make_sheet(con=14, xp=0):
    scores = {"STR": 16, "DEX": 12, "CON": con, "INT": 8, "WIS": 10, "CHA": 10}
    sheet = {
        "level": 1,
        "xp": xp,
        "hit_die": 10,
        "abilities": {a: {"base": s, "bonus": 0, "score": s, "mod": (s - 10) // 2} for a, s in scores.items()},
        "save_proficiencies": ["STR", "CON"],
        "skill_proficiencies": ["Athletics", "Perception"],
        "primary_abilities": ["STR", "CON"],
        "features": [{"name": "Oathbound", "description": "One.", "source": "Warden"}],
        "inventory": [],
    }
    lvl.refresh(sheet)
    sheet["max_hp"] = sheet["hp"] = 10 + sheet["abilities"]["CON"]["mod"]
    return sheet


def test_xp_table_and_proficiency():
    assert [lvl.level_for_xp(x) for x in (0, 299, 300, 900, 64000, 10**9)] == [1, 1, 2, 3, 10, 10]
    assert [lvl.proficiency_for(n) for n in (1, 4, 5, 8, 9, 10)] == [2, 2, 3, 3, 4, 4]
    st = lvl.status(make_sheet(xp=350))
    assert st["pending"] == 1 and st["xp_next"] == 300 and st["xp_this"] == 0


def test_level_up_needs_the_xp():
    with pytest.raises(lvl.LevelUpError, match="300 XP"):
        lvl.level_up(make_sheet(), KLASS, lvl.LevelUpChoice())


def test_average_hp_and_new_feature():
    s = make_sheet(xp=300)
    hp_before = s["max_hp"]
    got = lvl.level_up(s, KLASS, lvl.LevelUpChoice())
    assert s["level"] == 2 and got["hp_gain"] == 6 + 2  # d10 average 6, CON +2
    assert s["max_hp"] == hp_before + 8
    assert [f["name"] for f in got["features"]] == ["Root Stance"]
    assert [f["name"] for f in s["features"]] == ["Oathbound", "Root Stance"]


def test_rolled_hp_uses_the_game_dice():
    s = make_sheet(xp=300)
    got = lvl.level_up(s, KLASS, lvl.LevelUpChoice(hp="roll"), Dice(random.Random(1)))
    assert 1 <= got["rolled"] <= 10 and got["hp_gain"] == max(1, got["rolled"] + 2)


def test_proficiency_rises_and_skills_follow():
    s = make_sheet(xp=6500)
    for _ in range(3):
        lvl.level_up(s, KLASS, lvl.LevelUpChoice(increases={"STR": 2} if s["level"] == 3 else {}))
    lvl.level_up(s, KLASS, lvl.LevelUpChoice())
    assert s["level"] == 5 and s["proficiency_bonus"] == 3
    assert s["skills"]["Athletics"] == s["abilities"]["STR"]["mod"] + 3
    assert s["saving_throws"]["CON"] == s["abilities"]["CON"]["mod"] + 3
    assert s["passive_perception"] == 10 + 0 + 3


def test_ability_increase_rules():
    s = make_sheet(xp=2700)
    lvl.level_up(s, KLASS, lvl.LevelUpChoice())
    lvl.level_up(s, KLASS, lvl.LevelUpChoice())
    assert s["level"] == 3
    with pytest.raises(lvl.LevelUpError, match="Choose"):
        lvl.level_up(copy.deepcopy(s), KLASS, lvl.LevelUpChoice())
    with pytest.raises(ValueError):
        lvl.LevelUpChoice(increases={"STR": 3})
    with pytest.raises(ValueError):
        lvl.LevelUpChoice(increases={"STR": 1, "DEX": 1, "CON": 1})
    s["xp"] = 6500
    # Raising CON adds hit points for every earlier level too.
    hp = s["max_hp"]
    got = lvl.level_up(s, KLASS, lvl.LevelUpChoice(increases={"CON": 2}))
    assert s["abilities"]["CON"]["score"] == 16 and s["abilities"]["CON"]["increase"] == 2
    assert got["hp_gain"] == (6 + 3) + 3 and s["max_hp"] == hp + got["hp_gain"]
    # Not at level 5.
    s["xp"] = 14000
    with pytest.raises(lvl.LevelUpError, match="levels 4 and 8"):
        lvl.level_up(s, KLASS, lvl.LevelUpChoice(increases={"STR": 2}))


def test_scores_cap_at_20_and_level_caps_at_10():
    s = make_sheet(xp=6500)
    s["abilities"]["STR"]["score"] = 19
    for _ in range(2):
        lvl.level_up(s, KLASS, lvl.LevelUpChoice())
    with pytest.raises(lvl.LevelUpError, match="above 20"):
        lvl.level_up(s, KLASS, lvl.LevelUpChoice(increases={"STR": 2}))
    s["xp"] = 10**6
    lvl.auto_level(s, KLASS)
    assert s["level"] == lvl.MAX_LEVEL and s["abilities"]["STR"]["score"] <= 20
    with pytest.raises(lvl.LevelUpError, match="cap"):
        lvl.level_up(s, KLASS, lvl.LevelUpChoice())


def test_auto_level_catches_a_companion_up():
    s = make_sheet()
    gained = lvl.auto_level(s, KLASS, 4)
    assert s["level"] == 4 and len(gained) == 3
    assert s["abilities"]["STR"]["score"] == 18  # increase goes to the key ability


# ---- in play ---------------------------------------------------------------------------


def test_level_up_in_play(game):  # noqa: F811
    client, wid, pc, _ = game
    state = client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]}).json()
    assert state["leveling"] == {"level": 1, "xp": 0, "xp_this": 0, "xp_next": 300, "pending": 0, "max_level": 10, "subclass_due": False}
    assert client.post(f"/api/worlds/{wid}/play/level-up", json={}).status_code == 400

    store = client.app.state.app.worlds.open(wid)
    hero = store.get_character(pc["id"])
    hero["xp"] = 350
    store.put_character(hero["name"], {k: v for k, v in hero.items() if k not in ("id", "owner", "name", "created_at")}, owner=hero["owner"], character_id=hero["id"])

    preview = client.get(f"/api/worlds/{wid}/play/level-up").json()
    assert preview["status"]["pending"] == 1 and preview["next"]["level"] == 2
    assert preview["next"]["hp_average"] >= 1 and not preview["next"]["increase"]

    r = client.post(f"/api/worlds/{wid}/play/level-up", json={"hp": "average"})
    assert r.status_code == 200, r.text
    state = r.json()
    assert state["character"]["level"] == 2 and state["leveling"]["pending"] == 0
    assert state["character"]["max_hp"] == pc["max_hp"] + preview["next"]["hp_average"]
    assert state["messages"][-1]["kind"] == "level"
    # The sheet endpoint shows progress too, and you can rewind the level-up.
    sheet = client.get(f"/api/worlds/{wid}/characters/{pc['id']}").json()
    assert sheet["leveling"]["xp_next"] == 900
    slots = client.get(f"/api/worlds/{wid}/saves").json()
    assert any("level" in s["name"].lower() for s in slots)
