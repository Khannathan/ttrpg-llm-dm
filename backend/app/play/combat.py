"""Turn-based combat, run entirely by code.

The DM names the enemies and picks a threat tier for each; this module turns tiers into
stat blocks, keeps the encounter within a budget for the party's level, rolls
initiative, and resolves every attack with the dice engine. The DM only narrates the
start and the end, which keeps fights fast on a local model.
"""

from __future__ import annotations

import copy
import random
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from app.play import tactics as tac
from app.rules import abilities as abl
from app.rules import levels as lv
from app.rules.dice import Dice
from app.rules.items import average, equipped, weapon_profile

Threat = Literal["minion", "standard", "elite", "boss"]

# Tuned for a lone level 1 hero (8-12 HP, AC 11-14): a "standard" foe is a fair fight.
THREATS: dict[str, dict[str, Any]] = {
    "minion": {"hp": 5, "ac": 11, "attack": 2, "damage": "1d4", "init": 1, "xp": 25},
    "standard": {"hp": 10, "ac": 12, "attack": 3, "damage": "1d6+1", "init": 2, "xp": 50},
    "elite": {"hp": 25, "ac": 13, "attack": 4, "damage": "1d8+2", "init": 2, "xp": 175},
    "boss": {"hp": 32, "ac": 14, "attack": 5, "damage": "2d6+3", "init": 3, "xp": 250},
}  # fmt: skip
TIER_ORDER = ["minion", "standard", "elite", "boss"]
SAVE_BONUS = {"minion": 0, "standard": 1, "elite": 3, "boss": 5}
XP_BUDGET_PER_LEVEL = 75  # per party member: a "hard" fight for a lone level 1 hero
CROWD_FACTOR = 0.25  # each enemy past the first makes the fight this much harder
MAX_ENEMIES = 6
COST_PER_LEVEL = 0.2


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
    powers: list[dict[str, Any]] = field(
        default_factory=list
    )  # usable abilities, numbers worked out
    resources: dict[str, Any] = field(
        default_factory=dict
    )  # slots, points or uses left
    ward: int = 0  # temporary hit points
    save_bonus: int = 0
    saves: dict[str, int] = field(default_factory=dict)  # per ability, for heroes
    conditions: list[dict[str, Any]] = field(default_factory=list)  # {"name", "rounds"}
    band: Literal["front", "back"] = "front"  # archers and casters hang back
    engaged_by: str | None = None  # the melee foe on this hero (ranged attacks suffer)
    special: dict[str, Any] | None = None
    phase: int = 1  # bosses fight harder once bloodied
    out: str = ""  # "fled" or "surrendered": out of the fight but not dead
    morale_checked: bool = False
    started: bool = False  # start-of-turn effects done
    attacks: int = 1  # weapon swings per Attack action
    role: str = ""  # a hero's class role, for the companion AI
    order: str = "free"  # companions: "free", "focus" (on focus_id) or "hold"
    focus_id: str | None = None
    guarding: str | None = None  # a fighter shielding a wounded friend until their next turn
    auto: bool = False  # a player's hero the game is playing for now (their player is away)

    @property
    def alive(self) -> bool:
        return self.hp > 0 and not self.out

    def has(self, condition: str) -> bool:
        return any(c["name"] == condition for c in self.conditions)


