"""Turn-based combat, run entirely by code.

The DM names the enemies and picks a threat tier for each; this module turns tiers into
stat blocks, keeps the encounter within a budget for the party's level, rolls
initiative, and resolves every attack with the dice engine. The DM only narrates the
start and the end, which keeps fights fast on a local model.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from app.rules import abilities as abl
from app.rules.dice import Dice
from app.rules.items import average, equipped, weapon_profile

Threat = Literal["minion", "standard", "elite", "boss"]

# Tuned for a lone level 1 hero (8-12 HP, AC 11-14): a "standard" foe is a fair fight.
THREATS: dict[str, dict[str, Any]] = {
    "minion": {"hp": 5, "ac": 11, "attack": 2, "damage": "1d4", "init": 1, "xp": 25},
    "standard": {"hp": 10, "ac": 12, "attack": 3, "damage": "1d6+1", "init": 2, "xp": 50},
    "elite": {"hp": 25, "ac": 13, "attack": 4, "damage": "1d8+2", "init": 2, "xp": 100},
    "boss": {"hp": 45, "ac": 14, "attack": 5, "damage": "2d6+3", "init": 3, "xp": 200},
}  # fmt: skip
TIER_ORDER = ["minion", "standard", "elite", "boss"]
SAVE_BONUS = {"minion": 0, "standard": 1, "elite": 3, "boss": 5}
XP_BUDGET_PER_LEVEL = 75  # per party member: a "hard" fight for a lone level 1 hero
CROWD_FACTOR = 0.2  # each enemy past the first makes the fight this much harder
MAX_ENEMIES = 6


@dataclass
class Combatant:
    id: str
    name: str
    side: Literal["party", "enemy"]
    hp: int
    max_hp: int
    ac: int
    attack_bonus: int
    damage: str
    attack_name: str
    init_bonus: int
    initiative: int = 0
    threat: str | None = None
    xp: int = 0
    ranged: bool = False
    description: str = ""
    character_id: str | None = None
    dodging: bool = False
    controlled: str = "player"  # "ai" for companions: the code takes their turns
    potions: int = 0
    potion_heal: str = "2d4+2"
    potions_used: int = 0
    powers: list[dict[str, Any]] = field(default_factory=list)  # usable abilities, numbers worked out
    resources: dict[str, Any] = field(default_factory=dict)  # slots, points or uses left
    ward: int = 0  # temporary hit points
    save_bonus: int = 0

    @property
    def alive(self) -> bool:
        return self.hp > 0


@dataclass
class Combat:
    id: str
    combatants: list[Combatant]
    order: list[str] = field(default_factory=list)
    turn_index: int = 0
    round: int = 1
    status: Literal["active", "victory", "defeat", "fled"] = "active"
    log: list[dict[str, Any]] = field(default_factory=list)

    # ---- (de)serialisation -------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Combat:
        return cls(
            id=d["id"],
            combatants=[Combatant(**c) for c in d["combatants"]],
            order=d["order"],
            turn_index=d["turn_index"],
            round=d["round"],
            status=d["status"],
            log=d.get("log", []),
        )

    # ---- helpers -----------------------------------------------------------

    def get(self, cid: str) -> Combatant:
        return next(c for c in self.combatants if c.id == cid)

    @property
    def current(self) -> Combatant:
        return self.get(self.order[self.turn_index])

    def living(self, side: str) -> list[Combatant]:
        return [c for c in self.combatants if c.side == side and c.alive]

    @property
    def xp_total(self) -> int:
        return sum(c.xp for c in self.combatants if c.side == "enemy" and not c.alive)


# ---- building an encounter ------------------------------------------------------


def player_attack_profile(sheet: dict[str, Any]) -> dict[str, Any]:
    """How a character fights: their wielded weapon, or their class's knack if that's better.

    A caster's spell usually beats the staff in their hand; a fighter's sword beats
    bare instinct. The better average hit wins.
    """
    innate = innate_attack(sheet)
    weapon = equipped(sheet.get("inventory", []), "weapon")
    if not weapon:
        return innate
    armed = weapon_profile(sheet, weapon)
    score = lambda p: (average(p["damage"]), p["attack_bonus"])
    return (
        armed
        if score(armed) >= score(innate) or sheet.get("class_role") != "caster"
        else innate
    )


def innate_attack(sheet: dict[str, Any]) -> dict[str, Any]:
    """How a character fights without gear: derived from their class role."""
    abil = sheet["abilities"]
    mod = lambda a: abil[a]["mod"]
    role = sheet.get("class_role") or "martial"
    primary = sheet.get("primary_abilities") or []
    if role == "caster":
        ability = max(primary or ["INT", "WIS", "CHA"], key=mod)
        name, die, ranged = "a spell", "1d10", True
    elif role == "skirmisher":
        ability, name, die, ranged = "DEX", "a quick strike", "1d6", True
    elif role == "support":
        ability = max(["STR", "WIS"], key=mod)
        name, die, ranged = "a weapon blow", "1d6", False
    else:  # martial, hybrid
        ability = max(["STR", "DEX"], key=mod)
        name, die, ranged = (
            "a weapon strike",
            "1d8" if role == "martial" else "1d6",
            False,
        )
    m = mod(ability)
    return {
        "attack_bonus": m + sheet["proficiency_bonus"],
        "damage": f"{die}{m:+d}" if m else die,
        "attack_name": name,
        "ability": ability,
        "ranged": ranged,
    }


def fit_budget(
    specs: list[dict[str, Any]], level: int, party_size: int = 1, health: float = 1.0
) -> list[dict[str, Any]]:
    """Downgrade or drop enemies until the fight is survivable for the party.

    The DM picks *what* attacks; the code decides *how much*. Numbers count: two foes are
    harder than one of twice the XP, and a wounded party gets an easier fight.
    """
    budget = XP_BUDGET_PER_LEVEL * level * party_size * max(0.4, min(1.0, health))
    specs = [
        dict(s, threat=s.get("threat") if s.get("threat") in THREATS else "standard")
        for s in specs
    ]
    expanded: list[dict[str, Any]] = []
    for s in specs:
        expanded.extend(
            dict(s, count=1)
            for _ in range(max(1, min(MAX_ENEMIES, int(s.get("count", 1)))))
        )
    expanded = expanded[:MAX_ENEMIES]

    def cost() -> float:
        return sum(THREATS[e["threat"]]["xp"] for e in expanded) * (
            1 + CROWD_FACTOR * (len(expanded) - 1)
        )

    while cost() > budget and expanded:
        # Downgrade the strongest enemy first; drop minions last.
        strongest = max(expanded, key=lambda e: TIER_ORDER.index(e["threat"]))
        tier = TIER_ORDER.index(strongest["threat"])
        if tier > 0:
            strongest["threat"] = TIER_ORDER[tier - 1]
        elif len(expanded) > 1:
            expanded.remove(strongest)
        else:
            break
    return expanded


def _party_member(sheet: dict[str, Any], cid: str, controlled: str) -> Combatant:
    prof = player_attack_profile(sheet)
    potions = [
        i
        for i in sheet.get("inventory", [])
        if i.get("kind") == "consumable" and i.get("heal")
    ]
    return Combatant(
        id=cid,
        name=sheet["name"],
        side="party",
        hp=sheet["hp"],
        max_hp=sheet["max_hp"],
        ac=sheet["armor_class"],
        attack_bonus=prof["attack_bonus"],
        damage=prof["damage"],
        attack_name=prof["attack_name"],
        init_bonus=sheet["initiative"],
        ranged=prof["ranged"],
        character_id=sheet["id"],
        controlled=controlled,
        potions=sum(int(i.get("qty", 1)) for i in potions) if controlled == "ai" else 0,
        potion_heal=potions[0]["heal"] if potions else "2d4+2",
        powers=[
            {**p, "n": abl.numbers(p, sheet)}
            for p in sheet.get("powers", [])
            if p["effect"] != "utility"
        ],
        resources={**(sheet.get("resources") or {}), "fight_used": []},
        save_bonus=sheet["proficiency_bonus"],
    )


def start_combat(
    dice: Dice,
    character: dict[str, Any],
    enemy_specs: list[dict[str, Any]],
    allies: list[dict[str, Any]] | None = None,
) -> Combat:
    """Start a fight: the player's hero, any companions (run by code), and the foes."""
    allies = [a for a in (allies or []) if a.get("hp", 0) > 0]
    level = int(character.get("level", 1))
    party = [character, *allies]
    health = sum(m["hp"] for m in party) / max(1, sum(m["max_hp"] for m in party))
    enemies = fit_budget(enemy_specs, level, party_size=len(party), health=health)
    scale = 1 + 0.5 * (level - 1)
    combatants = [_party_member(character, "pc", "player")]
    combatants += [_party_member(a, f"ally{i + 1}", "ai") for i, a in enumerate(allies)]
    names: dict[str, int] = {}
    for spec in enemies:
        t = THREATS[spec["threat"]]
        base = spec["name"].strip() or "Foe"
        names[base] = names.get(base, 0) + 1
        hp = max(1, round(t["hp"] * scale))
        combatants.append(
            Combatant(
                id=f"e{len(combatants)}",
                name=base,
                side="enemy",
                hp=hp,
                max_hp=hp,
                ac=t["ac"] + (level - 1) // 4,
                attack_bonus=t["attack"] + (level - 1) // 4,
                damage=t["damage"],
                attack_name=spec.get("attack_name") or "an attack",
                init_bonus=t["init"],
                threat=spec["threat"],
                xp=t["xp"],
                save_bonus=SAVE_BONUS[spec["threat"]] + (level - 1) // 4,
                ranged=bool(spec.get("ranged")),
                description=spec.get("description", ""),
            )
        )
    # Number duplicates: "Bandit 1", "Bandit 2".
    seen: dict[str, int] = {}
    for c in combatants:
        if c.side == "enemy" and names[c.name] > 1:
            seen[c.name] = seen.get(c.name, 0) + 1
            c.name = f"{c.name} {seen[c.name]}"

    combat = Combat(id=uuid.uuid4().hex[:8], combatants=combatants)
    rolls = []
    for c in combatants:
        r = dice.d20(c.init_bonus)
        c.initiative = r.total
        rolls.append({"name": c.name, "roll": r.to_dict()})
    # Ties: higher bonus first, then the party.
    combat.order = [
        c.id
        for c in sorted(
            combatants,
            key=lambda c: (c.initiative, c.init_bonus, c.side == "party"),
            reverse=True,
        )
    ]
    combat.log.append({"type": "initiative", "rolls": rolls})
    advance_to_player(dice, combat)
    return combat


