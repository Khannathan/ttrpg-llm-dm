"""Wild Form: cards fill a Wild gauge. At 10 you change shape for your next 2 turns: your
blows hit 40% harder, your Guard is 20% thicker, and each turn a Maul (a free strike) joins
your hand."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p, scaled
from app.play.cards.recipes import S, dmg, draw, fx, grd, heal

FULL = 10
FORM_TURNS = 2
FORM_DAMAGE, FORM_GUARD = 1.4, 1.2
WILD_PRICE = 0.9


def _wild(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    s = gm.state(h)
    if not s.get("form"):
        s["wild"] = min(FULL, int(s.get("wild", 0)) + int(e.get("n", 1)))


def _shift(battle, rng, h) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    s = gm.state(h)
    s["wild"], s["form"] = 0, FORM_TURNS + (1 if gm.twist(h) == "long-change" else 0)
    s["shifts"] = int(s.get("shifts", 0)) + 1
    eng._log(battle, "shift", actor=h["name"])
    if len(h["hand"]) < eng.MAX_HAND:
        h["hand"].append(_maul(h))


def _maul(h: dict[str, Any]) -> dict[str, Any]:
    from app.play.cards import blocks as blk

    c = blk.token("maul", int(h.get("level", 1)))
    if gm.twist(h) == "wolf":  # Mauls hit twice
        for e in c["effects"]:
            if e["do"] == "damage":
                e["hits"] = 2
    return c


EFFECTS = {
    "wild": gm.Effect(lambda e, lv: WILD_PRICE * p(lv) * int(e.get("n", 1)), lambda e: f"Gain {e.get('n', 1)} Wild.", _wild),
}

G = "wild"
T = maker(G)


def wild(n: int) -> dict[str, Any]:
    return {"do": "wild", "n": n}


RECIPES = [
    T("feral-swipe", "Feral Swipe", "attack", 1, "foe", [dmg(0.6), wild(2)], lane="beast"),
    T("call-of-the-wild", "Call of the Wild", "gambit", 1, "self", [wild(4), grd(0.3)], lane="shifting"),
    T("bark-skin", "Bark Skin", "guard", 1, "self", [grd(0.6), wild(2)], lane="primal"),
    T("pounce", "Pounce", "attack", 0, "foe", [dmg(0.6), wild(1)], lane="beast"),
    T("rend-and-tear", "Rend and Tear", "attack", 2, "foe", [dmg(0.45, hits=2), wild(1)], lane="beast"),
    T("primal-roar", "Primal Roar", "technique", 1, "all_foes", [dmg(0.4), wild(2)], lane="primal"),
    T("natures-mend", "Nature's Mend", "spell", 1, "self", [heal(0.6), wild(2)], lane="primal"),
    T("frenzied-claws", "Frenzied Claws", "attack", 1, "foe", [dmg(0.25, hits=3)], rarity="uncommon", lane="beast"),
    T("the-change", "The Change", "gambit", 0, "self", [wild(5)], ("fade",), rarity="uncommon", lane="shifting"),
    T("thick-pelt", "Thick Pelt", "guard", 2, "self", [grd(), wild(2)], rarity="uncommon", lane="primal"),
    T("hunters-instinct", "Hunter's Instinct", "gambit", 1, "self", [wild(1), draw(2)], rarity="uncommon", lane="shifting"),
    T("wild-surge", "Wild Surge", "attack", 1, "foe", [dmg(0.4, scale={"of": "wild", "per": S(0.2)})], rarity="uncommon", lane="shifting"),
    T("alpha-strike", "Alpha Strike", "attack", 2, "foe", [dmg(), fx("create", card="maul", n=1)], rarity="rare", lane="beast"),
    T("stampede", "Stampede", "attack", 2, "all_foes", [dmg(0.7), wild(3)], rarity="rare", lane="primal"),
    T("shapeshifters-will", "Shapeshifter's Will", "technique", 1, "self", [wild(6), draw(1)], ("fade",), rarity="rare", lane="shifting"),
]  # fmt: skip


class Wild(gm.Gimmick):
    id = G
    name = "Wild Form"
    resource = "Wild"
    blurb = ("Your cards fill a Wild gauge. At 10 you change shape for 2 turns: blows +40%, Guard +20%, "
             "and a free Maul strike joins your hand each turn. Then the gauge starts over.")  # fmt: skip
    widget = "meter"
    roles = ("martial", "hybrid", "skirmisher")
    lanes = {"beast": "Claw your way to the change", "primal": "Guard and heal while it builds",
             "shifting": "Change shape again and again"}  # fmt: skip
    twists = {"bear": "In form, gain Guard each turn", "wolf": "In form, Mauls hit twice", "long-change": "Form lasts 3 turns"}
    starters = ("wild.feral-swipe", "wild.call-of-the-wild")
    effects = EFFECTS
    scales = {"wild": ("Wild you have", 4.0)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(wild=0, form=0, shifts=0)

    def card_played(self, battle, h, card, rng) -> None:  # noqa: ANN001
        s = gm.state(h)
        if not s.get("form") and int(s.get("wild", 0)) >= FULL:
            _shift(battle, rng, h)

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        from app.play.cards import engine as eng

        if gm.state(h).get("form") and len(h["hand"]) < eng.MAX_HAND:
            h["hand"].append(_maul(h))
        if gm.state(h).get("form") and gm.twist(h) == "bear":
            from app.play.cards.gimmicks._common import guard, small

            guard(battle, h, small(h, 3))

    def end_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        s = gm.state(h)
        if s.get("form"):
            s["form"] = int(s["form"]) - 1

    def boost(self, battle, h, kind, amount, card, target=None) -> int:  # noqa: ANN001
        if not gm.state(h).get("form"):
            return amount
        return scaled(amount, FORM_DAMAGE if kind == "damage" else FORM_GUARD if kind == "guard" else 1.0)

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("wild", 0)) if of == "wild" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        s = gm.state(h)
        if s.get("form"):
            return {"kind": "meter", "label": self.resource, "value": FULL, "max": FULL,
                    "note": f"Changed! {s['form']} turn{'s' if int(s['form']) != 1 else ''} left: blows +40%, Guard +20%"}  # fmt: skip
        return {"kind": "meter", "label": self.resource, "value": int(s.get("wild", 0)), "max": FULL, "note": "Change shape at 10"}

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        s = gm.state(h)
        gain = sum(int(e.get("n", 1)) for e in card.get("effects", []) if e["do"] == "wild")
        if s.get("form"):
            return -2.0 * bool(gain)
        return 2.0 if gain and int(s.get("wild", 0)) + gain >= FULL else 0.5 * gain


gm.register(Wild())