@dataclass
class Combat:
    id: str
    combatants: list[Combatant]
    order: list[str] = field(default_factory=list)
    turn_index: int = 0
    round: int = 1
    status: Literal["active", "victory", "defeat", "fled"] = "active"
    log: list[dict[str, Any]] = field(default_factory=list)
    start_enemies: int = 0
    leader_down: bool = False
    turn_started: float = 0.0  # when the current turn began (for the turn timer)
    turn_seconds: int = 60  # with friends, how long a turn waits before the game plays it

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
            start_enemies=d.get("start_enemies", 0),
            leader_down=d.get("leader_down", False),
            turn_started=d.get("turn_started", 0.0),
            turn_seconds=d.get("turn_seconds", 60),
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
        total = 0
        for c in self.combatants:
            if c.side == "enemy" and not c.alive:
                total += c.xp // 2 if c.out == "fled" else c.xp
        return total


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
    specs: list[dict[str, Any]],
    level: int,
    party_size: int = 1,
    health: float = 1.0,
    scale: float = 1.0,
) -> list[dict[str, Any]]:
    """Downgrade or drop enemies until the fight is survivable for the party.

    The DM picks *what* attacks; the code decides *how much*. Numbers count: two foes are
    harder than one of twice the XP, and a wounded party gets an easier fight.
    """
    # Foes grow with the party (see start_combat), so each one costs more at higher levels.
    power = 1 + COST_PER_LEVEL * (level - 1)
    budget = (
        XP_BUDGET_PER_LEVEL * level * party_size * max(0.4, min(1.0, health)) * scale
    )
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
        return (
            sum(THREATS[e["threat"]]["xp"] for e in expanded)
            * power
            * (1 + CROWD_FACTOR * (len(expanded) - 1))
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
        potions=sum(int(i.get("qty", 1)) for i in potions),
        potion_heal=potions[0]["heal"] if potions else "2d4+2",
        powers=[
            {**p, "n": abl.numbers(p, sheet)}
            for p in sheet.get("powers", [])
            if p["effect"] != "utility"
        ],
        resources={**copy.deepcopy(sheet.get("resources") or {}), "fight_used": []},
        save_bonus=sheet["proficiency_bonus"],
        saves=dict(sheet.get("saving_throws") or {}),
        attacks=attacks_per_action(sheet),
        role=sheet.get("class_role") or "martial",
    )


HIT_ODDS = 0.65  # a typical chance to hit, for the companion AI's sums
EXTRA_ATTACK_ROLES = ("martial", "skirmisher", "hybrid")
EXTRA_ATTACK_LEVEL = 5


def attacks_per_action(sheet: dict[str, Any]) -> int:
    """Fighters learn to strike twice: weapon roles get a second swing at level 5."""
    role = sheet.get("class_role") or "martial"
    level = lv.rank(int(sheet.get("level", 1)))
    return 2 if role in EXTRA_ATTACK_ROLES and level >= EXTRA_ATTACK_LEVEL else 1


def _weapon_attacks(
    dice: Dice,
    combat: Combat,
    actor: Combatant,
    target: Combatant,
    disadvantage: bool = False,
    swings: int | None = None,
) -> None:
    """The Attack action: each extra swing goes to the same foe, or the next one in reach."""
    for swing in range(actor.attacks if swings is None else swings):
        if swing or not target.alive:
            if not target.alive:
                foes = [
                    f for f in combat.living("enemy") if reachable(combat, actor, f)
                ]
                if not foes:
                    return
                target = min(foes, key=lambda f: (f.hp, f.ac))
            disadvantage = False  # only the charging blow is clumsy
        _attack(dice, combat, actor, target, disadvantage=disadvantage)


DIFFICULTY = {"story": 0.7, "normal": 1.0, "hard": 1.35}
HP_PER_LEVEL = (
    0.25  # foes get tougher with the party, but the budget also buys more of them
)


def _scaled_damage(expr: str, level: int) -> str:
    """Foes hit a little harder as the party levels: +1 damage every 2 levels."""
    extra = (level - 1) // 2
    if not extra:
        return expr
    dice_part, _, flat = expr.partition("+")
    return f"{dice_part}+{int(flat or 0) + extra}"


def start_combat(
    dice: Dice,
    character: dict[str, Any],
    enemy_specs: list[dict[str, Any]],
    allies: list[dict[str, Any]] | None = None,
    difficulty: str = "normal",
    players: list[dict[str, Any]] | None = None,
    advance: bool = True,
) -> Combat:
    """Start a fight: the player's hero, other players' heroes in the party (each played by
    their own player), any companions (run by code), and the foes. The foes are sized for
    the whole party, at its average level. With ``advance=False`` nobody acts yet, so the
    caller can add reinforcements first and then call ``advance_to_player``."""
    allies = [a for a in (allies or []) if a.get("hp", 0) > 0]
    players = [p for p in (players or []) if p.get("hp", 0) > 0]
    party = [character, *players, *allies]
    # Classic fights scale by rank (the old ten levels); they go away with the card switch-over.
    level = lv.rank(max(1, round(sum(int(m.get("level", 1)) for m in party) / len(party))))
    health = sum(m["hp"] for m in party) / max(1, sum(m["max_hp"] for m in party))
    enemies = fit_budget(
        enemy_specs,
        level,
        party_size=len(party),
        health=health,
        scale=DIFFICULTY.get(difficulty, 1.0),
    )
    rng = getattr(dice, "rng", None) or random.Random()
    scale = 1 + HP_PER_LEVEL * (level - 1)
    combatants = [_party_member(character, "pc", "player")]
    combatants += [_party_member(p, f"pc{i + 2}", "player") for i, p in enumerate(players)]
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
                attack_bonus=t["attack"] + (level - 1) // 3,
                damage=_scaled_damage(t["damage"], level),
                attack_name=spec.get("attack_name") or "an attack",
                init_bonus=t["init"],
                threat=spec["threat"],
                xp=t["xp"],
                save_bonus=SAVE_BONUS[spec["threat"]] + (level - 1) // 4,
                band="back" if spec.get("ranged") else "front",
                special=tac.pick_special(
                    rng,
                    spec["threat"],
                    spec.get("attack_name") or "",
                    spec.get("description", ""),
                    level,
                ),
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

    combat = Combat(
        id=uuid.uuid4().hex[:8],
        combatants=combatants,
        start_enemies=sum(c.side == "enemy" for c in combatants),
    )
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
    if advance:
        advance_to_player(dice, combat)
    return combat


