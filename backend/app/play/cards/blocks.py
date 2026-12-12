"""The mechanic library: the building blocks every card is made of, beyond the basics.

``catalog`` prices and words the game's first nine effects (damage, guard, ward, heal,
status, might, cleanse, draw, action) and eight keywords. This module adds the rest of the
kit, each block with a price on the same value curve and its rules text, so a recipe
(recipes.py), a class gimmick or a free rein design can mix them and still be checked:

effects     lose_hp, discard, create, retrieve, scry, cost_down, next_turn, detonate,
            multiply, spread, strip_guard, shove, replay, fade_junk, add_junk, keep_hand
modifiers   on any effect: ``if`` (a condition: it only happens when true) and, on damage,
            guard, ward or heal, ``scale`` (+per for each of something: your Guard, the
            foe's Poison, cards played this turn...)
triggers    ``card["on"]``: effects when the card is drawn, discarded by an effect, Faded,
            or still held at the end of your turn
keywords    echo, volatile, charge, recycle, sly, pierce, drain, unplayable
costs       ``card["x"]`` (spends every Action; numbers times X) and ``card["hp_cost"]``
junk        eight junk cards foes (and some dark bargains) put in a hero's deck
tokens      small cards other cards create (Spark, Bulwark, Mend, Insight)

Nothing here runs a fight: engine.py does, reading the same dicts.
"""

from __future__ import annotations

from typing import Any

# ---- keywords ---------------------------------------------------------------------------

KEYWORDS: dict[str, str] = {
    "echo": "After you play it, a copy at half strength comes back in your next hand, then Fades.",
    "volatile": "Fades if it's still in your hand at the end of your turn.",
    "charge": "Stays in your hand; each turn it waits there it deals 2 more damage this fight.",
    "recycle": "Goes on top of your deck instead of the discard pile.",
    "sly": "If another card makes you discard it, it plays itself for free.",
    "pierce": "Its damage ignores Guard.",
    "drain": "Heals you for half the HP its damage takes.",
    "unplayable": "Can't be played.",
}
KEYWORD_NAMES = {
    "echo": "Echo", "volatile": "Volatile", "charge": "Charge", "recycle": "Recycle", "sly": "Sly",
    "pierce": "Pierce", "drain": "Drain", "unplayable": "Unplayable",
}  # fmt: skip
KEYWORD_PRICE = {"recycle": 1.5, "sly": 1.0}
CHARGE_STEP = 2  # extra damage per turn held (grown with level by the engine)
CHARGE_PRICE = 2.5  # Keep plus the growth it expects
ECHO_SHARE = 0.25  # an Echo is worth this share of the card again (half strength, sometimes wasted)
VOLATILE_DISCOUNT = 0.85
PIERCE_SHARE = 0.3  # of the card's damage
DRAIN_SHARE = 0.45

# ---- conditions --------------------------------------------------------------------------

# How often each condition holds when the card is played: an effect behind it is worth
# that share of its full value.
CONDITIONS: dict[str, tuple[float, str]] = {
    "first": (0.55, "If it's the first card you play this turn"),
    "third": (0.45, "If you've played 2 or more cards this turn"),
    "foe_has": (0.5, "If the foe has {status}"),
    "wounded": (0.35, "If you're below half HP"),
    "hand_empty": (0.35, "If your hand is empty"),
    "foe_attacking": (0.65, "If the foe means to attack"),
    "foe_unguarded": (0.6, "If the foe has no Guard"),
    "guarded": (0.5, "If you have Guard"),
}

# ---- scaling ---------------------------------------------------------------------------

# "+per for each <of>": what each counts, the number the price expects, and whether that
# number grows with level (Guard does; stacks and cards don't).
SCALES: dict[str, tuple[str, float, bool]] = {
    "guard": ("point of your Guard", 5.0, True),
    "foe_status": ("{status} on the foe", 3.0, False),
    "played": ("card you've played this turn", 1.5, False),
    "hand": ("card in your hand", 3.5, False),
    "missing": ("tenth of your HP you're missing", 3.0, False),
    "faded": ("card Faded this fight", 1.2, False),
    "foes": ("foe standing", 2.0, False),
}

# ---- triggers ----------------------------------------------------------------------------

