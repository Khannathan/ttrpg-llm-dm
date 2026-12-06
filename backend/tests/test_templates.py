from app.rules.templates import apply_class_template, apply_race_template


def test_class_numbers_come_from_role_and_key_ability():
    wizard = apply_class_template(
        {"name": "Ashreader", "role": "caster", "key_ability": "INT"}
    )
    assert wizard["hit_die"] == 6 and wizard["armor_training"] == "none"
    assert wizard["saving_throws"] == ["INT", "WIS"]
    assert wizard["primary_abilities"] == ["INT", "CON"]
    knight = apply_class_template({"role": "martial", "key_ability": "CON"})
    assert knight["saving_throws"] == ["CON", "STR"] and knight[
        "primary_abilities"
    ] == ["CON"]
    assert knight["hit_die"] == 10 and knight["armor_training"] == "heavy"
    # An older world's classes keep the numbers they were made with.
    old = {"role": "caster", "hit_die": 8, "saving_throws": ["CHA", "WIS"]}
    assert apply_class_template(old) == old


def test_people_get_plus_two_and_plus_one_and_speed_from_size():
    folk = apply_race_template(
        {"size": "small", "best_ability": "DEX", "second_ability": "CHA"}
    )
    assert folk["ability_bonuses"] == [
        {"ability": "DEX", "bonus": 2},
        {"ability": "CHA", "bonus": 1},
    ]
    assert folk["speed"] == 25
    same = apply_race_template(
        {"size": "large", "best_ability": "STR", "second_ability": "STR"}
    )
    assert (
        same["ability_bonuses"] == [{"ability": "STR", "bonus": 2}]
        and same["speed"] == 35
    )