# ---- resolving turns ---------------------------------------------------------------


def _attack_mods(
    combat: Combat, attacker: Combatant, target: Combatant, ranged: bool
) -> tuple[bool, bool]:
    """Advantage and disadvantage from conditions, dodging and who's in melee with whom."""
    adv = any(target.has(c) for c in tac.TARGET_ADVANTAGE)
    dis = target.dodging or any(attacker.has(c) for c in tac.ATTACK_DISADVANTAGE)
    if target.side == "party" and any(
        c.guarding == target.id and c.alive and c.id != target.id for c in combat.combatants
    ):
        dis = True  # a companion stands over them
    if target.has("prone"):
        if ranged:
            dis = True
        else:
            adv = True
    if ranged:
        if attacker.side == "party" and attacker.engaged_by:
            foe = next(
                (c for c in combat.combatants if c.id == attacker.engaged_by), None
            )
            dis = dis or bool(foe and foe.alive)
        elif attacker.side == "enemy" and attacker.band == "front" and attacker.ranged:
            dis = True  # someone charged the archer
    return adv, dis


def _save(
    dice: Dice, c: Combatant, ability: str, dc: int
) -> tuple[dict[str, Any], bool]:
    if ability in ("STR", "DEX") and any(c.has(x) for x in tac.FAIL_PHYSICAL_SAVES):
        return {
            "expression": "",
            "rolls": [],
            "kept": [],
            "modifier": 0,
            "total": 0,
            "detail": "stunned: fails",
        }, False
    bonus = c.saves.get(ability, c.save_bonus) if c.saves else c.save_bonus
    roll = dice.d20(bonus)
    return roll.to_dict(), roll.total >= dc


def _afflict(c: Combatant, name: str, rounds: int | None = None) -> None:
    rounds = rounds or tac.duration(name)
    for existing in c.conditions:
        if existing["name"] == name:
            existing["rounds"] = max(existing["rounds"], rounds)
            return
    c.conditions.append({"name": name, "rounds": rounds})


def _rider(
    dice: Dice,
    combat: Combat,
    source: Combatant,
    target: Combatant,
    entry: dict[str, Any],
) -> None:
    """A foe's on-hit special: the target saves or suffers the condition."""
    sp = source.special
    if not sp or sp["kind"] != "rider" or not target.alive:
        return
    save, ok = _save(dice, target, sp["save"], sp["dc"])
    entry["rider"] = {
        "label": sp["label"],
        "condition": sp["condition"],
        "save": save,
        "dc": sp["dc"],
        "saved": ok,
    }
    if not ok:
        _afflict(target, sp["condition"])


def _attack(
    dice: Dice,
    combat: Combat,
    attacker: Combatant,
    target: Combatant,
    disadvantage: bool = False,
) -> dict[str, Any]:
    adv, dis = _attack_mods(combat, attacker, target, attacker.ranged)
    dis = dis or disadvantage
    roll = dice.d20(attacker.attack_bonus, advantage=adv, disadvantage=dis)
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
        "disadvantage": dis and not adv,
        "advantage": adv and not dis,
    }
    if attacker.side == "enemy" and not attacker.ranged and target.side == "party":
        target.engaged_by = attacker.id
    if hit:
        dmg = dice.roll(attacker.damage)
        total = dmg.total
        if crit:  # roll the damage dice again
            extra = dice.roll(attacker.damage.split("+")[0].split("-")[0])
            total += extra.total
            entry["crit_extra"] = extra.to_dict()
        total = max(1, total)
        absorbed = _hurt(combat, target, total)
        entry.update(
            damage=dmg.to_dict(),
            damage_total=total,
            target_hp=target.hp,
            target_down=not target.alive,
        )
        if absorbed:
            entry["absorbed"] = absorbed
        if attacker.side == "enemy":
            _rider(dice, combat, attacker, target, entry)
    combat.log.append(entry)
    return entry


