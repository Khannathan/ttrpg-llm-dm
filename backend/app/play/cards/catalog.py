"""Cards: what a card is, how much it may do, and the templates every card is built from.

The model may name a card and write its flavour; the numbers always come from here. Every
card is priced on one value curve: an Action point buys about 6 damage or 5 Guard at level
1, cheaper cards are a little less efficient and dearer ones a little more, and a card that
also spends a slot, spell points, a use or class-pool points gets a bonus per tier.
``value()`` prices any card and ``check()`` keeps it on the curve, so a generated or
player-tweaked card can never outgrow its cost.

A card is a plain dict, so a fight saves as JSON:

    {"uid", "key", "name", "flavour", "type", "cost", "target", "effects", "keywords",
     "tier", "spend", "fallback", "source", "upgraded"}

type      attack | guard | spell | technique | gambit | junk
target    foe | row | all_foes | self | ally | all_allies | none
effects   applied in order: {"do": "damage", "amount": 6} | {"do": "damage", "dice": "2d6+1"}
          | {"do": "guard", "amount": 5} | {"do": "ward", "amount": 4} | {"do": "heal", "amount": 6}
          | {"do": "status", "status": "poisoned", "stacks": 3} | {"do": "might", "amount": 1}
          | {"do": "draw", "n": 1} | {"do": "action", "n": 1}
keywords  reach, fade, keep, opening, setup, followup, risky, taunt (see KEYWORDS)
spend     {"kind": "spell" | "technique", "tier": n, "id": ability id}: also costs what the
          ability costs today (a slot, spell points or a use by ruleset; class-pool points for
          techniques), paid through rules/abilities.py; with none left the card plays its
          ``fallback`` effects (its tier 0 version)
"""

from __future__ import annotations

import uuid
from typing import Any

from app.play.cards import blocks as _bl
from app.play.cards import statuses as _st
from app.rules import levels as lv
from app.rules import rulebook as _rb

CARD_TYPES = ("attack", "guard", "spell", "technique", "gambit", "junk")
TARGETS = ("foe", "row", "all_foes", "self", "ally", "all_allies", "none")

KEYWORDS: dict[str, str] = {
    "reach": "Can hit the back row while foes still hold the front.",
    "fade": "Removed for the rest of this fight once played.",
    "keep": "Stays in your hand at the end of your turn.",
    "opening": "Always in your first hand.",
    "setup": "Marks the foe: a Follow-up on it this round hits harder.",
    "followup": "Deals 50% more damage to a foe marked by a Set-up this round.",
    "risky": "Rolls dice for its effect instead of a fixed number.",
    "taunt": "Foes attack you this round.",
}
KEYWORDS.update(_bl.KEYWORDS)  # the mechanic library's (blocks.py)

# ---- the value curve ---------------------------------------------------------------

BUDGET = _rb.Tuned("cards.budget.", {0: 3.0, 1: 6.0, 2: 13.0, 3: 21.0})  # value an Action cost buys at level 1
SPEND_BONUS = (
    0.4  # per tier, for cards that also spend a slot, points, a use or pool points
)
LEVEL_GROWTH = 0.2  # cards grow 20% a rank of five levels (foes' HP grows the same: see foes.py)
TOLERANCE = 0.2  # a card may sit this far over or under its budget
ROUNDING = 0.5  # numbers are whole, so allow for rounding
UPGRADE_ROOM = 1.35  # an upgraded (+) card may go this far over

# What one point of each effect is worth.
PRICE = _rb.Tuned("price.", {
    "damage": 1.0,
    "guard": 1.2,
    "ward": 1.5,
    "heal": 1.5,
    "might": 4.0,
    "draw": 3.5,
    "action": 5.0,
    "cleanse": 3.0,
})  # draw and action grow with level (they fetch or fuel stronger cards)
AREA_FACTOR = 1.8  # damage to a row or every foe is worth this much more than to one
ALLIES_FACTOR = 1.8  # the same for guard, ward or healing on every ally
STATUS_PRICE = {  # per stack, as applied to a foe (the kit's tuned prices, statuses.BASE)
    k: d["price"] for k, d in _st.BASE.items() if d["kind"] == "debuff"
}
KEYWORD_PRICE = {"reach": 0.5, "keep": 1.0, "opening": 0.5, "setup": 1.0, "taunt": 1.0}
FADE_DISCOUNT = 0.7  # a card that Fades may be worth 1/0.7 of its budget
FOLLOWUP_PRICE = 0.25  # a Follow-up's bonus, as a share of its damage