# ---- resolving turns ---------------------------------------------------------------


def _attack(
    dice: Dice, combat: Combat, attacker: Combatant, target: Combatant
) -> dict[str, Any]:
    disadvantage = target.dodging
    roll = dice.d20(attacker.attack_bonus, disadvantage=disadvantage)
    natural = roll.total - attacker.attack_bonus
    crit = natural == 20
    hit = crit or (natural != 1 and roll.total >= target.ac)
    entry: dict[str, Any] = {
        "type": "attack",
        "attacker": attacker.name,
        "attacker_side": attacker.side,
        "target": target.name,
        "attack_name": attacker.attack_name,
        "roll": roll.to_dict(),
        "target_ac": target.ac,
        "hit": hit,
        "crit": crit,
        "disadvantage": disadvantage,
    }
    if hit:
        dmg = dice.roll(attacker.damage)
        total = dmg.total
        if crit:  # roll the damage dice again
            extra = dice.roll(attacker.damage.split("+")[0].split("-")[0])
            total += extra.total
            entry["crit_extra"] = extra.to_dict()
        total = max(1, total)
        absorbed = _hurt(target, total)
        entry.update(
            damage=dmg.to_dict(),
            damage_total=total,
            target_hp=target.hp,
            target_down=not target.alive,
        )
        if absorbed:
            entry["absorbed"] = absorbed
    combat.log.append(entry)
    return entry


