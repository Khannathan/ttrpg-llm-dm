"""Heat: every card played adds 1 Heat, and Heat cards more (up to 10). At 5 or more your attacks hit harder; reach 10 and you
Overheat at the end of your turn, losing HP and all your Heat. Heat cools by 1 each turn.
Vent cards cash Heat out as damage."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import bump, maker, p, scaled
from app.play.cards.recipes import S, dmg, draw, grd

MAX_HEAT = 10
HOT_AT = 5
HOT_DAMAGE = 1.3
OVERHEAT_SHARE = 0.05  # of max HP
HEAT_PRICE = 0.6  # a point of Heat, in damage points at level 1
EXPECTED_HEAT = 5.0


def _heat(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    bump(gm.state(h), "heat", int(e.get("n", 1)), MAX_HEAT)


def _vent(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    s = gm.state(h)
    heat, s["heat"] = int(s.get("heat", 0)), 0
    if heat:
        eng._log(battle, "vent", actor=h["name"], heat=heat)
    for f in [x for x in aimed if x["side"] == "foe" and eng.alive(x)]:
        if heat:
            eng._hit(battle, h, f, heat * int(e.get("per", 1)), attack=False, card=card.get("name"))


def _cool(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    s = gm.state(h)
    n = min(int(s.get("heat", 0)), int(e.get("n", 1)))
    s["heat"] = int(s.get("heat", 0)) - n
    if n:
        h["guard"] = min(h["guard"] + n * int(e.get("per", 1)), eng.DEFENSE_CAP * h["max_hp"])


EFFECTS = {
    "heat": gm.Effect(lambda e, lv: HEAT_PRICE * p(lv) * int(e.get("n", 1)), lambda e: f"Gain {e.get('n', 1)} Heat.", _heat),
    "vent": gm.Effect(lambda e, lv: 0.75 * EXPECTED_HEAT * float(e.get("per", 1)),
                      lambda e: f"Vent: lose all Heat; deal {e.get('per', 1)} damage for each, ignoring Guard.",
                      _vent, on_foe=True, damage=True),
    "cool": gm.Effect(lambda e, lv: 0.6 * min(int(e.get("n", 1)), EXPECTED_HEAT) * float(e.get("per", 1)),
                      lambda e: f"Lose up to {e.get('n', 1)} Heat; gain {e.get('per', 1)} Guard for each.", _cool),
}  # fmt: skip

G = "heat"
T = maker(G)


def hot(n: int) -> dict[str, Any]:
    return {"do": "heat", "n": n}


def vent(s: float = 1.0) -> dict[str, Any]:
    return {"do": "vent", "per": S(s)}


RECIPES = [
    T("stoke", "Stoke", "attack", 1, "foe", [dmg(0.6), hot(2)], lane="furnace"),
    T("blowout", "Blowout", "attack", 1, "foe", [vent()], lane="vent"),
    T("ember-jab", "Ember Jab", "attack", 0, "foe", [dmg(0.6), hot(1)], lane="furnace"),
    T("heat-shield", "Heat Shield", "guard", 1, "self", [{"do": "cool", "n": 4, "per": S(0.3)}, grd(0.4)], lane="vent"),
    T("bellows", "Bellows", "gambit", 1, "self", [hot(3), draw(1)], lane="furnace"),
    T("scorching-blow", "Scorching Blow", "attack", 2, "foe", [dmg(), hot(1)], lane="furnace"),
    T("molten-edge", "Molten Edge", "attack", 1, "foe", [dmg(0.4, scale={"of": "heat", "per": S(0.25)})], lane="overheat"),
    T("flashpoint", "Flashpoint", "attack", 1, "row", [vent(0.8)], rarity="uncommon", lane="vent"),
    T("redline", "Redline", "gambit", 0, "self", [hot(4)], ("fade",), rarity="uncommon", lane="overheat"),
    T("slag-wall", "Slag Wall", "guard", 1, "self", [grd(0.5, scale={"of": "heat", "per": S(0.25)})], rarity="uncommon", lane="overheat"),
    T("kiln-burst", "Kiln Burst", "attack", 2, "all_foes", [dmg(0.6), hot(2)], rarity="uncommon", lane="furnace"),
    T("steam-vent", "Steam Vent", "guard", 0, "self", [{"do": "cool", "n": 3, "per": S(0.4)}], rarity="uncommon", lane="vent"),
    T("meltdown", "Meltdown", "attack", 2, "all_foes", [vent(0.9)], rarity="rare", lane="vent"),
    T("white-heat", "White Heat", "attack", 1, "foe", [dmg(0.5, scale={"of": "heat", "per": S(0.35)}), hot(1)], rarity="rare", lane="overheat"),
    T("forge-heart", "Forge Heart", "technique", 1, "self", [hot(2), draw(2)], ("fade",), rarity="rare", lane="furnace"),
]  # fmt: skip


class Heat(gm.Gimmick):
    id = G
    name = "Heat"
    resource = "Heat"
    blurb = ("Every card you play adds 1 Heat, and some add more. At 5 or more your attacks hit 30% harder; at 10 you Overheat as your turn "
             "ends, losing 5% of your HP and all your Heat. Heat cools by 1 a turn; Vent cards cash it out.")  # fmt: skip
    widget = "meter"
    roles = ("caster", "martial", "hybrid")
    lanes = {"furnace": "Stoke Heat and stay hot", "vent": "Cash Heat out as damage", "overheat": "Ride the edge"}
    twists = {"slow-burn": "Heat doesn't cool", "safety-valve": "Overheating also gives Guard",
              "inferno": "Hot attacks also Burn"}  # fmt: skip
    starters = ("heat.stoke", "heat.blowout")
    effects = EFFECTS
    scales = {"heat": ("Heat you have", EXPECTED_HEAT)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(heat=0)

    def card_played(self, battle, h, card, rng) -> None:  # noqa: ANN001
        if card["type"] != "junk":
            bump(gm.state(h), "heat", 1, MAX_HEAT)

    def boost(self, battle, h, kind, amount, card, target=None) -> int:  # noqa: ANN001
        if kind == "damage" and int(gm.state(h).get("heat", 0)) >= HOT_AT:
            if gm.twist(h) == "inferno" and target is not None and target["side"] == "foe":
                from app.play.cards.gimmicks._common import status

                status(battle, target, "burning", 1)
            return scaled(amount, HOT_DAMAGE)
        return amount

    def end_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        from app.play.cards import engine as eng

        s = gm.state(h)
        if int(s.get("heat", 0)) >= MAX_HEAT:
            s["heat"] = 0
            eng._log(battle, "overheat", actor=h["name"])
            eng._lose(battle, h, max(0, min(h["hp"] - 1, round(h["max_hp"] * OVERHEAT_SHARE))), "overheat")  # never lethal
            if gm.twist(h) == "safety-valve":
                from app.play.cards.gimmicks._common import guard, share

                guard(battle, h, share(h, 0.1))
        elif gm.twist(h) != "slow-burn":
            s["heat"] = max(0, int(s.get("heat", 0)) - 1)

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("heat", 0)) if of == "heat" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        heat = int(gm.state(h).get("heat", 0))
        note = "Overheating!" if heat >= MAX_HEAT else ("Hot: attacks +30%" if heat >= HOT_AT else f"Hot at {HOT_AT}")
        return {"kind": "meter", "label": self.resource, "value": heat, "max": MAX_HEAT, "mark": HOT_AT, "note": note}

    def estimate(self, battle, h, e) -> int:  # noqa: ANN001
        return int(gm.state(h).get("heat", 0)) * int(e.get("per", 1)) if e["do"] == "vent" else 0

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        heat = int(gm.state(h).get("heat", 0))
        out = 0.0
        for e in card.get("effects", []):
            if e["do"] == "heat":
                gain = int(e.get("n", 1))
                out += 1.5 * gain if heat + gain < MAX_HEAT else -6.0  # don't overheat
            elif e["do"] == "vent":
                out += 8.0 if heat >= MAX_HEAT - 2 else (-6.0 if heat < HOT_AT else 0.0)
            elif e["do"] == "cool" and heat >= MAX_HEAT - 2:
                out += 6.0
        return out


gm.register(Heat())
