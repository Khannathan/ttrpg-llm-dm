"""Stances: two stances the class names (Calm and Fury by default). Fury makes your blows
heavier and your Guard thinner; Calm the other way round. Switching pays off: stepping into
Calm raises a little Guard, stepping into Fury draws a card."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p, scaled
from app.play.cards.recipes import S, dmg, draw, grd

FURY_DAMAGE, FURY_GUARD = 1.3, 0.8
CALM_DAMAGE, CALM_GUARD = 0.9, 1.3
CALM_GUARD_GAIN = 3  # Guard for stepping into Calm, at level 1
SWITCH_PRICE = 2.5  # a switch's payoff, in damage points at level 1
EXPECTED_SWITCHES = 2.0
NAMES = {"calm": "Calm", "fury": "Fury"}


def _enter(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    s = gm.state(h)
    now = s.get("stance", "calm")
    to = e.get("to", "swap")
    if to == "swap":
        to = "fury" if now == "calm" else "calm"
    if to == now:
        return
    s["stance"] = to
    s["switches"] = int(s.get("switches", 0)) + 1
    eng._log(battle, "stance", actor=h["name"], stance=NAMES[to])
    if gm.twist(h) == "flash" and not s.get("flashed"):
        s["flashed"] = True
        h["actions"] += 1
    if to == "calm" and gm.twist(h) == "mending":
        from app.play.cards.gimmicks._common import heal, small

        heal(battle, h, small(h, 3))
    if to == "calm":
        h["guard"] = min(h["guard"] + max(1, round(CALM_GUARD_GAIN * p(int(h.get("level", 1))))), eng.DEFENSE_CAP * h["max_hp"])
    else:
        eng._draw(h, 1, rng, battle)


def _text(e: dict[str, Any]) -> str:
    to = e.get("to", "swap")
    if to == "swap":
        return "Switch stance."
    return f"Enter {NAMES[to]}."


EFFECTS = {
    "stance": gm.Effect(lambda e, lv: SWITCH_PRICE * p(lv) * (0.6 if e.get("to", "swap") != "swap" else 1.0), _text, _enter),
}

G = "stances"
T = maker(G)


def fury() -> dict[str, Any]:
    return {"do": "stance", "to": "fury"}


def calm() -> dict[str, Any]:
    return {"do": "stance", "to": "calm"}


SWAP = {"do": "stance", "to": "swap"}

RECIPES = [
    T("fierce-step", "Fierce Step", "attack", 1, "foe", [dmg(0.6), fury()], lane="fury"),
    T("centering-breath", "Centering Breath", "guard", 1, "self", [grd(0.6), calm()], lane="calm"),
    T("pivot", "Pivot", "gambit", 0, "self", [SWAP], lane="dance"),
    T("stormfront", "Stormfront", "attack", 1, "foe", [dmg()], lane="fury"),
    T("still-pool", "Still Pool", "guard", 1, "self", [grd()], lane="calm"),
    T("measured-cut", "Measured Cut", "attack", 1, "foe", [dmg(0.6), grd(0.3)], lane="calm"),
    T("turning-blade", "Turning Blade", "attack", 1, "foe", [dmg(0.4, scale={"of": "switches", "per": S(0.25)})], lane="dance"),
    T("wild-swing", "Wild Swing", "attack", 2, "foe", [dmg(), fury()], rarity="uncommon", lane="fury"),
    T("deep-calm", "Deep Calm", "guard", 2, "self", [grd(), calm(), draw(1)], rarity="uncommon", lane="calm"),
    T("dance-of-edges", "Dance of Edges", "attack", 1, "foe", [dmg(0.5), SWAP], rarity="uncommon", lane="dance"),
    T("tidal-shift", "Tidal Shift", "gambit", 1, "self", [SWAP, draw(1)], rarity="uncommon", lane="dance"),
    T("burning-focus", "Burning Focus", "attack", 1, "row", [dmg(0.7)], rarity="uncommon", lane="fury"),
    T("eye-of-the-storm", "Eye of the Storm", "guard", 1, "self", [grd(0.4, scale={"of": "switches", "per": S(0.3)})], rarity="rare", lane="dance"),
    T("crescendo-of-blades", "Crescendo of Blades", "attack", 2, "all_foes", [dmg(0.8), fury()], rarity="rare", lane="fury"),
    T("perfect-balance", "Perfect Balance", "technique", 1, "self", [SWAP, SWAP, draw(1)], ("fade",), rarity="rare", lane="dance"),
]  # fmt: skip


class Stances(gm.Gimmick):
    id = G
    name = "Stances"
    resource = "Stance"
    blurb = ("You fight in one of two stances. Fury hits harder but guards less; Calm guards more but hits "
             "softer. Stepping into Calm raises Guard, stepping into Fury draws a card, so switching often pays.")  # fmt: skip
    widget = "toggle"
    roles = ("martial", "skirmisher", "hybrid")
    lanes = {"fury": "Stay in Fury and hit hard", "calm": "Stay in Calm and outlast", "dance": "Switch every turn"}
    twists = {"mending": "Stepping into Calm also heals you", "flash": "Switching also gains 1 Action once a turn",
              "rooted": "Calm keeps half its Guard each round"}  # fmt: skip
    starters = ("stances.fierce-step", "stances.centering-breath")
    effects = EFFECTS
    scales = {"switches": ("time you've switched stance this fight", EXPECTED_SWITCHES)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(stance="calm", switches=0)

    def boost(self, battle, h, kind, amount, card, target=None) -> int:  # noqa: ANN001
        fury_ = gm.state(h).get("stance") == "fury"
        if kind == "damage":
            return scaled(amount, FURY_DAMAGE if fury_ else CALM_DAMAGE)
        if kind == "guard":
            return scaled(amount, FURY_GUARD if fury_ else CALM_GUARD)
        return amount

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        gm.state(h)["flashed"] = False

    def keep_guard(self, battle, h) -> int:  # noqa: ANN001
        return h["guard"] // 2 if gm.twist(h) == "rooted" and gm.state(h).get("stance") == "calm" else 0

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("switches", 0)) if of == "switches" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        now = gm.state(h).get("stance", "calm")
        note = "Blows +30%, Guard -20%" if now == "fury" else "Guard +30%, blows -10%"
        return {"kind": "toggle", "label": self.resource, "value": NAMES[now], "options": list(NAMES.values()), "note": note}

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        now = gm.state(h).get("stance", "calm")
        out = 0.0
        attacking = any(e["do"] == "damage" for e in card.get("effects", []))
        for e in card.get("effects", []):
            if e["do"] == "stance":
                to = e.get("to", "swap")
                to = ("fury" if now == "calm" else "calm") if to == "swap" else to
                if to != now:
                    out += 3.0
                    hungry = any(c["type"] == "attack" for c in h["hand"] if c["uid"] != card["uid"])
                    out += 2.0 if (to == "fury") == hungry else 0.0
        if attacking and now == "fury":
            out += 1.0
        return out


gm.register(Stances())