def power(level: int) -> float:
    """How much stronger every card is at this level than at level 1: 20% a rank (five
    levels), grown a little every level."""
    return 1 + _rb.num("cards.level_growth") * (lv.span(min(lv.POWER_MAX, int(level))) - 1)


def budget(cost: int, level: int = 1, tier: int = 0) -> float:
    """The value a card of this cost may carry."""
    base = BUDGET[max(0, min(3, int(cost)))]
    return base * power(level) * (1 + SPEND_BONUS * max(0, int(tier)))


def _avg(expr: str) -> float:
    from app.rules.items import average

    return average(expr)


def _effect_value(e: dict[str, Any], target: str, level: int) -> tuple[float, float]:
    """(value, damage) of one effect, before its condition."""
    do = e["do"]
    if do == "damage":
        amount = _avg(e["dice"]) if e.get("dice") else float(e.get("amount", 0))
        amount = (amount + _bl.scale_value(e, level)) * int(e.get("hits", 1))
        return amount * (_rb.num("cards.area_factor") if target in ("row", "all_foes") else 1.0), amount
    if do in ("guard", "ward", "heal"):
        amount = (float(e.get("amount", 0)) + _bl.scale_value(e, level)) * PRICE[do]
        return amount * (_rb.num("cards.allies_factor") if target == "all_allies" else 1.0), 0.0
    if do == "status":
        each = float(e.get("price") or STATUS_PRICE.get(e["status"], 2.0)) * int(e.get("stacks", 1))
        on_foes = target in ("row", "all_foes")
        return each * (_rb.num("cards.area_factor") if on_foes else 1.0), 0.0
    if do == "might":
        return float(e.get("amount", 0)) * PRICE["might"], 0.0
    if do == "cleanse":
        return PRICE["cleanse"], 0.0
    if do in ("draw", "action"):
        return int(e.get("n", 1)) * PRICE[do] * power(level), 0.0
    if do in _bl.NEW_EFFECTS:
        v = _bl.new_effect_value(e, level, value)
        if do in _bl.ON_FOE and target in ("row", "all_foes"):
            v *= _rb.num("cards.area_factor")
        return v, 0.0
    from app.play.cards import gimmicks as _gm

    g = _gm.EFFECTS.get(do)
    if g:
        v = g.price(e, level)
        if g.on_foe and target in ("row", "all_foes"):
            v *= _rb.num("cards.area_factor")
        return v, (v if do in _gm.DAMAGE_LIKE else 0.0)
    return 0.0, 0.0


def value(card: dict[str, Any], level: int = 1) -> float:
    """What a card is worth on the curve (its effects, keywords and reach), less any value
    its source pays for (``paid``: heavier armor buys sturdier Brace cards).

    Effects behind a condition (``if``) count for the share of the time it holds; an X-cost
    card is priced for X = 1 (it scales with the Actions spent on it)."""
    target = card.get("target", "foe")
    total = 0.0
    damage = 0.0
    for e in card.get("effects", []):
        v, d = _effect_value(e, target, level)
        share = _bl.condition_share(e)
        total += v * share
        damage += d * share
    kws = card.get("keywords", [])
    total += sum(KEYWORD_PRICE.get(k, 0.0) for k in kws)
    if "followup" in kws:
        total += FOLLOWUP_PRICE * damage
    total += _bl.card_extras_value(card, level, total, damage, value)
    if card.get("gimmick"):
        from app.play.cards import gimmicks as _gm

        g = _gm.get(card["gimmick"])
        if g:
            total += g.card_value(card, level)
    if "fade" in kws:
        total *= FADE_DISCOUNT
    if "volatile" in kws:
        total *= _bl.VOLATILE_DISCOUNT
    return round(total - float(card.get("paid", 0)), 2)