def _hurt(combat: Combat | None, target: Combatant, amount: int) -> int:
    """Take damage, the ward first. Returns how much the ward soaked up."""
    absorbed = min(target.ward, amount)
    target.ward -= absorbed
    target.hp = max(0, target.hp - (amount - absorbed))
    if (
        combat is not None
        and target.hp == 0
        and target.side == "enemy"
        and target.threat in ("elite", "boss")
    ):
        combat.leader_down = True
    return absorbed


# ---- abilities ----------------------------------------------------------------------


def usable_powers(actor: Combatant) -> list[dict[str, Any]]:
    return [p for p in actor.powers if abl.can_use(p, actor.resources)[0]]


def _targets(
    combat: Combat, actor: Combatant, power: dict[str, Any], target_id: str | None
) -> list[Combatant]:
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
        if power["effect"] == "strike" and not reachable(combat, actor, chosen):
            raise ValueError(f"{chosen.name} is behind the line; charge to reach them")
        return [chosen]
    if friendly:
        return [actor]
    if power["effect"] == "strike":
        return [next((c for c in pool if reachable(combat, actor, c)), pool[0])]
    return [pool[0]]


def reachable(combat: Combat, actor: Combatant, target: Combatant) -> bool:
    """Melee can't reach foes standing back while others hold the front line."""
    if actor.ranged or target.band == "front":
        return True
    return not any(c.band == "front" for c in combat.living("enemy"))


def use_power(
    dice: Dice,
    combat: Combat,
    actor: Combatant,
    power_id: str,
    target_id: str | None = None,
) -> dict[str, Any]:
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
        landed = False
        if power["effect"] == "attack":
            adv, dis = _attack_mods(combat, actor, t, ranged=True)
            roll = dice.d20(n["bonus"], advantage=adv, disadvantage=dis)
            natural = roll.total - n["bonus"]
            ok = natural == 20 or (natural != 1 and roll.total >= t.ac)
            hit.update(roll=roll.to_dict(), ac=t.ac, hit=ok, crit=natural == 20)
            if ok:
                landed = True
                dmg = dice.roll(n["dice"])
                total = dmg.total + (
                    dice.roll(n["dice"].split("+")[0].split("-")[0]).total
                    if natural == 20
                    else 0
                )
                hit.update(
                    damage=dmg.to_dict(),
                    damage_total=max(1, total),
                    absorbed=_hurt(combat, t, max(1, total)),
                )
        elif power["effect"] == "blast":
            save, saved = _save(dice, t, n["save"], n["dc"])
            dmg = dice.roll(n["dice"])
            total = dmg.total // 2 if saved else dmg.total
            hit.update(
                save=save,
                dc=n["dc"],
                saved=saved,
                damage=dmg.to_dict(),
                damage_total=total,
            )
            landed = not saved
            if total:
                hit["absorbed"] = _hurt(combat, t, total)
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
                landed = True
                extra = dice.roll(n["extra"])
                bonus = extra.total + (
                    dice.roll(n["extra"]).total if blow["crit"] else 0
                )
                absorbed = _hurt(combat, t, bonus)
                blow.update(
                    extra=extra.to_dict(),
                    damage_total=blow["damage_total"] + bonus,
                    target_hp=t.hp,
                    target_down=not t.alive,
                    absorbed=blow.get("absorbed", 0) + absorbed,
                )
            hit.update(blow=blow)
        cond = power.get("condition")
        if landed and cond in tac.CONDITIONS and t.alive:
            if power["effect"] == "blast":
                _afflict(t, cond)
                hit["condition"] = cond
            else:  # a hit: the target gets a save to shrug it off
                save, ok = _save(dice, t, "CON", n["dc"])
                hit["rider"] = {
                    "condition": cond,
                    "save": save,
                    "dc": n["dc"],
                    "saved": ok,
                }
                if not ok:
                    _afflict(t, cond)
        hit["down"] = t.side == "enemy" and not t.alive
        entry["targets"].append(hit)
    combat.log.append(entry)
    if power["effect"] == "strike" and actor.attacks > 1 and targets:
        # A strike is the first swing of the Attack action; the rest still follow.
        _weapon_attacks(dice, combat, actor, targets[0], swings=actor.attacks - 1)
    return entry