def _hurt(target: Combatant, amount: int) -> int:
    """Take damage, the ward first. Returns how much the ward soaked up."""
    absorbed = min(target.ward, amount)
    target.ward -= absorbed
    target.hp = max(0, target.hp - (amount - absorbed))
    return absorbed


# ---- abilities ----------------------------------------------------------------------


def usable_powers(actor: Combatant) -> list[dict[str, Any]]:
    return [p for p in actor.powers if abl.can_use(p, actor.resources)[0]]


def _targets(combat: Combat, actor: Combatant, power: dict[str, Any], target_id: str | None) -> list[Combatant]:
    friendly = power["effect"] in ("heal", "shield")
    pool = combat.living("party" if friendly else "enemy")
    if not pool:
        raise ValueError("There's no one to use that on")
    if power.get("area"):
        if friendly:
            return pool
        first = next((c for c in pool if c.id == target_id), pool[0])
        return [first] + [c for c in pool if c is not first][: abl.AREA_TARGETS - 1]
    if target_id:
        chosen = next((c for c in pool if c.id == target_id), None)
        if chosen is None:
            raise ValueError("Pick a living target for that")
        return [chosen]
    return [actor] if friendly else [pool[0]]


def use_power(dice: Dice, combat: Combat, actor: Combatant, power_id: str, target_id: str | None = None) -> dict[str, Any]:
    """Resolve one ability. Spends its cost, rolls everything, logs one entry."""
    power = next((p for p in actor.powers if p["id"] == power_id), None)
    if power is None:
        raise ValueError("You don't know that ability")
    targets = _targets(combat, actor, power, target_id)
    spent = abl.spend(power, actor.resources)
    n = power["n"]
    entry: dict[str, Any] = {
        "type": "power",
        "actor": actor.name,
        "actor_side": actor.side,
        "power": power["name"],
        "effect": power["effect"],
        "spent": spent,
        "targets": [],
    }
    for t in targets:
        hit: dict[str, Any] = {"name": t.name}
        if power["effect"] == "attack":
            roll = dice.d20(n["bonus"], disadvantage=t.dodging)
            natural = roll.total - n["bonus"]
            ok = natural == 20 or (natural != 1 and roll.total >= t.ac)
            hit.update(roll=roll.to_dict(), ac=t.ac, hit=ok, crit=natural == 20)
            if ok:
                dmg = dice.roll(n["dice"])
                total = dmg.total + (dice.roll(n["dice"].split("+")[0].split("-")[0]).total if natural == 20 else 0)
                hit.update(damage=dmg.to_dict(), damage_total=max(1, total), absorbed=_hurt(t, max(1, total)))
        elif power["effect"] == "blast":
            save = dice.d20(t.save_bonus)
            saved = save.total >= n["dc"]
            dmg = dice.roll(n["dice"])
            total = dmg.total // 2 if saved else dmg.total
            hit.update(save=save.to_dict(), dc=n["dc"], saved=saved, damage=dmg.to_dict(), damage_total=total)
            if total:
                hit["absorbed"] = _hurt(t, total)
        elif power["effect"] == "heal":
            roll = dice.roll(n["dice"])
            healed = min(roll.total, t.max_hp - t.hp)
            t.hp += healed
            hit.update(roll=roll.to_dict(), healed=healed)
        elif power["effect"] == "shield":
            roll = dice.roll(n["dice"])
            t.ward = max(t.ward, roll.total)
            hit.update(roll=roll.to_dict(), ward=t.ward)
        elif power["effect"] == "strike":
            blow = _attack(dice, combat, actor, t)
            combat.log.remove(blow)
            if blow["hit"]:
                extra = dice.roll(n["extra"])
                bonus = extra.total + (dice.roll(n["extra"]).total if blow["crit"] else 0)
                absorbed = _hurt(t, bonus)
                blow.update(
                    extra=extra.to_dict(),
                    damage_total=blow["damage_total"] + bonus,
                    target_hp=t.hp,
                    target_down=not t.alive,
                    absorbed=blow.get("absorbed", 0) + absorbed,
                )
            hit.update(blow=blow)
        hit["down"] = t.side == "enemy" and not t.alive
        entry["targets"].append(hit)
    combat.log.append(entry)
    return entry


