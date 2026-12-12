"""Blood Price: many cards cost HP as well as Actions. Below half HP your blows and your
Guard grow stronger. Leech cards drink the HP back."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p, scaled
from app.play.cards.recipes import S, dmg, draw, grd, heal

LOW_DAMAGE, LOW_GUARD = 1.25, 1.1
SYNERGY_TAX = 1.0  # what the Blood Price rules add to each of its cards, in damage points at level 1
PAID_PRICE = 1.2  # per point of HP paid this fight, for Pain cards


def _low(h: dict[str, Any]) -> bool:
    return h["hp"] * 2 < h["max_hp"]


def _transfuse(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    """Lose HP now; gain it back as Guard (more than you lost)."""
    from app.play.cards import engine as eng

    n = min(int(e.get("amount", 1)), h["hp"] - 1)
    if n > 0:
        eng._lose(battle, h, n, "price")
        gm.state(h)["paid"] = int(gm.state(h).get("paid", 0)) + n
        h["guard"] = min(h["guard"] + n * 2, eng.DEFENSE_CAP * h["max_hp"])


EFFECTS = {
    "transfuse": gm.Effect(lambda e, lv: 0.4 * int(e.get("amount", 1)),
                           lambda e: f"Lose {e.get('amount', 1)} HP; gain twice that in Guard.", _transfuse),
}  # fmt: skip

G = "blood"
T = maker(G)

RECIPES = [
    T("blood-edge", "Blood Edge", "attack", 1, "foe", [dmg()], hp=2, lane="desperation"),
    T("crimson-ward", "Crimson Ward", "guard", 1, "self", [{"do": "transfuse", "amount": S(0.5)}, grd(0.4)], lane="pain"),
    T("leeching-cut", "Leeching Cut", "attack", 1, "foe", [dmg()], ("drain",), lane="leech"),
    T("open-vein", "Open Vein", "gambit", 0, "self", [draw(1), grd(0.3)], hp=2, lane="pain"),
    T("dire-swing", "Dire Swing", "attack", 1, "foe", [dmg(0.6), dmg(0.7, **{"if": "wounded"})], lane="desperation"),
    T("hemorrhage", "Hemorrhage", "attack", 2, "foe", [dmg(0.5, scale={"of": "paid", "per": S(0.2)})], lane="pain"),
    T("sanguine-guard", "Sanguine Guard", "guard", 1, "self", [grd(0.5, scale={"of": "missing", "per": S(0.15)})], lane="desperation"),
    T("thirst", "Thirst", "attack", 2, "foe", [dmg()], ("drain",), hp=3, rarity="uncommon", lane="leech"),
    T("red-harvest", "Red Harvest", "attack", 2, "row", [dmg()], ("drain",), rarity="uncommon", lane="leech"),
    T("pain-tithe", "Pain Tithe", "attack", 0, "foe", [dmg()], hp=2, rarity="uncommon", lane="pain"),
    T("blood-pact", "Blood Pact", "gambit", 1, "self", [{"do": "action", "n": 2}], ("fade",), hp=3, rarity="uncommon", lane="pain"),
    T("last-rites", "Last Rites", "spell", 1, "self", [heal(0.6), heal(0.6, **{"if": "wounded"})], rarity="uncommon", lane="leech"),
    T("crimson-tide", "Crimson Tide", "attack", 2, "all_foes", [dmg()], ("drain",), hp=4, rarity="rare", lane="leech"),
    T("deaths-door", "Death's Door", "attack", 1, "foe", [dmg(0.4, scale={"of": "missing", "per": S(0.35)})], rarity="rare", lane="desperation"),
    T("martyrs-fury", "Martyr's Fury", "attack", 1, "foe", [dmg(0.5), dmg(0.5, scale={"of": "paid", "per": S(0.25)})], hp=2, rarity="rare", lane="pain"),
]  # fmt: skip


class Blood(gm.Gimmick):
    id = G
    name = "Blood Price"
    resource = "Blood"
    blurb = ("Many of your cards cost HP as well as Actions. Below half HP your blows hit 25% harder and "
             "your Guard is 10% thicker. Leech cards drink it back.")  # fmt: skip
    widget = "meter"
    roles = ("martial", "skirmisher", "hybrid")
    lanes = {"desperation": "Fight best near death", "leech": "Drain it all back", "pain": "Spend HP for power"}
    twists = {"scabs": "Paying HP also gives Guard", "frenzy": "Below half HP, draw 1 more card",
              "sanguine": "Climbing back above half HP gives Might 2"}  # fmt: skip
    starters = ("blood.blood-edge", "blood.crimson-ward")
    effects = EFFECTS
    scales = {"paid": ("HP you've paid this fight", 6.0)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(paid=0)

    def card_value(self, card, level) -> float:  # noqa: ANN001
        return SYNERGY_TAX * p(level)

    def card_played(self, battle, h, card, rng) -> None:  # noqa: ANN001
        if card.get("hp_cost"):
            gm.state(h)["paid"] = int(gm.state(h).get("paid", 0)) + int(card["hp_cost"])
            if gm.twist(h) == "scabs":
                from app.play.cards.gimmicks._common import guard

                guard(battle, h, int(card["hp_cost"]))
        self._rallied(battle, h)

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        from app.play.cards.gimmicks._common import draw

        if gm.twist(h) == "frenzy" and _low(h):
            draw(battle, h, 1, rng)
        self._rallied(battle, h)

    def _rallied(self, battle, h) -> None:  # noqa: ANN001
        """Sanguine: climbing back above half HP gives Might 2 (once each time)."""
        s = gm.state(h)
        if gm.twist(h) != "sanguine":
            return
        if _low(h):
            s["was_low"] = True
        elif s.pop("was_low", False):
            from app.play.cards.gimmicks._common import status

            status(battle, h, "might", 2)

    def boost(self, battle, h, kind, amount, card, target=None) -> int:  # noqa: ANN001
        if not _low(h):
            return amount
        return scaled(amount, LOW_DAMAGE if kind == "damage" else LOW_GUARD if kind == "guard" else 1.0)

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("paid", 0)) if of == "paid" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        low = _low(h)
        return {"kind": "meter", "label": "HP", "value": h["hp"], "max": h["max_hp"], "mark": h["max_hp"] // 2,
                "note": ("Below half: blows +25%, Guard +10%" if low else "Stronger below half HP")
                + f" · {gm.state(h).get('paid', 0)} HP paid"}  # fmt: skip


gm.register(Blood())
