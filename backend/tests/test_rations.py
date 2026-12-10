"""Rations: a ration a day on the road for each hero and companion; without one, forage or
go Hungry (10% less max HP a stack, up to 3) until a long rest with food."""

from app.play import rations as food
from app.rules import items as itm


def _hero(n_rations=0, name="Ash"):
    s = {"name": name, "hp": 40, "max_hp": 40, "inventory": []}
    if n_rations:
        itm.add_item(s, itm.make_item("rations", qty=n_rations))
    return s


def test_each_day_each_mouth_eats_a_ration():
    hero, friend = _hero(10), _hero(name="Bo")
    lines = food.feed(hero, [friend], 3, "plains", lambda s, dc: False)
    assert food.rations_in(hero) == 4 and not food.hunger(hero) and not food.hunger(friend)
    assert "6 rations" in lines[0]


def test_no_food_means_foraging_or_hunger():
    hero = _hero(1)
    lines = food.feed(hero, [], 3, "desert", lambda s, dc: False)
    assert food.hunger(hero) == 2 and hero["max_hp"] == 32 and any("Hungry 2" in x for x in lines)
    food.feed(hero, [], 5, "desert", lambda s, dc: False)
    assert food.hunger(hero) == food.MAX_HUNGER and hero["max_hp"] == 28
    fed = _hero(0)
    food.feed(fed, [], 4, "plains", lambda s, dc: True)  # good foragers never go hungry
    assert not food.hunger(fed)
    assert food.forage_dc("desert") > food.forage_dc("plains")


def test_a_long_rest_with_food_ends_hunger_and_gives_back_the_hp():
    hero = _hero(0)
    food.set_hunger(hero, 2)
    hero["max_hp"] += 10  # a level-up while hungry
    assert food.rest(hero, in_town=False).endswith("stays hungry.")
    assert food.rest(hero, in_town=True)
    assert hero["max_hp"] == 50 and not food.hunger(hero)
    camp = _hero(1)
    food.set_hunger(camp, 1)
    food.rest(camp, in_town=False)
    assert not food.hunger(camp) and food.rations_in(camp) == 0


def test_new_heroes_carry_ten_days_of_food():
    s = {"class_role": "martial", "armor_training": "heavy", "inventory": [],
         "abilities": {k: {"score": 10, "mod": 0} for k in ("STR", "DEX", "CON", "INT", "WIS", "CHA")}}  # fmt: skip
    itm.starting_kit(s)
    assert food.rations_in(s) == itm.STARTING_RATIONS