def _best_power(actor: Combatant, combat: Combat) -> tuple[dict[str, Any], str | None] | None:
    """A companion's choice: heal the badly hurt, else the strongest attack worth spending on."""
    usable = usable_powers(actor)
    hurt = [c for c in combat.living("party") if c.hp <= c.max_hp * 0.4]
    heals = [p for p in usable if p["effect"] == "heal"]
    if hurt and heals:
        target = min(hurt, key=lambda c: c.hp / c.max_hp)
        return max(heals, key=lambda p: p["tier"]), target.id
    foes = combat.living("enemy")
    if not foes:
        return None
    big_fight = len(foes) >= 3 or any(f.threat in ("elite", "boss") for f in foes)
    attacks = [p for p in usable if p["effect"] in ("attack", "blast", "strike")]
    if not big_fight:
        attacks = [p for p in attacks if int(p["tier"]) == 0]
    if not attacks:
        return None
    if len(foes) >= 2:
        areas = [p for p in attacks if p.get("area")]
        if areas:
            attacks = areas
    choice = max(attacks, key=lambda p: (int(p["tier"]), p["effect"] != "strike"))
    if (
        int(choice["tier"]) == 0
        and choice["effect"] != "strike"
        and average(choice["n"]["dice"]) < average(actor.damage)
    ):
        return None  # their weapon does better
    target = min(foes, key=lambda f: (f.hp, f.ac))
    return choice, target.id