def check(card: dict[str, Any], level: int = 1) -> list[str]:
    """Problems that keep a card off the curve, in words. Empty when it's fine."""
    problems = []
    if card.get("type") not in CARD_TYPES:
        problems.append(f"unknown card type {card.get('type')!r}")
    if card.get("target") not in TARGETS:
        problems.append(f"unknown target {card.get('target')!r}")
    if card.get("type") == "junk":
        return problems
    cost = 1 if card.get("x") else int(card.get("cost", 1))
    if not 0 <= cost <= 3:
        problems.append("cost must be 0 to 3")
        return problems
    tier = int(card.get("tier", 0)) if card.get("spend") else 0
    room = budget(cost, level, tier)
    hi = lo = 1.0
    if card.get("gimmick") and str(card.get("key", "")).startswith(f"{card['gimmick']}."):
        # a gimmick's own recipes sit on its tuned curve (recipes.GIMMICK_TUNE); cards with
        # fixed numbers stay on the plain one, so either is fine
        from app.play.cards import recipes as rcp

        t = rcp.tune(str(card["gimmick"]), level)
        hi, lo = max(1.0, t), min(1.0, t)
    most = room * hi * (1 + TOLERANCE) + ROUNDING
    least = room * lo * (1 - TOLERANCE) - ROUNDING if cost else 0.0
    if card.get("upgraded"):
        most *= UPGRADE_ROOM
    rarity = card.get("rarity")
    if rarity in RARITY_ORDER:  # rarer gear: ~10% a step, plus its extra keywords or effects
        most = most * rarity_factor(card) + AFFIX_ROOM * affix_count(card)
    v = value(card, level)
    if v > most:
        problems.append(f"too strong for its cost: worth {v:.1f}, at most {most:.1f}")
    elif v < least:
        problems.append(f"too weak for its cost: worth {v:.1f}, at least {least:.1f}")
    for e in card.get("effects", []):
        if (
            e["do"] == "status"
            and e["status"] == "stunned"
            and int(card.get("tier", 0)) < 2
        ):
            problems.append("stunning needs tier 2 or more")
    problems += _bl.problems(card)
    gains = sum(
        int(e.get("n", 1)) for e in card.get("effects", []) if e["do"] == "action"
    )
    if gains and "fade" not in card.get("keywords", []):
        problems.append("a card that gains Action must Fade")
    return problems


# ---- building cards ----------------------------------------------------------------


def card(
    key: str,
    name: str,
    type_: str,
    cost: int,
    target: str,
    effects: list[dict[str, Any]],
    keywords: list[str] | None = None,
    *,
    flavour: str = "",
    tier: int = 0,
    spend: dict[str, Any] | None = None,
    fallback: list[dict[str, Any]] | None = None,
    source: str = "",
) -> dict[str, Any]:
    return {
        "uid": uuid.uuid4().hex[:8],
        "key": key,
        "name": name,
        "flavour": flavour,
        "type": type_,
        "cost": cost,
        "target": target,
        "effects": effects,
        "keywords": list(keywords or []),
        "tier": tier,
        "spend": spend,
        "fallback": fallback,
        "source": source,
        "upgraded": False,
        "paid": 0,
    }


def _amount(budget_value: float, price: float = 1.0) -> int:
    return max(1, round(budget_value / price))


def copy_card(c: dict[str, Any]) -> dict[str, Any]:
    """A fresh copy with its own uid (two copies of a card in one deck)."""
    import copy as _copy

    out = _copy.deepcopy(c)
    out["uid"] = uuid.uuid4().hex[:8]
    return out


def upgrade(c: dict[str, Any]) -> dict[str, Any]:
    """The + version: every number about 25% higher (at least 1). Marked so it isn't upgraded twice."""
    if c.get("upgraded") or c.get("type") == "junk":
        return c
    out = copy_card(c)
    for e in out["effects"] + (out.get("fallback") or []):
        for k in ("amount",):
            if k in e:
                e[k] = max(e[k] + 1, round(e[k] * 1.25))
        if e["do"] == "status" and e["status"] not in ("prone", "stunned"):
            e["stacks"] = int(e.get("stacks", 1)) + 1
    out["name"] = out["name"] + "+"
    out["upgraded"] = True
    return out


DEFENSIVE = ("guard", "ward", "heal")