TRIGGERS: dict[str, tuple[float, str]] = {
    "draw": (0.9, "When you draw it"),
    "discard": (0.6, "When another card makes you discard it"),
    "fade": (0.85, "When it Fades"),
    "held": (0.5, "At the end of your turn, if it's in your hand"),
}

# ---- effect prices (in damage points at level 1) -------------------------------------------

PRICE = {
    "lose_hp": -0.9,  # per HP: a price you pay
    "discard": -1.0,  # per card, chosen at random
    "retrieve": 4.0,  # per card back from your discard pile (grows with level)
    "scry": 0.8,  # per card looked at
    "cost_down": 3.0,  # per Action off (grows with level)
    "strip_guard": 3.0,
    "shove": 2.5,
    "replay": 0.8,  # share of a 1-cost card's budget
    "fade_junk": 2.0,
    "keep_hand": 2.0,
    "add_junk": -2.0,  # per junk card added to your own deck
    "next_turn": 0.85,  # share of the delayed effects' value
    "create": {"hand": 0.9, "draw": 0.7, "discard": 0.55},  # share of the token's value
    "detonate": 0.8,  # share of per x expected stacks
    "multiply": 0.8,  # share of the added stacks' price
    "spread": 0.7,  # share of the stacks' price on each other foe (expects ~1.5)
}
EXPECTED_STACKS = 3.0
EXPECTED_OTHERS = 1.5

NEW_EFFECTS = (
    "lose_hp", "discard", "create", "retrieve", "scry", "cost_down", "next_turn", "detonate",
    "multiply", "spread", "strip_guard", "shove", "replay", "fade_junk", "add_junk", "keep_hand",
)  # fmt: skip
EFFECT_KEYS = {
    "lose_hp": ("do", "amount"), "discard": ("do", "n"), "create": ("do", "card", "n", "to"),
    "retrieve": ("do", "n"), "scry": ("do", "n"), "cost_down": ("do", "n"), "next_turn": ("do", "effects"),
    "detonate": ("do", "status", "per"), "multiply": ("do", "status", "times"), "spread": ("do", "status"),
    "strip_guard": ("do",), "shove": ("do",), "replay": ("do",), "fade_junk": ("do",),
    "add_junk": ("do", "card", "n"), "keep_hand": ("do",),
}  # fmt: skip
SELF_ONLY = ("lose_hp", "discard", "create", "retrieve", "scry", "cost_down", "next_turn", "replay",
             "fade_junk", "add_junk", "keep_hand")  # fmt: skip
ON_FOE = ("detonate", "multiply", "spread", "strip_guard", "shove")


def _power(level: int) -> float:
    from app.play.cards.catalog import power

    return power(level)


def _status_price(name: str) -> float:
    from app.play.cards.catalog import STATUS_PRICE

    return float(STATUS_PRICE.get(name, 2.0))


def condition_share(e: dict[str, Any]) -> float:
    c = e.get("if")
    return CONDITIONS[c][0] if c in CONDITIONS else 1.0


def scale_value(e: dict[str, Any], level: int) -> float:
    """What an effect's ``scale`` adds, in the effect's own units (damage, Guard...)."""
    s = e.get("scale")
    if not s:
        return 0.0
    if s.get("of") not in SCALES:
        from app.play.cards import gimmicks

        g = gimmicks.SCALES.get(s.get("of", ""))
        return float(s.get("per", 1)) * g[1] if g else 0.0
    _, expect, grows = SCALES[s["of"]]
    return float(s.get("per", 1)) * expect * (_power(level) if grows else 1.0)