def _check_end(combat: Combat) -> bool:
    if not combat.living("enemy"):
        combat.status = "victory"
    elif not combat.living("party"):
        combat.status = "defeat"
    return combat.status != "active"


def _next_turn(combat: Combat) -> None:
    for _ in range(len(combat.order)):
        combat.turn_index += 1
        if combat.turn_index >= len(combat.order):
            combat.turn_index = 0
            combat.round += 1
        if combat.current.alive:
            return


def _ally_turn(dice: Dice, combat: Combat, ally: Combatant) -> None:
    """A companion's turn: drink a potion when badly hurt, otherwise focus the weakest foe."""
    if ally.potions > 0 and ally.hp <= ally.max_hp * 0.35:
        roll = dice.roll(ally.potion_heal)
        healed = min(roll.total, ally.max_hp - ally.hp)
        ally.hp += healed
        ally.potions -= 1
        ally.potions_used += 1
        combat.log.append(
            {
                "type": "item",
                "actor": ally.name,
                "item": "a healing potion",
                "roll": roll.to_dict(),
                "healed": healed,
            }
        )
        return
    pick = _best_power(ally, combat)
    if pick:
        use_power(dice, combat, ally, pick[0]["id"], pick[1])
        return
    foes = combat.living("enemy")
    if foes:
        _attack(dice, combat, ally, min(foes, key=lambda f: (f.hp, f.ac)))


def advance_to_player(dice: Dice, combat: Combat) -> None:
    """Run enemy and companion turns until the player's hero acts or the fight ends."""
    guard = 0
    while (
        combat.status == "active"
        and combat.current.controlled == "ai"
        or (combat.status == "active" and combat.current.side == "enemy")
    ):
        guard += 1
        if guard > 200:
            break
        actor = combat.current
        actor.dodging = False
        if actor.side == "enemy":
            targets = combat.living("party")
            if targets:
                _attack(dice, combat, actor, min(targets, key=lambda t: t.hp))
        else:
            _ally_turn(dice, combat, actor)
        if _check_end(combat):
            return
        _next_turn(combat)
    if combat.status == "active":
        combat.current.dodging = False  # dodge lasts until your next turn


def player_action(
    dice: Dice,
    combat: Combat,
    action: Literal["attack", "dodge", "flee", "ability"],
    target_id: str | None = None,
    flee_bonus: int = 0,
    ability_id: str | None = None,
) -> None:
    if combat.status != "active":
        raise ValueError("The fight is over")
    actor = combat.current
    if actor.side != "party":
        raise ValueError("It isn't your turn")
    if action == "attack":
        enemies = combat.living("enemy")
        target = (
            next((e for e in enemies if e.id == target_id), None)
            if target_id
            else (enemies[0] if enemies else None)
        )
        if target is None:
            raise ValueError("Pick a living enemy to attack")
        _attack(dice, combat, actor, target)
    elif action == "ability":
        use_power(dice, combat, actor, ability_id or "", target_id)
    elif action == "dodge":
        actor.dodging = True
        combat.log.append({"type": "dodge", "actor": actor.name})
    elif action == "flee":
        dc = 10 + 2 * (len(combat.living("enemy")) - 1)
        roll = dice.d20(flee_bonus)
        ok = roll.total >= dc
        combat.log.append(
            {
                "type": "flee",
                "actor": actor.name,
                "roll": roll.to_dict(),
                "dc": dc,
                "success": ok,
            }
        )
        if ok:
            combat.status = "fled"
            return
    else:
        raise ValueError(f"Unknown action {action!r}")
    if _check_end(combat):
        return
    _next_turn(combat)
    advance_to_player(dice, combat)