def _best_power(
    actor: Combatant, combat: Combat
) -> tuple[dict[str, Any], str | None] | None:
    """A companion's choice: heal the badly hurt, else the strongest attack worth spending on."""
    usable = usable_powers(actor)
    hurt = [c for c in combat.living("party") if c.hp <= c.max_hp * 0.4]
    heals = [p for p in usable if p["effect"] == "heal"]
    if hurt and heals:
        target = min(hurt, key=lambda c: c.hp / c.max_hp)
        best = max(heals, key=lambda p: average(p["n"]["dice"]))
        # A trickle of healing on a big hero only wastes the turn; hitting back does more.
        if average(best["n"]["dice"]) >= target.max_hp * 0.2:
            return best, target.id
    foes = combat.living("enemy")
    if not foes:
        return None
    big_fight = len(foes) >= 3 or any(f.threat in ("elite", "boss") for f in foes)
    attacks = [p for p in usable if p["effect"] in ("attack", "blast", "strike")]
    if not big_fight:
        attacks = [p for p in attacks if int(p["tier"]) == 0]
    if not attacks:
        return None
    weapon = average(actor.damage) * HIT_ODDS

    def value(p: dict[str, Any]) -> float:
        """Rough expected damage this turn, to compare with simply swinging."""
        n = p["n"]
        if p["effect"] == "strike":
            return weapon * actor.attacks + average(n["extra"]) * HIT_ODDS
        hits = min(len(foes), 3) if p.get("area") else 1
        odds = (
            0.75 if p["effect"] == "blast" else HIT_ODDS
        )  # a saved blast still halves
        return average(n["dice"]) * odds * hits

    choice = max(attacks, key=lambda p: (value(p), -int(p["tier"])))
    if value(choice) <= weapon * actor.attacks:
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


def _shaken(combat: Combat) -> bool:
    """The foes' nerve breaks once half of them are gone or their leader falls."""
    if combat.start_enemies < 2:
        return False
    living = len(combat.living("enemy"))
    return combat.leader_down or living <= combat.start_enemies // 2


def _begin_turn(dice: Dice, combat: Combat, actor: Combatant) -> bool:
    """Start-of-turn effects. Returns False if the actor can't act this turn."""
    actor.dodging = False  # dodge lasts until your next turn
    actor.guarding = None
    if actor.has("prone"):
        actor.conditions = [c for c in actor.conditions if c["name"] != "prone"]
        combat.log.append(
            {
                "type": "condition_end",
                "actor": actor.name,
                "condition": "prone",
                "text": "stands up",
            }
        )
    if actor.has("burning"):
        roll = dice.roll("1d6")
        _hurt(combat, actor, roll.total)
        combat.log.append(
            {
                "type": "burn",
                "actor": actor.name,
                "roll": roll.to_dict(),
                "down": not actor.alive,
            }
        )
        if not actor.alive:
            return False
    if actor.side == "enemy":
        if (
            actor.threat == "boss"
            and actor.phase == 1
            and actor.hp <= actor.max_hp // 2
        ):
            actor.phase = 2
            actor.attack_bonus += 2
            if actor.special:
                actor.special["ready"] = True
            combat.log.append({"type": "phase", "actor": actor.name})
        sp = actor.special
        if sp and sp["kind"] == "active" and not sp["ready"]:
            r = dice.roll("1d6")
            sp["ready"] = r.total >= 5
        if actor.threat != "boss" and not actor.morale_checked and _shaken(combat):
            actor.morale_checked = True
            roll = dice.d20(actor.save_bonus)
            dc = tac.morale_dc(combat.leader_down)
            if roll.total < dc:
                rng = getattr(dice, "rng", None) or random.Random()
                actor.out = (
                    "fled"
                    if actor.threat == "minion" or rng.random() < 0.5
                    else "surrendered"
                )
            combat.log.append(
                {
                    "type": "morale",
                    "actor": actor.name,
                    "roll": roll.to_dict(),
                    "dc": dc,
                    "result": actor.out or "holds",
                }
            )
            if actor.out:
                return False
    if actor.has("stunned"):
        combat.log.append({"type": "stunned", "actor": actor.name})
        return False
    return True


