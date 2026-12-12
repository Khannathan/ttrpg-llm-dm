"""Card fights, stage 2: decks from character sheets and the card HP scale."""

import copy
import random

from app.play import session
from app.play.cards import decks
from app.play.cards import engine as eng
from app.rules import items as itm
from app.rules import leveling as lvl
from app.rules.character import CARD_HP_SCALE, hp_scale, set_hp_scale
from tests.balance import hero
from tests.test_play import game  # noqa: F401  (fixture)


def test_moving_a_sheet_to_the_card_scale_keeps_its_share_of_health():
    sheet = hero("martial", 3)
    set_hp_scale(sheet, 1)  # an old sheet on the hit-die scale
    sheet["hp"] = sheet["max_hp"] // 2
    share = sheet["hp"] / sheet["max_hp"]
    assert set_hp_scale(sheet, CARD_HP_SCALE)
    assert hp_scale(sheet) == CARD_HP_SCALE
    assert abs(sheet["hp"] / sheet["max_hp"] - share) < 0.05
    assert not set_hp_scale(sheet, CARD_HP_SCALE)  # twice is harmless
    back = copy.deepcopy(sheet)
    set_hp_scale(back, 1)
    assert back["max_hp"] * CARD_HP_SCALE == sheet["max_hp"]


def test_the_fallen_stay_fallen_and_the_living_keep_at_least_one_hp():
    sheet = hero("caster", 1)
    sheet["hp"] = 0
    set_hp_scale(sheet, CARD_HP_SCALE)
    assert sheet["hp"] == 0
    sheet = hero("caster", 1)
    set_hp_scale(sheet, CARD_HP_SCALE)
    sheet["hp"] = 1
    set_hp_scale(sheet, 1)
    assert sheet["hp"] == 1


def test_level_up_gains_count_on_the_card_scale():
    a, b = hero("martial", 1), hero("martial", 1)  # b is made on the card scale
    set_hp_scale(a, 1)
    for s in (a, b):
        s["xp"] = lvl.XP_TABLE[1]
    klass = {"data": {"abilities": []}}
    ga = lvl.level_up(a, klass, lvl.LevelUpChoice())
    gb = lvl.level_up(b, klass, lvl.LevelUpChoice())
    assert b["max_hp"] == a["max_hp"] * CARD_HP_SCALE
    assert ga and gb
    assert lvl.preview(b, klass)["hp_average"] == lvl.preview(a, klass)["hp_average"] * CARD_HP_SCALE


def test_a_converted_sheet_fights_at_its_own_hp():
    classic = hero("skirmisher", 2)
    cards = copy.deepcopy(classic)
    decks.convert(cards)
    fa, fb = decks.fighter(classic), decks.fighter(cards)
    assert fa["max_hp"] == fb["max_hp"] == cards["max_hp"]
    assert [c["effects"] for c in fa["deck"]] == [c["effects"] for c in fb["deck"]]


def test_given_cards_have_stable_ids_and_follow_the_gear():
    sheet = hero("martial", 2)
    one = [c["id"] for c in decks.given(sheet)]
    assert one == [c["id"] for c in decks.given(sheet)] and len(set(one)) == len(one)
    axe = itm.make_item("greataxe")
    itm.add_item(sheet, axe)
    itm.equip(sheet, axe["id"], True)
    names = [c["name"] for c in decks.given(sheet)]
    assert any(n.startswith("Greataxe: Heavy Blow") for n in names)


def test_left_out_cards_and_the_deck_limits():
    sheet = hero("caster", 5)
    rec = decks.record(sheet)
    cards = decks.collection(sheet)
    rec["left_out"] = [cards[0]["id"]]
    active = decks.build_deck(sheet)
    assert cards[0]["id"] not in [c["id"] for c in active]
    rec["left_out"] = [c["id"] for c in cards]  # can't go below the minimum
    assert len(decks.build_deck(sheet)) == decks.MIN_DECK
    rec["left_out"] = []
    rec["earned"] = [dict(cards[1], id=f"earned#{i}") for i in range(30)]
    assert len(decks.build_deck(sheet)) == decks.MAX_DECK


def test_deck_view_explains_every_card():
    view = decks.deck_view(hero("hybrid", 4))
    assert decks.MIN_DECK <= view["active"] <= decks.MAX_DECK
    for c in view["cards"]:
        assert c["text"] and c["active"]
    spend = [c for c in view["cards"] if c.get("spend")]
    assert spend and all("with none left" in c["text"] for c in spend)
    assert view["actions"] == eng.ACTIONS and view["hand"] == eng.HAND_SIZE


def test_a_deck_from_a_sheet_plays_a_whole_fight():
    sheet = hero("support", 3)
    decks.convert(sheet)
    f = decks.fighter(sheet, controlled="ai")
    b = eng.start_battle(random.Random(5), [f], [{"name": "Bandit", "threat": "standard", "count": 2}])
    assert b["status"] in ("victory", "defeat", "fled")


def test_healing_outside_a_fight_counts_on_the_card_scale(game):
    client, wid, pc, _ = game
    client.post(f"/api/worlds/{wid}/play/start", json={"character_id": pc["id"]})
    store = client.app.state.app.worlds.open(wid)
    h = store.get_character(pc["id"])
    decks.convert(h)
    h["hp"] = 1
    potion = itm.add_item(h, itm.make_item("healing_potion"))
    session._save_character(store, h)
    state = client.post(f"/api/worlds/{wid}/play/use", json={"item_id": potion["id"]}).json()
    healed = state["character"]["hp"] - 1
    assert healed >= 4 * CARD_HP_SCALE  # 2d4+2 is at least 4, then x4
    note = [m for m in state["messages"] if m["kind"] == "loot"][-1]["text"]
    assert "×4" in note

    h = store.get_character(pc["id"])
    h["hp"] = 1
    session._save_character(store, h)
    after = client.post(f"/api/worlds/{wid}/play/short-rest").json()["character"]
    assert after["hp"] >= 1 + CARD_HP_SCALE


def test_the_deck_endpoint(game):
    client, wid, pc, _ = game
    view = client.get(f"/api/worlds/{wid}/characters/{pc['id']}/deck").json()
    assert view["cards"] and view["active"] >= decks.MIN_DECK
    assert view["max_hp"] == pc["max_hp"] and pc["hp_scale"] == CARD_HP_SCALE
    assert client.get(f"/api/worlds/{wid}/characters/nobody/deck").status_code == 404
