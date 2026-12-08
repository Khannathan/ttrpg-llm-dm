
import pytest

from app.rules import items as itm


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