def scale_defense(c: dict[str, Any], factor: float) -> dict[str, Any]:
    """Guard, Ward and healing measured against this hero's own HP.

    Card values above are in level units (they grow like foes' HP). Protection has to keep
    pace with foes' blows instead, and those grow with the party's HP: ``factor`` is the
    hero's HP over what the curve assumes at their level.
    """
    if abs(factor - 1) < 0.01:
        return c
    for e in c["effects"] + (c.get("fallback") or []):
        if e["do"] in DEFENSIVE:
            e["amount"] = max(1, round(e["amount"] * factor))
    return c


# Weapons: the shape of the cards a weapon gives, by base type.
#   (verb, cost, copies, keywords, hits)
WEAPON_SHAPES: dict[str, list[tuple[str, int, int, list[str], int]]] = {
    "light": [("Stab", 0, 2, [], 1), ("Slash", 1, 2, [], 1)],
    "versatile": [("Strike", 1, 4, [], 1)],
    "heavy": [("Heavy Blow", 2, 2, [], 1), ("Strike", 1, 1, [], 1)],
    "reach": [("Thrust", 1, 4, ["reach"], 1)],
    "ranged": [("Shot", 1, 4, ["reach"], 1)],
    "thrown": [("Throw", 1, 1, ["reach"], 1), ("Stab", 0, 2, [], 1)],
}
WEAPON_KIND = {
    "dagger": "light", "shortsword": "light", "rapier": "versatile", "longsword": "versatile",
    "mace": "versatile", "warhammer": "versatile", "quarterstaff": "versatile",
    "spear": "reach", "greataxe": "heavy", "greatsword": "heavy",
    "shortbow": "ranged", "longbow": "ranged", "crossbow": "ranged",
}  # fmt: skip


# ---- rarity ---------------------------------------------------------------------------

RARITY_STEP = 0.10  # each rarity step adds about 10% to a gear card's numbers
RARITY_ORDER = ("common", "uncommon", "rare", "epic", "legendary", "unique")
AFFIX_ROOM = 6.5  # the most one affix may add to a card's value (two Frightened, say)
ATTACK_AFFIXES = ("burning", "poisoned", "reach", "frightened")
GUARD_AFFIXES = ("ward", "keep", "might")


def rarity_rank(item: dict[str, Any] | None) -> int:
    r = (item or {}).get("rarity", "common")
    return RARITY_ORDER.index(r) if r in RARITY_ORDER else 0


def rarity_factor(item: dict[str, Any] | None) -> float:
    """1.0 for common gear up to 1.5 for unique; Endgame gear (``power`` past level 100)
    grows as the foes there do."""
    base = 1 + _rb.num("rarity.step") * rarity_rank(item)
    above = int((item or {}).get("power") or 0)
    return base * (power(above) / power(lv.MAX_LEVEL) if above > lv.MAX_LEVEL else 1.0)


def _pick(item: dict[str, Any], options: tuple[str, ...], n: int) -> list[str]:
    """``n`` different options picked by the item's id, so the same item always gets the same."""
    import hashlib

    seed = int(hashlib.sha1(str(item.get("id") or item.get("name") or "").encode()).hexdigest(), 16)
    out: list[str] = []
    order = list(options)
    while order and len(out) < n:
        out.append(order.pop(seed % len(order)))
        seed //= 7
    return out


def affix_count(item: dict[str, Any] | None) -> int:
    """Extra keywords or effects a gear card carries: one from rare, two from legendary."""
    rank = rarity_rank(item)
    return 0 if rank < 2 else (1 if rank < 4 else 2)


