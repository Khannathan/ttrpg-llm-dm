"""Deeper combat: conditions, the front line, enemy specials, morale, boss phases,
extra attacks and the difficulty setting."""

import random

from app.play import combat as cmb
from app.play import tactics as tac
from app.rules.dice import Dice


class Loaded(random.Random):
    """Rolls a fixed number on every die (capped at the die's size)."""

    def __init__(self, value: int):
        super().__init__(0)
        self.value = value

    def randint(self, a, b):
        return max(a, min(b, self.value))

    def random(self):
        return 0.0


def fighter(cid="pc", side="party", **kw):
    base = dict(
        id=cid, name=cid.title(), side=side, hp=30, max_hp=30, ac=12, attack_bonus=4,
        damage="1d8+2", attack_name="a sword", init_bonus=0,
    )  # fmt: skip
    base.update(kw)
    return cmb.Combatant(**base)


def fight(*combatants):
    c = cmb.Combat(id="f", combatants=list(combatants))
    c.order = [x.id for x in combatants]
    c.start_enemies = sum(x.side == "enemy" for x in combatants)
    return c


def test_conditions_give_advantage_and_disadvantage():
    hero, foe = fighter(), fighter("e1", "enemy")
    f = fight(hero, foe)
    assert cmb._attack_mods(f, hero, foe, ranged=False) == (False, False)
    cmb._afflict(hero, "poisoned")
    assert cmb._attack_mods(f, hero, foe, ranged=False) == (False, True)
    cmb._afflict(foe, "restrained")
    assert cmb._attack_mods(f, hero, foe, ranged=False) == (True, True)
    # Prone: easy to hit up close, hard from afar.
    foe.conditions = [{"name": "prone", "rounds": 1}]
    hero.conditions = []
    assert cmb._attack_mods(f, hero, foe, ranged=False) == (True, False)
    assert cmb._attack_mods(f, hero, foe, ranged=True) == (False, True)


def test_conditions_wear_off_and_stun_fails_physical_saves():
    hero = fighter()
    cmb._afflict(hero, "frightened")
    cmb._afflict(hero, "frightened", rounds=1)  # doesn't shorten it
    assert hero.conditions == [{"name": "frightened", "rounds": 2}]
    f = fight(hero)
    cmb._end_turn(f, hero)
    assert hero.has("frightened")
    cmb._end_turn(f, hero)
    assert not hero.has("frightened")
    assert f.log[-1]["type"] == "condition_end"
    cmb._afflict(hero, "stunned")
    _, ok = cmb._save(Dice(Loaded(20)), hero, "DEX", 5)
    assert ok is False
    _, ok = cmb._save(Dice(Loaded(20)), hero, "WIS", 5)
    assert ok is True


def test_burning_hurts_and_stunned_loses_the_turn():
    hero = fighter(hp=10)
    f = fight(hero)
    cmb._afflict(hero, "burning")
    assert cmb._begin_turn(Dice(Loaded(4)), f, hero) is True
    assert hero.hp == 6 and f.log[-1]["type"] == "burn"
    cmb._afflict(hero, "stunned")
    assert cmb._begin_turn(Dice(Loaded(1)), f, hero) is False


def test_melee_cannot_reach_the_back_line_until_someone_charges():
    hero = fighter()
    brute = fighter("e1", "enemy")
    archer = fighter("e2", "enemy", ranged=True, band="back")
    f = fight(hero, brute, archer)
    assert cmb.reachable(f, hero, brute) and not cmb.reachable(f, hero, archer)
    try:
        cmb.player_action(Dice(Loaded(10)), f, "attack", target_id="e2")
        raise AssertionError("should refuse")
    except ValueError as e:
        assert "charge" in str(e)
    f.turn_index = 0
    cmb.player_action(Dice(Loaded(10)), f, "charge", target_id="e2")
    assert archer.band == "front"
    assert any(e["type"] == "charge" for e in f.log)
    # A bow reaches anyone.
    assert cmb.reachable(f, fighter(ranged=True), fighter("x", "enemy", band="back"))