def new_effect_value(e: dict[str, Any], level: int, value_of_card) -> float:
    """The price of one of this module's effects (before its condition)."""
    do = e["do"]
    p = _power(level)
    if do == "lose_hp":
        return PRICE["lose_hp"] * int(e.get("amount", 0))
    if do == "discard":
        return PRICE["discard"] * int(e.get("n", 1)) * p
    if do == "retrieve":
        return PRICE["retrieve"] * int(e.get("n", 1)) * p
    if do == "scry":
        return PRICE["scry"] * int(e.get("n", 1))
    if do == "cost_down":
        return PRICE["cost_down"] * int(e.get("n", 1)) * p
    if do in ("strip_guard", "shove", "fade_junk", "keep_hand"):
        return PRICE[do] * (p if do == "strip_guard" else 1.0)
    if do == "replay":
        from app.play.cards.catalog import budget

        return PRICE["replay"] * budget(1, level)
    if do == "add_junk":
        return PRICE["add_junk"] * int(e.get("n", 1)) * p
    if do == "next_turn":
        inner = {"uid": "", "type": "gambit", "target": "self", "effects": e.get("effects") or [], "keywords": []}
        return PRICE["next_turn"] * value_of_card(inner, level)
    if do == "create":
        tok = token(e.get("card", "spark"), level)
        share = PRICE["create"].get(e.get("to", "hand"), 0.55)
        return share * value_of_card(tok, level) * int(e.get("n", 1))
    if do == "detonate":
        return PRICE["detonate"] * float(e.get("per", 1)) * EXPECTED_STACKS * p
    if do == "multiply":
        return PRICE["multiply"] * _status_price(e.get("status", "")) * EXPECTED_STACKS * (int(e.get("times", 2)) - 1)
    if do == "spread":
        return PRICE["spread"] * _status_price(e.get("status", "")) * EXPECTED_STACKS * EXPECTED_OTHERS
    return 0.0


def card_extras_value(card: dict[str, Any], level: int, base: float, damage: float, value_of_card) -> float:
    """What a card's triggers, new keywords and HP cost add on top of its effects' value
    (``base``; ``damage`` is the share of it that is damage)."""
    total = 0.0
    kws = card.get("keywords", [])
    for when, effects in (card.get("on") or {}).items():
        if when in TRIGGERS and effects:
            inner = {"uid": "", "type": "gambit", "target": "self", "effects": effects, "keywords": []}
            total += TRIGGERS[when][0] * value_of_card(inner, level)
    total += sum(KEYWORD_PRICE.get(k, 0.0) for k in kws)
    if "charge" in kws:
        total += CHARGE_PRICE * _power(level)
    if "pierce" in kws:
        total += PIERCE_SHARE * damage
    if "drain" in kws:
        total += DRAIN_SHARE * damage
    if "echo" in kws:
        total += ECHO_SHARE * base
    total += PRICE["lose_hp"] * int(card.get("hp_cost", 0))
    return total


# ---- checks ------------------------------------------------------------------------------

MAX_HP_COST = 12  # at level 1; grows with level
MAX_SCRY = 5
MAX_CREATE = 3


def problems(card: dict[str, Any], level: int = 1) -> list[str]:
    """What's wrong with a card's use of the library's blocks, in words (empty when fine)."""
    out: list[str] = []
    kws = card.get("keywords", [])
    if "unplayable" in kws and card.get("type") != "junk":
        out.append("only junk can be Unplayable")
    if card.get("x") and int(card.get("cost", 0)) != 0:
        out.append("an X-cost card has cost 0 (it spends every Action)")
    if int(card.get("hp_cost", 0)) < 0:
        out.append("an HP cost can't be negative")
    if "charge" in kws and "keep" in kws:
        out.append("Charge already keeps the card")

    def walk(effects: list[dict[str, Any]], where: str) -> None:
        for e in effects or []:
            do = e.get("do")
            if e.get("if") and e["if"] not in CONDITIONS:
                out.append(f"unknown condition {e['if']!r}")
            from app.play.cards import gimmicks

            known = SCALES.keys() | gimmicks.SCALES.keys()
            if e.get("scale") and (e["scale"].get("of") not in known or do not in ("damage", "guard", "ward", "heal", "lose_hp")):
                out.append(f"{do} can't scale with {e['scale'].get('of')!r}")
            if do == "create":
                if e.get("card") not in TOKENS:
                    out.append(f"unknown token {e.get('card')!r}")
                if not 1 <= _n(e) <= MAX_CREATE:
                    out.append(f"creates 1 to {MAX_CREATE} cards")
                if e.get("to", "hand") not in PRICE["create"]:
                    out.append("creates into hand, draw or discard")
            elif do == "add_junk" and e.get("card") not in JUNK:
                out.append(f"unknown junk {e.get('card')!r}")
            elif do == "scry" and not 1 <= _n(e) <= MAX_SCRY:
                out.append(f"looks at 1 to {MAX_SCRY} cards")
            elif do == "next_turn":
                if where != "card":
                    out.append("next turn effects can't nest")
                bad = [x["do"] for x in e.get("effects") or [] if x["do"] not in ("guard", "ward", "heal", "draw", "action", "might", "create")]
                if bad:
                    out.append(f"next turn can't {', '.join(bad)}")
                walk(e.get("effects") or [], "next")
            elif do == "multiply" and not 2 <= int(e.get("times", 2)) <= 3:
                out.append("multiplies by 2 or 3")
            elif do == "action" and where not in ("card", "next"):
                out.append("only a played card gains Actions")
    walk(card.get("effects", []), "card")
    for when, effects in (card.get("on") or {}).items():
        if when not in TRIGGERS:
            out.append(f"unknown trigger {when!r}")
        walk(effects, when)
    return out