def _end_turn(combat: Combat, actor: Combatant) -> None:
    actor.started = False
    kept = []
    for c in actor.conditions:
        c["rounds"] -= 1
        if c["rounds"] > 0:
            kept.append(c)
        else:
            combat.log.append(
                {
                    "type": "condition_end",
                    "actor": actor.name,
                    "condition": c["name"],
                    "text": f"is no longer {c['name']}",
                }
            )
    actor.conditions = kept


def _use_special(
    dice: Dice, combat: Combat, actor: Combatant, targets: list[Combatant]
) -> None:
    """An enemy's active special: everyone it reaches saves, or suffers damage and/or a condition."""
    sp = actor.special or {}
    sp["ready"] = False
    hit = targets if sp.get("area") else [min(targets, key=lambda t: t.hp)]
    entry: dict[str, Any] = {
        "type": "special",
        "actor": actor.name,
        "label": sp["label"],
        "save": sp["save"],
        "dc": sp["dc"],
        "targets": [],
    }
    for t in hit:
        save, ok = _save(dice, t, sp["save"], sp["dc"])
        row: dict[str, Any] = {"name": t.name, "save": save, "saved": ok}
        if sp.get("dice"):
            dmg = dice.roll(sp["dice"])
            total = dmg.total // 2 if ok else dmg.total
            row.update(damage=dmg.to_dict(), damage_total=total)
            if total:
                _hurt(combat, t, total)
        if sp.get("condition") and not ok:
            _afflict(t, sp["condition"])
            row["condition"] = sp["condition"]
        row["down"] = not t.alive
        entry["targets"].append(row)
    combat.log.append(entry)


def _enemy_turn(dice: Dice, combat: Combat, actor: Combatant) -> None:
    targets = combat.living("party")
    if not targets:
        return
    sp = actor.special
    if sp and sp["kind"] == "active" and sp["ready"]:
        _use_special(dice, combat, actor, targets)
        return
    # A bloodied boss lashes out twice, but only when it has a party to spread its blows over.
    swings = 2 if actor.phase == 2 and len(targets) > 1 else 1
    for _ in range(swings):
        targets = combat.living("party")
        if not targets:
            return
        _attack(dice, combat, actor, min(targets, key=lambda t: t.hp))


def add_reinforcement(dice: Dice, combat: Combat, name: str, level: int) -> Combatant:
    """Someone sent by a friendly faction joins the party's side, run by code."""
    level = lv.rank(level)
    t = THREATS["standard"]
    scale = 1 + HP_PER_LEVEL * (level - 1)
    hp = max(1, round(t["hp"] * scale * 1.5))
    helper = Combatant(
        id=f"help{sum(c.id.startswith('help') for c in combat.combatants) + 1}",
        name=name,
        side="party",
        hp=hp,
        max_hp=hp,
        ac=t["ac"] + 2 + (level - 1) // 4,
        attack_bonus=t["attack"] + 1 + (level - 1) // 3,
        damage=_scaled_damage("1d8+2", level),
        attack_name="a blade",
        init_bonus=t["init"],
        controlled="ai",
        role="martial",
        attacks=2 if level >= EXTRA_ATTACK_LEVEL else 1,
    )
    helper.initiative = dice.d20(helper.init_bonus).total
    combat.combatants.append(helper)
    current = combat.order[combat.turn_index] if combat.order else None
    combat.order = [
        c.id
        for c in sorted(
            combat.combatants,
            key=lambda c: (c.initiative, c.init_bonus, c.side == "party"),
            reverse=True,
        )
    ]
    if current:
        combat.turn_index = combat.order.index(current)
    combat.log.append({"type": "reinforcement", "actor": name})
    return helper


ORDERS = ("free", "focus", "hold")


def set_order(combat: Combat, ally_id: str, order: str, focus_id: str | None = None) -> Combatant:
    """The player tells a companion how to fight. Doesn't use anyone's turn."""
    ally = next((c for c in combat.combatants if c.id == ally_id or c.character_id == ally_id), None)
    if ally is None or ally.side != "party" or ally.controlled != "ai":
        raise ValueError("That isn't one of your companions")
    if order not in ORDERS:
        raise ValueError("Orders are free, focus or hold")
    if order == "focus":
        foe = next((c for c in combat.living("enemy") if c.id == focus_id), None)
        if foe is None:
            raise ValueError("Pick a living foe for them to focus on")
        ally.focus_id = foe.id
    else:
        ally.focus_id = None
    ally.order = order
    return ally


