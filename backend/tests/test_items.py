import random

import pytest

from app.play import combat as cmb
from app.rules import items as itm
from app.rules.dice import Dice


def hero(role="martial", training="heavy", dex=2, str_=3):
    abilities = {
        a: {"score": 12, "mod": 1} for a in ["STR", "DEX", "CON", "INT", "WIS", "CHA"]
    }
    abilities["DEX"] = {"score": 14, "mod": dex}
    abilities["STR"] = {"score": 16, "mod": str_}
    abilities["INT"] = {"score": 18, "mod": 4}
    return {
        "abilities": abilities,
        "proficiency_bonus": 2,
        "class_role": role,
        "primary_abilities": ["INT"] if role == "caster" else ["STR"],
        "armor_training": training,
        "armor_class": 10 + dex,
        "inventory": [],
        "level": 3,  # uncommon gear needs level 3
    }


def test_items_get_their_numbers_from_the_rules():
    sword = itm.make_item("longsword", "Oathbreaker", "uncommon", "A notched blade.")
    assert sword["damage"] == "1d8" and sword["bonus"] == 1 and sword["price"] == 165
    assert itm.make_item("longsword")["name"] == "Longsword"
    potion = itm.make_item("healing_potion", rarity="rare")
    assert potion["rarity"] == "common" and potion["heal"] == "2d4+2"
    with pytest.raises(ValueError):
        itm.make_item("vorpal_sword")
    assert (
        itm.describe_stats(itm.make_item("chain_shirt"))
        == "AC 13 + DEX (max 2), medium armor"
    )
    assert itm.average("2d6+3") == 10 and itm.average("1d8-1") == 3.5


def test_armor_and_shields_set_armor_class():
    h = hero()
    mail = itm.add_item(h, itm.make_item("chain_mail"))
    shield = itm.add_item(h, itm.make_item("shield", rarity="uncommon"))
    itm.equip(h, mail["id"])
    assert h["armor_class"] == 16  # heavy armor ignores DEX
    itm.equip(h, shield["id"])
    assert h["armor_class"] == 19  # +2 shield, +1 magic
    axe = itm.add_item(h, itm.make_item("greataxe"))
    note = itm.equip(h, axe["id"])
    assert "Shield" in note and not shield["equipped"] and h["armor_class"] == 16
    itm.equip(h, mail["id"], on=False)
    assert h["armor_class"] == 12


def test_training_limits_armor():
    h = hero(role="caster", training="none")
    plate = itm.add_item(h, itm.make_item("plate"))
    with pytest.raises(ValueError, match="trained"):
        itm.equip(h, plate["id"])


def test_gear_needs_a_level():
    h = hero()
    assert itm.make_item("longsword")["level"] == 1
    assert itm.make_item("longsword", rarity="rare")["level"] == 6  # rarity sets a floor
    loot = itm.add_item(h, itm.make_item("longsword", source="loot", level=12))
    assert loot["level"] == 12  # loot needs the level it dropped at
    assert "level" not in itm.make_item("healing_potion")
    with pytest.raises(ValueError, match="needs level 12"):
        itm.equip(h, loot["id"])
    h["level"] = 12
    itm.equip(h, loot["id"])
    old = itm.add_item(h, {**itm.make_item("dagger"), "level": None})
    h["level"] = 1
    itm.equip(h, old["id"])  # items from before requirements need none


def test_weapons_drive_attacks():
    h = hero()
    sword = itm.add_item(h, itm.make_item("longsword", rarity="uncommon"))
    itm.equip(h, sword["id"])
    p = cmb.player_attack_profile(h)
    assert (
        p["attack_bonus"] == 3 + 2 + 1
        and p["damage"] == "1d8+4"
        and p["attack_name"] == "Longsword +1"
    )
    bow = itm.add_item(h, itm.make_item("longbow"))
    itm.equip(h, bow["id"])
    assert (
        cmb.player_attack_profile(h)["ability"] == "DEX"
        and cmb.player_attack_profile(h)["ranged"]
    )
    # A caster keeps their spell when it beats the staff.
    mage = hero(role="caster", training="none")
    staff = itm.add_item(mage, itm.make_item("quarterstaff"))
    itm.equip(mage, staff["id"])
    assert cmb.player_attack_profile(mage)["attack_name"] == "a spell"


def test_stacking_and_removing():
    h = hero()
    a = itm.add_item(h, itm.make_item("healing_potion", qty=2))
    itm.add_item(h, itm.make_item("healing_potion"))
    assert len(h["inventory"]) == 1 and a["qty"] == 3
    part = itm.remove_item(h, a["id"], 2)
    assert part["qty"] == 2 and a["qty"] == 1
    itm.remove_item(h, a["id"], 5)
    assert h["inventory"] == []


@pytest.mark.parametrize(
    "role,training",
    [
        ("martial", "heavy"),
        ("skirmisher", "light"),
        ("caster", "none"),
        ("support", "medium"),
        ("hybrid", "light"),
    ],
)
def test_starting_kits_are_equipped(role, training):
    h = hero(role=role, training=training)
    itm.starting_kit(h)
    weapon = itm.equipped(h["inventory"], "weapon")
    assert weapon is not None
    assert any(i["base"] == "healing_potion" for i in h["inventory"])
    if training == "heavy":
        assert itm.equipped(h["inventory"], "armor")["base"] == "chain_mail"
    if training == "none":
        assert itm.equipped(h["inventory"], "armor") is None


def test_potion_in_combat_heals_and_passes_the_turn():
    dice = Dice(random.Random(3))
    h = {
        **hero(),
        "id": "pc:x",
        "name": "X",
        "level": 1,
        "hp": 3,
        "max_hp": 12,
        "initiative": 2,
    }
    fight = cmb.start_combat(dice, h, [{"name": "Rat", "threat": "minion", "count": 1}])
    if fight.status == "active":
        healed = cmb.use_item(dice, fight, "Potion of healing", "2d4+2")
        assert healed >= 1 and fight.log[-1]["type"] in ("item", "attack")
        assert any(e["type"] == "item" for e in fight.log)