# ---- words -------------------------------------------------------------------------------


def _n(e: dict[str, Any], key: str = "n") -> int:
    return int(e.get(key, 1))


def _cards(n: int) -> str:
    return f"{n} card{'s' if n != 1 else ''}"


def status_word(name: str) -> str:
    from app.play.cards.catalog import STATUS_WORDS

    return STATUS_WORDS.get(name, name.replace("_", " ").title())


def new_effect_text(e: dict[str, Any], target: str, effect_text) -> str:
    do = e["do"]
    if do == "lose_hp":
        return f"Lose {e['amount']} HP."
    if do == "discard":
        return f"Discard {_cards(_n(e))} at random."
    if do == "create":
        tok = TOKENS.get(e.get("card", "spark"), {}).get("name", e.get("card", "a card"))
        where = {"hand": "your hand", "draw": "your deck", "discard": "your discard pile"}[e.get("to", "hand")]
        n = _n(e)
        return f"Add {'a' if n == 1 else n} {tok}{'' if n == 1 else 's'} to {where}."
    if do == "retrieve":
        return f"Take {'your best card' if _n(e) == 1 else f'your {_n(e)} best cards'} from your discard pile into your hand."
    if do == "scry":
        return f"Look at the top {_cards(_n(e))} of your deck; discard any junk among them."
    if do == "cost_down":
        return f"A random card in your hand costs {_n(e)} less this turn."
    if do == "next_turn":
        inner = " ".join(effect_text(x, "self") for x in e.get("effects") or [])
        return f"Next turn: {inner[0].lower() + inner[1:] if inner else ''}".strip()
    if do == "detonate":
        s = status_word(e.get("status", ""))
        return f"Remove all {s} from the foe: deal {e.get('per', 1)} damage per stack, ignoring Guard."
    if do == "multiply":
        times = int(e.get("times", 2))
        return f"{'Double' if times == 2 else 'Triple' if times == 3 else f'Multiply by {times}'} the foe's {status_word(e.get('status', ''))}."
    if do == "spread":
        return f"Every other foe gets as much {status_word(e.get('status', ''))} as this one has."
    if do == "strip_guard":
        return "Remove all the foe's Guard."
    if do == "shove":
        return "Move the foe to the other row."
    if do == "replay":
        return "Add a copy of the last card you played this turn to your hand. It costs 0 and Fades."
    if do == "fade_junk":
        return "Fade every junk card in your hand."
    if do == "add_junk":
        tok = JUNK.get(e.get("card", "wound"), {}).get("name", "junk")
        return f"Add {_n(e)} {tok} to your discard pile."
    if do == "keep_hand":
        return "Keep your whole hand this turn."
    if do == "action_loss":
        return f"Lose {_n(e)} Action{'s' if _n(e) != 1 else ''}."
    return ""


def condition_text(e: dict[str, Any]) -> str:
    c = e.get("if")
    if c not in CONDITIONS:
        return ""
    return CONDITIONS[c][1].format(status=status_word(e.get("if_status", "")))


def scale_text(e: dict[str, Any]) -> str:
    s = e.get("scale")
    if not s:
        return ""
    if s.get("of") in SCALES:
        what = SCALES[s["of"]][0].format(status=status_word(s.get("status", "")))
    else:
        from app.play.cards import gimmicks

        g = gimmicks.SCALES.get(s.get("of", ""))
        if not g:
            return ""
        what = g[0]
    return f", +{s.get('per', 1)} for each {what}"