def test_specials_come_from_the_attack_words():
    rng = random.Random(1)
    assert tac.pick_special(rng, "elite", "a venomous bite", "", 1)["key"] == "venom"
    assert (
        tac.pick_special(rng, "elite", "a sticky web", "", 1)["condition"]
        == "restrained"
    )
    breath = tac.pick_special(rng, "boss", "fire breath", "", 6)
    assert breath["kind"] == "active" and breath["dice"] == tac.breath_dice("boss", 6)
    assert tac.pick_special(rng, "minion", "a venomous bite", "", 1) is None
    # Elites and bosses always get something, even from plain words.
    assert tac.pick_special(rng, "boss", "a sword", "", 1) is not None


def test_breath_hits_everyone_and_halves_on_a_save():
    a, b = fighter("pc", hp=40, max_hp=40), fighter("ally1", hp=40, max_hp=40)
    wyrm = fighter("e1", "enemy", threat="boss")
    wyrm.special = {
        **tac.pick_special(random.Random(1), "boss", "fire breath", "", 1),
        "ready": True,
    }
    f = fight(a, b, wyrm)
    cmb._enemy_turn(Dice(Loaded(1)), f, wyrm)  # everyone fails the save
    entry = f.log[-1]
    assert entry["type"] == "special" and len(entry["targets"]) == 2
    assert a.hp < 40 and b.hp < 40
    assert wyrm.special["ready"] is False


def test_morale_breaks_when_the_leader_falls():
    hero = fighter()
    chief = fighter("e1", "enemy", threat="elite", hp=1, max_hp=20)
    grunt = fighter("e2", "enemy", threat="standard", save_bonus=0)
    f = fight(hero, chief, grunt)
    cmb._hurt(f, chief, 5)
    assert f.leader_down
    assert cmb._begin_turn(Dice(Loaded(1)), f, grunt) is False
    assert grunt.out in ("fled", "surrendered") and not grunt.alive
    assert f.log[-1]["type"] == "morale"
    # A routed foe still pays out XP, a fled one half.
    grunt.xp, grunt.out = 50, "fled"
    chief.xp = 100
    assert f.xp_total == 125


def test_a_bloodied_boss_enters_its_second_phase():
    hero, ally = fighter(), fighter("ally1")
    boss = fighter("e1", "enemy", threat="boss", hp=10, max_hp=40)
    f = fight(hero, ally, boss)
    bonus = boss.attack_bonus
    cmb._begin_turn(Dice(Loaded(1)), f, boss)
    assert boss.phase == 2 and boss.attack_bonus == bonus + 2
    assert any(e["type"] == "phase" for e in f.log)
    cmb._enemy_turn(Dice(Loaded(15)), f, boss)
    assert sum(e["type"] == "attack" for e in f.log) == 2  # two swings against a party


def test_weapon_roles_strike_twice_from_level_21():
    sheet = {"class_role": "martial", "level": 20}
    assert cmb.attacks_per_action(sheet) == 1
    assert cmb.attacks_per_action({**sheet, "level": 21}) == 2
    assert cmb.attacks_per_action({"class_role": "caster", "level": 9}) == 1
    hero = fighter(attacks=2)
    a, b = fighter("e1", "enemy", hp=1), fighter("e2", "enemy", hp=30)
    f = fight(hero, a, b)
    cmb.player_action(Dice(Loaded(15)), f, "attack", target_id="e1")
    hits = [
        e
        for e in f.log
        if e["type"] == "attack" and e.get("attacker", e.get("actor")) == "Pc"
    ]
    assert len(hits) >= 2 and not a.alive and b.hp < 30  # the second swing moves on


def test_difficulty_scales_the_budget():
    specs = [{"name": "Bandit", "threat": "standard", "count": 6}]
    count = lambda d: len(cmb.fit_budget(specs, 5, scale=cmb.DIFFICULTY[d]))
    assert count("story") <= count("normal") <= count("hard")
    tiers = lambda d: sum(
        cmb.TIER_ORDER.index(e["threat"])
        for e in cmb.fit_budget(specs, 5, scale=cmb.DIFFICULTY[d])
    )
    assert tiers("story") + count("story") < tiers("hard") + count("hard")
