"""Rework stage 13: story streaks and each region's chronicle track."""

from app.play import track as trk
from tests.test_mounts import _put
from tests.test_play import game, quiet_turn  # noqa: F401  (fixture)
from tests.test_renown import _in_town


def test_every_fourth_story_scene_pays_and_a_grind_fight_resets():
    play: dict = {}
    sheet: dict = {"xp": 0}
    paid = [trk.scene(play, sheet) for _ in range(8)]
    assert paid == [0, 0, 0, trk.STREAK_XP, 0, 0, 0, 2 * trk.STREAK_XP]
    trk.break_streak(play)
    assert [trk.scene(play, sheet) for _ in range(4)][-1] == trk.STREAK_XP
    assert sheet["xp"] == 4 * trk.STREAK_XP


def test_chronicle_milestones_pay_once_in_the_region_you_stand_in(game):  # noqa: F811
    client, wid, pc, _ = game
    store, town = _in_town(client, wid, pc)
    sheet = store.get_character(pc["id"])
    gold = int(sheet.get("gold", 0))
    lines = trk.add(store, sheet, "people", 5, 1)  # 10 points
    assert len(lines) == 1 and sheet["gold"] == gold + trk.GOLD_PER_LEVEL * int(sheet.get("level", 1))
    assert trk.add(store, sheet, "lore", 1, 1) == []  # 11: nothing new
    lines = trk.add(store, sheet, "delves", 8, 1)  # 51: milestones 25 and 50
    assert len(lines) == 2 and "card offer" in lines[1]
    _put(store, sheet)
    view = client.get(f"/api/worlds/{wid}/play/renown").json()
    row = view["chronicle"][0]
    assert row["region_id"] == town["data"]["region_id"]
    assert (row["points"], row["next"], row["delves"]) == (51, 100, 8)
    assert view["regions"][0]["points"] > 0  # renown paid there


def test_story_scenes_build_a_streak_through_the_api(game):  # noqa: F811
    client, wid, pc, dm = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    for i in range(4):
        dm.turns.append(quiet_turn(f"Scene {i}."))
        state = client.post(f"/api/worlds/{wid}/play/act", json={"text": "I look around"}).json()
    streak = [m for m in state["messages"] if m["kind"] == "quest" and m["data"].get("streak")]
    assert streak and streak[-1]["data"]["xp"] == trk.STREAK_XP