def trigger_text(card: dict[str, Any], effect_text) -> list[str]:
    out = []
    for when, effects in (card.get("on") or {}).items():
        if when in TRIGGERS and effects:
            inner = " ".join(effect_text(x, "self") for x in effects)
            out.append(f"{TRIGGERS[when][1]}: {inner[0].lower() + inner[1:] if inner else ''}")
    return out


# ---- tokens and junk ------------------------------------------------------------------------

# Small cards other cards create. Numbers are worked out at the level they're made.
TOKENS: dict[str, dict[str, Any]] = {
    "spark": {"name": "Spark", "type": "attack", "target": "foe", "do": "damage"},
    "bulwark": {"name": "Bulwark", "type": "guard", "target": "self", "do": "guard"},
    "mend": {"name": "Mend", "type": "spell", "target": "ally", "do": "heal"},
    "insight": {"name": "Insight", "type": "gambit", "target": "self", "do": "draw"},
    "blade": {"name": "Blade", "type": "attack", "target": "foe", "do": "damage"},  # the Blades gimmick
    "maul": {"name": "Maul", "type": "attack", "target": "foe", "do": "damage"},  # Wild Form
}


def token(key: str, level: int = 1) -> dict[str, Any]:
    """A 0-cost card that Fades, sized for this level."""
    from app.play.cards import catalog as cat

    t = TOKENS.get(key) or TOKENS["spark"]
    b = cat.budget(0, level) / cat.FADE_DISCOUNT
    if t["do"] == "draw":
        effects = [{"do": "draw", "n": 1}]
    else:
        price = cat.PRICE[t["do"]]
        effects = [{"do": t["do"], "amount": max(1, round(b / price))}]
    c = cat.card(f"token:{key}", t["name"], t["type"], 0, t["target"], effects, ["fade"], source="token")
    return c


JUNK: dict[str, dict[str, Any]] = {
    "tangle": {"name": "Tangle", "cost": 1, "kw": ["fade"], "flavour": "Webbing, netting or roots. Spend an Action to tear free."},
    "slime": {"name": "Slime", "cost": 1, "kw": ["fade"], "flavour": "Something clinging and foul. Spend an Action to scrape it off."},
    "wound": {"name": "Wound", "cost": 0, "kw": ["unplayable"], "flavour": "A deep cut that slows every move."},
    "daze": {"name": "Daze", "cost": 0, "kw": ["unplayable", "volatile"], "flavour": "Your head is ringing."},
    "burn": {"name": "Burn", "cost": 0, "kw": ["unplayable"], "flavour": "It still smoulders.",
             "on": {"held": [{"do": "lose_hp", "amount": 2}]}},
    "hex": {"name": "Hex", "cost": 0, "kw": ["unplayable"], "flavour": "A whispered curse that saps your nerve.",
            "on": {"draw": [{"do": "status", "status": "frightened", "stacks": 1, "self": True}]}},
    "regret": {"name": "Regret", "cost": 0, "kw": ["unplayable"], "flavour": "What you gave up gnaws at you.",
               "on": {"held": [{"do": "lose_hp", "amount": 1, "scale": {"of": "hand", "per": 1}}]}},
    "fatigue": {"name": "Fatigue", "cost": 0, "kw": ["unplayable", "volatile"], "flavour": "Your limbs are lead.",
                "on": {"draw": [{"do": "action_loss", "n": 1}]}},
}  # fmt: skip


def junk(key: str, level: int = 1) -> dict[str, Any]:
    """A junk card: does nothing good; some hurt while you hold them."""
    from app.play.cards import catalog as cat

    j = JUNK.get(key)
    if not j:
        raise ValueError(key)
    on = None
    if j.get("on"):
        import copy as _copy

        on = _copy.deepcopy(j["on"])
        grow = cat.power(level)
        for effects in on.values():
            for e in effects:
                if e["do"] == "lose_hp" and not e.get("scale"):
                    e["amount"] = max(1, round(e["amount"] * grow))
    c = cat.card(f"junk:{key}", j["name"], "junk", j["cost"], "none", [], list(j["kw"]), flavour=j["flavour"], source="foe")
    if on:
        c["on"] = on
    return c


def junk_text(c: dict[str, Any]) -> str:
    if "unplayable" in c.get("keywords", []):
        return ""
    return "Does nothing; play it to get rid of it."