def _ally_turn(dice: Dice, combat: Combat, ally: Combatant) -> None:
    """A companion's turn: drink a potion when badly hurt, follow the player's order, use an
    ability if one fits, guard a wounded friend if they're a fighter, else attack."""
    ally.guarding = None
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
    if ally.order == "hold":
        # Hang back: only help (heal or ward), otherwise keep their head down.
        if pick and pick[0]["effect"] in ("heal", "shield"):
            try:
                use_power(dice, combat, ally, pick[0]["id"], pick[1])
                return
            except ValueError:
                pass
        ally.dodging = True
        combat.log.append({"type": "dodge", "actor": ally.name})
        return
    focus = next((f for f in combat.living("enemy") if f.id == ally.focus_id), None)
    if ally.order == "focus" and focus is None:
        ally.order, ally.focus_id = "free", None  # their mark is down: back to their own judgment
    if pick and focus and pick[1] and pick[0]["effect"] in ("attack", "strike"):
        pick = (pick[0], focus.id)
    if pick:
        try:
            use_power(dice, combat, ally, pick[0]["id"], pick[1])
            return
        except ValueError:
            pass  # out of reach after all: just attack
    if ally.role in ("martial", "hybrid"):
        wounded = [
            c for c in combat.living("party") if c.id != ally.id and c.hp <= c.max_hp * 0.5
        ]
        if wounded:
            ward = min(wounded, key=lambda c: c.hp / c.max_hp)
            ally.guarding = ward.id
            combat.log.append({"type": "guard", "actor": ally.name, "target": ward.name})
    if focus:
        if not reachable(combat, ally, focus):
            focus.band = "front"
            combat.log.append({"type": "charge", "actor": ally.name, "target": focus.name})
            _weapon_attacks(dice, combat, ally, focus, disadvantage=True)
        else:
            _weapon_attacks(dice, combat, ally, focus)
        return
    foes = [f for f in combat.living("enemy") if reachable(combat, ally, f)]
    if foes:
        _weapon_attacks(dice, combat, ally, min(foes, key=lambda f: (f.hp, f.ac)))


def advance_to_player(dice: Dice, combat: Combat) -> None:
    """Run turns until the player's hero has to choose, or the fight ends."""
    guard = 0
    while combat.status == "active":
        guard += 1
        if guard > 300:
            break
        actor = combat.current
        if not actor.started:
            actor.started = True
            combat.turn_started = time.time()
            able = _begin_turn(dice, combat, actor)
            if _check_end(combat):
                return
            if not able:
                _end_turn(combat, actor)
                _next_turn(combat)
                continue
        if actor.side == "party" and actor.controlled == "player" and not actor.auto:
            return
        if actor.side == "enemy":
            _enemy_turn(dice, combat, actor)
        else:
            if actor.auto:
                combat.log.append({"type": "auto", "actor": actor.name})
            _ally_turn(dice, combat, actor)
        _end_turn(combat, actor)
        if _check_end(combat):
            return
        _next_turn(combat)


def _finish_player_turn(dice: Dice, combat: Combat, actor: Combatant) -> None:
    _end_turn(combat, actor)
    if _check_end(combat):
        return
    _next_turn(combat)
    advance_to_player(dice, combat)


def auto_turn(dice: Dice, combat: Combat) -> Combatant:
    """The game takes the current hero's turn (their player is away, or took too long)."""
    if combat.status != "active":
        raise ValueError("The fight is over")
    actor = combat.current
    if actor.side != "party" or actor.controlled != "player":
        raise ValueError("It isn't a hero's turn")
    combat.log.append({"type": "auto", "actor": actor.name})
    _ally_turn(dice, combat, actor)
    _finish_player_turn(dice, combat, actor)
    return actor


def player_heroes(combat: Combat) -> list[Combatant]:
    """The heroes in this fight that players control."""
    return [c for c in combat.combatants if c.side == "party" and c.controlled == "player"]