def with_affixes(c: dict[str, Any], item: dict[str, Any] | None) -> dict[str, Any]:
    """Add the item's rarity affixes to one of its cards (epic and up get bigger ones)."""
    if not item:
        return c
    c["rarity"] = item.get("rarity", "common")
    n = affix_count(item)
    if not n:
        return c
    strong = rarity_rank(item) >= 3
    guard = c["target"] in ("self", "ally", "all_allies")  # helpful cards get helpful extras
    for a in _pick(item, GUARD_AFFIXES if guard else ATTACK_AFFIXES, n):
        if a in KEYWORDS:
            if a not in c["keywords"]:
                c["keywords"].append(a)
                continue
            a = "burning"
        if a == "ward":
            g = next((e["amount"] for e in c["effects"] if e["do"] == "guard"), 3)
            c["effects"].append({"do": "ward", "amount": max(1, g // (3 if strong else 4))})
        elif a == "might":
            c["effects"].append({"do": "might", "amount": 1})
        else:
            c["effects"].append({"do": "status", "status": a, "stacks": 2 if strong else 1})
    return c


def weapon_cards(
    weapon: dict[str, Any] | None, level: int = 1, mod: int = 0, offhand: bool = False
) -> list[dict[str, Any]]:
    """The attack cards an equipped weapon gives (bare hands give 'Punch'). A light weapon
    in the off hand gives three: two Stabs and a Slash."""
    if not weapon:
        return [
            card(
                "punch",
                "Punch",
                "attack",
                1,
                "foe",
                [{"do": "damage", "amount": _amount(budget(1, level)) + mod - 1}],
            )
            for _ in range(4)
        ]
    kind = WEAPON_KIND.get(weapon.get("base", ""), "versatile")
    shapes = WEAPON_SHAPES[kind]
    prefix, where = "weapon", ""
    if offhand:
        shapes = [("Stab", 0, 2, [], 1), ("Slash", 1, 1, [], 1)]
        prefix, where = "offhand", "Off-hand "
    f = rarity_factor(weapon)
    out = []
    for verb, cost, copies, kws, hits in shapes:
        b = budget(cost, level) * f - sum(KEYWORD_PRICE.get(k, 0) for k in kws)
        dmg = _amount(b / hits) + (mod if cost else mod // 2)
        c = card(
            f"{prefix}:{kind}:{verb.lower().replace(' ', '-')}",
            f"{weapon['name']}: {where}{verb}",
            "attack",
            cost,
            "foe",
            [{"do": "damage", "amount": max(1, dmg), "hits": hits}]
            if hits > 1
            else [{"do": "damage", "amount": max(1, dmg)}],
            kws,
            source=weapon.get("id", ""),
        )
        c = with_affixes(c, weapon)
        out.extend([c] + [copy_card(c) for _ in range(copies - 1)])
    return out


ARMOR_GUARD = {"none": 0, "light": 0, "medium": 1, "heavy": 2}  # paid for by the armor


def guard_cards(
    armor: dict[str, Any] | None,
    shield: dict[str, Any] | None = None,
    level: int = 1,
    mod: int = 0,
) -> list[dict[str, Any]]:
    """Four Guard cards from armor (better armor, more Guard), plus Shield Bash with a shield."""
    training = (armor or {}).get("training", "none")
    name = armor["name"] if armor else "Dodge"
    amount = (
        _amount(budget(1, level) * rarity_factor(armor), PRICE["guard"])
        + ARMOR_GUARD.get(training, 0)
        + (1 if mod >= 3 else 0)
    )
    base = card(
        "guard:armor",
        f"{name}: Brace" if armor else "Dodge",
        "guard",
        1,
        "self",
        [{"do": "guard", "amount": amount}],
        source=(armor or {}).get("id", ""),
    )
    base["paid"] = (ARMOR_GUARD.get(training, 0) + (1 if mod >= 3 else 0)) * PRICE[
        "guard"
    ]
    base = with_affixes(base, armor)
    out = [base] + [copy_card(base) for _ in range(3)]
    if shield:
        b = budget(1, level) * rarity_factor(shield)
        bash = card(
            "guard:shield-bash",
            f"{shield['name']}: Bash",
            "guard",
            1,
            "foe",
            [
                {"do": "guard", "amount": _amount(b * 0.6, PRICE["guard"])},
                {"do": "damage", "amount": _amount(b * 0.4)},
            ],
            source=shield.get("id", ""),
        )
        bash = with_affixes(bash, shield)
        out.extend([bash, copy_card(bash)])  # an off-hand gives two or three cards
    return out


def role_card(role: str, level: int = 1) -> dict[str, Any]:
    """The one basic card every class of a role starts with."""
    b = budget(1, level)
    if role == "caster":
        return card(
            "role:focus", "Focus", "gambit", 1, "self", [{"do": "draw", "n": 2}]
        )
    if role == "skirmisher":
        return card(
            "role:feint",
            "Feint",
            "technique",
            1,
            "foe",
            [
                {
                    "do": "damage",
                    "amount": _amount(
                        b - KEYWORD_PRICE["setup"] - PRICE["draw"] * power(level)
                    ),
                },
                {"do": "draw", "n": 1},
            ],
            ["setup"],
        )
    if role == "support":
        return card(
            "role:rally",
            "Rally",
            "spell",
            1,
            "all_allies",
            [{"do": "guard", "amount": _amount(b / _rb.num("cards.allies_factor"), PRICE["guard"])}],
        )
    if role == "hybrid":
        return card(
            "role:channel",
            "Channel",
            "gambit",
            0,
            "self",
            [{"do": "action", "n": 1}],
            ["fade"],
        )
    return card(
        "role:catch-breath",
        "Catch Your Breath",
        "technique",
        1,
        "self",
        [{"do": "heal", "amount": _amount(b / FADE_DISCOUNT, PRICE["heal"])}],
        ["fade"],
    )


# Abilities (rules/abilities.py) become cards: effect template + tier -> card.
SPELL_TYPE = {
    "attack": "spell",
    "blast": "spell",
    "heal": "spell",
    "shield": "spell",
    "strike": "technique",
}
CONDITION_SHARE = 0.35
STATUS_STACKS = {
    "poisoned": 3,
    "burning": 3,
    "frightened": 2,
    "blinded": 2,
    "restrained": 1,
    "prone": 1,
    "stunned": 1,
}


def ability_cost(tier: int) -> int:
    """Tier 0-2 abilities cost 1 Action, 3-4 cost 2, tier 5 costs 3."""
    return 1 if tier <= 2 else (2 if tier <= 4 else 3)


def _ability_effects(
    effect: str,
    tier: int,
    area: bool,
    condition: str | None,
    level: int,
    cost: int,
    mod: int,
    spend: bool,
) -> tuple[str, list[dict[str, Any]], list[str]]:
    b = budget(cost, level, tier if spend else 0)
    kws: list[str] = []
    effects: list[dict[str, Any]] = []
    if effect in ("attack", "blast", "strike"):
        target = "row" if (area and effect == "blast") else "foe"
        if effect in ("attack", "blast"):
            kws.append("reach")
            b -= KEYWORD_PRICE["reach"]
        factor = _rb.num("cards.area_factor") if target == "row" else 1.0
        if condition:
            # A condition takes at most a third of the card's value; damage keeps the rest.
            price = STATUS_PRICE.get(condition, 2.0) * factor
            stacks = max(
                1,
                min(STATUS_STACKS.get(condition, 1), int(b * CONDITION_SHARE / price)),
            )
            effects.append({"do": "status", "status": condition, "stacks": stacks})
            b -= price * stacks
        effects.insert(0, {"do": "damage", "amount": max(1, _amount(b / factor) + mod)})
        return target, effects, kws
    if effect == "heal":
        target = "all_allies" if area else "ally"
        factor = _rb.num("cards.allies_factor") if area else 1.0
        return (
            target,
            [{"do": "heal", "amount": _amount(b / factor, PRICE["heal"])}],
            kws,
        )
    if effect == "shield":
        target = "all_allies" if area else "ally"
        factor = _rb.num("cards.allies_factor") if area else 1.0
        return (
            target,
            [{"do": "ward", "amount": _amount(b / factor, PRICE["ward"])}],
            kws,
        )
    raise ValueError(f"{effect!r} abilities are not cards")


def ability_card(
    power_: dict[str, Any],
    level: int = 1,
    spends: bool = True,
    mod: int = 0,
) -> dict[str, Any] | None:
    """One class ability as a card. Utility abilities stay out of combat (None).

    ``power_`` is an ability from a class progression: name, effect, tier, area, condition,
    description, kind (spell or technique). Tier 1+ abilities also spend what they cost
    today (``spends``); with ``spends`` False they play at their tier 0 strength.
    """
    effect = power_.get("effect")
    if effect not in SPELL_TYPE:
        return None
    if power_.get("design"):
        return _designed(power_, level, spends, mod)
    tier = int(power_.get("tier", 0))
    spends = spends and tier >= 1
    cost = ability_cost(tier)
    area = bool(power_.get("area"))
    condition = power_.get("condition")
    if condition == "stunned" and tier < 2:
        condition = "frightened"
    target, effects, kws = _ability_effects(
        effect, tier, area, condition, level, cost, mod, spends
    )
    fallback = None
    if spends:
        _, fallback, _ = _ability_effects(
            effect,
            0,
            area,
            None if condition == "stunned" else condition,
            level,
            cost,
            mod,
            False,
        )
    return card(
        f"ability:{power_.get('id') or power_['name']}",
        power_["name"],
        SPELL_TYPE[effect],
        cost,
        target,
        effects,
        kws,
        flavour=power_.get("description", ""),
        tier=tier,
        spend={
            "kind": power_.get("kind") or SPELL_TYPE[effect],
            "tier": tier,
            "id": power_.get("id") or power_["name"],
        }
        if spends
        else None,
        fallback=fallback,
        source="class",
    )


def _designed(power_: dict[str, Any], level: int, spends: bool, mod: int) -> dict[str, Any]:
    """A free rein ability card (app/characters/fr_cards.py): the model's design, its
    numbers grown from the level it was designed at as the game's own cards grow. Without
    spending, it plays as the game's own tier 0 version."""
    d = power_["design"]
    grow = power(level) / power(int(d.get("level", 1)))
    tier = int(power_.get("tier", 0))
    effects = []
    for e in d["effects"]:
        e = dict(e)
        if e["do"] in ("damage", "guard", "ward", "heal"):
            e["amount"] = max(1, round(int(e.get("amount") or 1) * grow)) + (mod if e["do"] == "damage" else 0)
        effects.append({k: v for k, v in e.items() if k in _EFFECT_KEYS[e["do"]]})
    spends = spends and tier >= 1
    fallback = None
    if spends:
        plain = {k: v for k, v in power_.items() if k != "design"}
        base = ability_card(plain, level, False, mod)
        fallback = base["effects"] if base else None
    return card(
        f"ability:{power_.get('id') or power_['name']}", power_["name"], SPELL_TYPE[power_["effect"]], int(d["cost"]),
        d["target"], effects, list(d.get("keywords") or []), flavour=power_.get("description", ""), tier=tier,
        spend={"kind": power_.get("kind") or SPELL_TYPE[power_["effect"]], "tier": tier, "id": power_.get("id") or power_["name"]}
        if spends else None,
        fallback=fallback, source="class",
    )  # fmt: skip


_EFFECT_KEYS = {
    "damage": ("do", "amount", "hits"), "guard": ("do", "amount"), "ward": ("do", "amount"), "heal": ("do", "amount"),
    "status": ("do", "status", "stacks"), "might": ("do", "amount"), "draw": ("do", "n"), "action": ("do", "n"),
    "cleanse": ("do", "tag"),
}  # fmt: skip


def junk(key: str, level: int = 1) -> dict[str, Any]:
    """Cards foes (or a dark bargain) force into a hero's deck for one fight (blocks.JUNK)."""
    return _bl.junk(key, level)


def starter_deck(
    role: str,
    weapon: dict[str, Any] | None = None,
    armor: dict[str, Any] | None = None,
    shield: dict[str, Any] | None = None,
    abilities: list[dict[str, Any]] | None = None,
    level: int = 1,
    mod: int = 0,
    offhand: dict[str, Any] | None = None,
    trinkets: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """A hero's deck from what they carry and know: weapon (and off-hand weapon), armor and
    shield, cape, ring and amulet, role card, class abilities. At-will (tier 0) abilities
    come as two copies."""
    from app.play.cards import gear

    deck = (
        weapon_cards(weapon, level, mod)
        + (weapon_cards(offhand, level, mod, offhand=True) if offhand else [])
        + guard_cards(armor, shield, level, mod)
        + [c for t in trinkets or [] for c in gear.trinket_cards(t, level)]
        + [role_card(role, level)]
    )
    for p in abilities or []:
        c = ability_card(p, level, True, mod)
        if not c:
            continue
        deck.append(c)
        if int(p.get("tier", 0)) == 0:
            deck.append(copy_card(c))
    return deck


KEYWORD_NAMES = {
    "reach": "Reach", "fade": "Fade", "keep": "Keep", "opening": "Opening", "setup": "Set-up",
    "followup": "Follow-up", "risky": "Risky", "taunt": "Taunt", **_bl.KEYWORD_NAMES,
}  # fmt: skip
STATUS_WORDS = {
    "poisoned": "Poison",
    "burning": "Burning",
    "frightened": "Frightened",
    "blinded": "Blinded",
    "prone": "Prone",
    "restrained": "Restrained",
    "stunned": "Stunned",
    "reckoning": "Reckoning",
}
TARGET_WORDS = {
    "row": " to every foe in a row",
    "all_foes": " to every foe",
    "all_allies": " to every ally",
    "ally": " to an ally",
}


def _effect_text(e: dict[str, Any], target: str) -> str:
    """One effect in words, with its condition ('If the foe has Poison, ...') and scaling."""
    text = _plain_effect_text(e, target)
    if text and e.get("scale") and e["do"] in ("damage", "guard", "ward", "heal"):
        text = text[:-1] + _bl.scale_text(e) + "."
    cond = _bl.condition_text(e)
    if text and cond:
        text = f"{cond}: {text[0].lower()}{text[1:]}"
    return text


def _plain_effect_text(e: dict[str, Any], target: str) -> str:
    do = e["do"]
    if do in _bl.NEW_EFFECTS or do == "action_loss":
        return _bl.new_effect_text(e, target, _effect_text)
    from app.play.cards import gimmicks as _gm

    if do in _gm.EFFECTS:
        return _gm.EFFECTS[do].text(e)
    where = TARGET_WORDS.get(target, "")
    if do == "damage":
        n = e.get("dice") or e.get("amount", 0)
        hits = f" {e['hits']} times" if int(e.get("hits", 1)) > 1 else ""
        return f"Deal {n} damage{hits}{where}."
    if do == "guard":
        if target in ("ally", "all_allies"):
            return f"Give {e['amount']} Guard{where}."
        return f"Gain {e['amount']} Guard."
    if do == "ward":
        return f"Give {e['amount']} Ward{where}." if where else f"Gain {e['amount']} Ward."
    if do == "heal":
        return f"Heal {e['amount']} HP{where}." if where else f"Heal yourself {e['amount']} HP."
    if do == "status":
        name = e.get("label") or STATUS_WORDS.get(e["status"], e["status"].title())
        once = e["status"] in ("prone", "stunned") or (e.get("label") and int(e.get("stacks", 1)) == 1)
        stacks = "" if once else f" {e['stacks']}"
        return f"You become {name}{stacks}." if e.get("self") else f"Apply {name}{stacks}."
    if do == "might":
        return f"Gain Might {e['amount']}."
    if do == "cleanse":
        tag = e.get("tag", "debuff")
        return "Remove every harmful status." if tag == "debuff" else f"Remove every {tag} status."
    if do == "draw":
        n = int(e.get("n", 1))
        return f"Draw {n} card{'s' if n > 1 else ''}."
    if do == "action":
        n = int(e.get("n", 1))
        return f"Gain {n} Action{'s' if n > 1 else ''}."
    return ""


def card_text(c: dict[str, Any]) -> str:
    """A card's rules in words: 'Deal 9 damage. Apply Burning 2. Reach.'"""
    parts = []
    if c.get("x"):
        parts.append("Spends all your Actions (X); its numbers are multiplied by X.")
    if c.get("hp_cost"):
        parts.append(f"Costs {c['hp_cost']} HP to play.")
    if c.get("gimmick"):
        from app.play.cards import gimmicks as _gm

        g = _gm.get(c["gimmick"])
        if g:
            parts += g.card_text(c)
    parts += [t for t in (_effect_text(e, c.get("target", "foe")) for e in c.get("effects", [])) if t]
    parts += [t + ("" if t.endswith(".") else ".") for t in _bl.trigger_text(c, _effect_text)]
    if c.get("type") == "junk":
        t = _bl.junk_text(c)
        if t:
            parts.append(t)
    kws = [KEYWORD_NAMES[k] for k in c.get("keywords", []) if k in KEYWORD_NAMES]
    if kws:
        parts.append(". ".join(kws) + ".")
    sp = c.get("spend")
    if sp:
        what = "a limited use, back at camp" if int(sp["tier"]) >= 3 else f"{sp['tier']} Focus"
        weak = " ".join(_effect_text(e, c.get("target", "foe")) for e in c.get("fallback") or [])
        parts.append(f"Also spends {what}; with none left: {weak}".strip())
    return " ".join(parts)