def use_item(dice: Dice, combat: Combat, item_name: str, heal: str) -> int:
    """Drink a potion on your turn: heal, then the enemies act. Returns HP healed."""
    if combat.status != "active":
        raise ValueError("The fight is over")
    actor = combat.current
    if actor.side != "party":
        raise ValueError("It isn't your turn")
    roll = dice.roll(heal)
    healed = min(roll.total, actor.max_hp - actor.hp)
    actor.hp += healed
    combat.log.append(
        {
            "type": "item",
            "actor": actor.name,
            "item": item_name,
            "roll": roll.to_dict(),
            "healed": healed,
        }
    )
    _next_turn(combat)
    advance_to_player(dice, combat)
    return healed


def describe_log_entry(e: dict[str, Any]) -> str:
    """One line of plain text for the play log."""
    if e["type"] == "initiative":
        order = ", ".join(
            f"{r['name']} {r['roll']['total']}"
            for r in sorted(e["rolls"], key=lambda r: -r["roll"]["total"])
        )
        return f"Initiative: {order}."
    if e["type"] == "attack":
        r = e["roll"]
        head = f"{e['attacker']} attacks {e['target']} with {e['attack_name']}: {r['detail']} vs AC {e['target_ac']}"
        if not e["hit"]:
            return f"{head}. Miss."
        crit = " Critical hit!" if e["crit"] else ""
        down = f" {e['target']} goes down." if e.get("target_down") else ""
        return f"{head}.{crit} Hit for {e['damage_total']} damage.{down}"
    if e["type"] == "dodge":
        return f"{e['actor']} takes the Dodge action; attacks against them have disadvantage."
    if e["type"] == "flee":
        r = e["roll"]
        outcome = "gets away!" if e["success"] else "can't break away."
        return f"{e['actor']} tries to flee: {r['detail']} vs DC {e['dc']}, {outcome}"
    if e["type"] == "power":
        return describe_power(e)
    if e["type"] == "item":
        return f"{e['actor']} uses {e['item']}: {e['roll']['detail']}, healing {e['healed']} HP."
    return str(e)


def describe_power(e: dict[str, Any]) -> str:
    paid = f" ({e['spent']})" if e.get("spent") else ""
    parts = []
    for t in e["targets"]:
        if e["effect"] == "attack":
            r = t["roll"]
            if t["hit"]:
                parts.append(f"{t['name']}: {r['detail']} vs AC {t['ac']}, hit for {t['damage_total']}")
            else:
                parts.append(f"{t['name']}: {r['detail']} vs AC {t['ac']}, miss")
        elif e["effect"] == "blast":
            how = "saves" if t["saved"] else "fails the save"
            parts.append(f"{t['name']} {how} ({t['save']['total']} vs DC {t['dc']}), takes {t['damage_total']}")
        elif e["effect"] == "heal":
            parts.append(f"{t['name']} heals {t['healed']}")
        elif e["effect"] == "shield":
            parts.append(f"{t['name']} is warded for {t['ward']}")
        elif e["effect"] == "strike":
            b = t["blow"]
            parts.append(
                f"{t['name']}: {b['roll']['detail']} vs AC {b['target_ac']}, "
                + (f"hit for {b['damage_total']}" if b["hit"] else "miss")
            )
        if t.get("down"):
            parts[-1] += f", {t['name']} goes down"
    return f"{e['actor']} uses {e['power']}{paid}: " + "; ".join(parts) + "."