def player_action(
    dice: Dice,
    combat: Combat,
    action: Literal["attack", "dodge", "flee", "ability", "charge"],
    target_id: str | None = None,
    flee_bonus: int = 0,
    ability_id: str | None = None,
) -> None:
    if combat.status != "active":
        raise ValueError("The fight is over")
    actor = combat.current
    if actor.side != "party":
        raise ValueError("It isn't your turn")
    if action in ("attack", "charge"):
        enemies = combat.living("enemy")
        target = (
            next((e for e in enemies if e.id == target_id), None)
            if target_id
            else next((e for e in enemies if reachable(combat, actor, e)), None)
        )
        if target is None:
            raise ValueError("Pick a living enemy to attack")
        if action == "attack" and not reachable(combat, actor, target):
            raise ValueError(f"{target.name} is behind the line; charge to reach them")
        if action == "charge":
            # Push past the front line: the blow is clumsy, but now you're on them.
            target.band = "front"
            combat.log.append(
                {"type": "charge", "actor": actor.name, "target": target.name}
            )
            _weapon_attacks(dice, combat, actor, target, disadvantage=True)
        else:
            _weapon_attacks(dice, combat, actor, target)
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
    _finish_player_turn(dice, combat, actor)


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
    actor.potions = max(0, actor.potions - 1)
    combat.log.append(
        {
            "type": "item",
            "actor": actor.name,
            "item": item_name,
            "roll": roll.to_dict(),
            "healed": healed,
        }
    )
    _finish_player_turn(dice, combat, actor)
    return healed


def describe_log_entry(e: dict[str, Any]) -> str:
    """One line of plain text for the play log."""
    if e["type"] == "initiative":
        order = ", ".join(
            f"{r['name']} {r['roll']['total']}"
            for r in sorted(e["rolls"], key=lambda r: -r["roll"]["total"])
        )
        return f"Initiative: {order}."
    if e["type"] == "timeout":
        return f"{e['actor']} hesitates too long and takes cover."
    if e["type"] == "auto":
        return f"{e['actor']}'s player is away: the game takes their turn."
    if e["type"] == "attack":
        r = e["roll"]
        head = f"{e['attacker']} attacks {e['target']} with {e['attack_name']}: {r['detail']} vs AC {e['target_ac']}"
        if not e["hit"]:
            return f"{head}. Miss."
        crit = " Critical hit!" if e["crit"] else ""
        down = f" {e['target']} goes down." if e.get("target_down") else ""
        rider = ""
        if e.get("rider"):
            r2 = e["rider"]
            rider = f" {e['target']} {'resists' if r2['saved'] else 'is now'} {r2['condition']}."
        return f"{head}.{crit} Hit for {e['damage_total']} damage.{down}{rider}"
    if e["type"] == "dodge":
        return f"{e['actor']} takes the Dodge action; attacks against them have disadvantage."
    if e["type"] == "flee":
        r = e["roll"]
        outcome = "gets away!" if e["success"] else "can't break away."
        return f"{e['actor']} tries to flee: {r['detail']} vs DC {e['dc']}, {outcome}"
    if e["type"] == "power":
        return describe_power(e)
    if e["type"] == "special":
        parts = []
        for t in e["targets"]:
            bit = f"{t['name']} {'saves' if t['saved'] else 'fails'} ({t['save']['total']} vs DC {e['dc']})"
            if "damage_total" in t:
                bit += f", takes {t['damage_total']}"
            if t.get("condition"):
                bit += f", {t['condition']}"
            parts.append(bit)
        return f"{e['actor']} unleashes {e['label']}: " + "; ".join(parts) + "."
    if e["type"] == "morale":
        what = {
            "fled": "breaks and flees!",
            "surrendered": "throws down their weapon and surrenders!",
        }
        return f"{e['actor']} {what.get(e['result'], 'holds their ground.')}"
    if e["type"] == "phase":
        return f"{e['actor']} is bloodied and fights with fury: two attacks a turn now."
    if e["type"] == "charge":
        return f"{e['actor']} charges past the line at {e['target']}."
    if e["type"] == "reinforcement":
        return f"{e['actor']} arrives to fight at your side."
    if e["type"] == "guard":
        return f"{e['actor']} stands over {e['target']}: attacks on them have disadvantage."
    if e["type"] == "stunned":
        return f"{e['actor']} is stunned and loses the turn."
    if e["type"] == "burn":
        return f"{e['actor']} burns for {e['roll']['total']} damage." + (
            " They fall." if e.get("down") else ""
        )
    if e["type"] == "condition_end":
        return f"{e['actor']} {e['text']}."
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
                parts.append(
                    f"{t['name']}: {r['detail']} vs AC {t['ac']}, hit for {t['damage_total']}"
                )
            else:
                parts.append(f"{t['name']}: {r['detail']} vs AC {t['ac']}, miss")
        elif e["effect"] == "blast":
            how = "saves" if t["saved"] else "fails the save"
            parts.append(
                f"{t['name']} {how} ({t['save']['total']} vs DC {t['dc']}), takes {t['damage_total']}"
            )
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
