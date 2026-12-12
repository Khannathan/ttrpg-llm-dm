"""Flow: every card played adds Flow; Finishers spend it all for a scaled blow.

Flow goes up by 1 for every card the hero plays (at most 10) and halves at the end of their
turn, so cheap cards build it and a Finisher cashes it in.
"""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.recipes import R, S, dmg, draw, grd

MAX_FLOW = 10
EXPECTED_FLOW = 4.0
FLOW_PRICE = 1.5  # a point of Flow gained, in damage points at level 1 (grows with level)


def _p(level: int) -> float:
    from app.play.cards.catalog import power

    return power(level)


def _finisher(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    s = gm.state(h)
    flow = int(s.get("flow", 0))
    s["flow"] = 0
    if gm.twist(h) == "riptide":
        eng._draw(h, 1, rng, battle)
    if not flow:
        return
    for f in [x for x in aimed if x["side"] == "foe" and eng.alive(x)]:
        eng._hit(battle, h, f, flow * int(e.get("per", 1)), attack=True, card=card.get("name"))


def _flow(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    s = gm.state(h)
    s["flow"] = min(MAX_FLOW, int(s.get("flow", 0)) + int(e.get("n", 1)))


def _hold(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    gm.state(h)["hold"] = True


EFFECTS = {
    "finisher": gm.Effect(lambda e, lv: 0.8 * EXPECTED_FLOW * float(e.get("per", 1)),
                          lambda e: f"Finisher: deal {e.get('per', 1)} damage for each Flow you have, then lose all Flow.",
                          _finisher, on_foe=True, damage=True),
    "flow": gm.Effect(lambda e, lv: FLOW_PRICE * _p(lv) * int(e.get("n", 1)), lambda e: f"Gain {e.get('n', 1)} Flow.", _flow),
    "hold_flow": gm.Effect(lambda e, lv: 2.0 * _p(lv), lambda e: "Your Flow doesn't halve at the end of this turn.", _hold),
}  # fmt: skip


def fin(s: float = 1.0) -> dict[str, Any]:
    return {"do": "finisher", "per": S(s)}


G = "flow"


def T(key: str, name: str, type_: str, cost: int, target: str, effects: list, kw=(), rarity="common", lane="", **x):  # noqa: ANN001
    return R(f"flow.{key}", name, type_, cost, target, effects, kw, rarity, ("flow",), gimmick=G, lane=lane, **x)


RECIPES = [
    T("jab", "Flowing Jab", "attack", 0, "foe", [dmg()], lane="chain"),
    T("crescendo", "Crescendo", "attack", 1, "foe", [fin()], lane="finisher"),
    T("fluid-step", "Fluid Step", "guard", 0, "self", [grd()], lane="chain"),
    T("quick-flurry", "Quick Flurry", "attack", 1, "foe", [dmg(0.33, hits=3)], lane="chain"),
    T("ride-the-wave", "Ride the Wave", "gambit", 1, "self", [draw(1), {"do": "flow", "n": 2}], lane="chain"),
    T("surge-strike", "Surge Strike", "attack", 1, "foe", [dmg(0.5, scale={"of": "flow", "per": 1})], lane="finisher"),
    T("still-water", "Still Water", "guard", 1, "self", [grd(0.5, scale={"of": "flow", "per": 1})]),
    T("feather-step", "Feather Step", "guard", 0, "self", [grd(0.7), draw(1, **{"if": "third"})], lane="chain"),
    T("tempo-shift", "Tempo Shift", "attack", 0, "foe", [dmg(0.5), {"do": "flow", "n": 1}], rarity="uncommon", lane="chain"),
    T("final-movement", "Final Movement", "attack", 2, "row", [fin()], rarity="uncommon", lane="finisher"),
    T("unbroken", "Unbroken", "gambit", 0, "self", [{"do": "hold_flow"}, {"do": "flow", "n": 1}], rarity="uncommon", lane="chain"),
    T("cascade", "Cascade", "attack", 1, "foe", [dmg(0.7), draw(1, **{"if": "third"})], rarity="uncommon", lane="chain"),
    T("whirling-finale", "Whirling Finale", "attack", 2, "all_foes", [fin()], rarity="rare", lane="finisher"),
    T("perfect-form", "Perfect Form", "technique", 1, "foe", [fin(), {"do": "flow", "n": 2}], rarity="rare", lane="finisher"),
    T("thousand-steps", "Thousand Steps", "attack", 0, "foe", [dmg(0.25, hits=2)], ("recycle",), rarity="rare", lane="chain"),
]  # fmt: skip


class Flow(gm.Gimmick):
    id = G
    name = "Flow"
    resource = "Flow"
    blurb = ("Every card you play adds 1 Flow (up to 10); Flow halves at the end of your turn. "
             "Finishers spend all of it for a blow that grows with every card before it.")  # fmt: skip
    widget = "counter"
    roles = ("skirmisher", "martial", "hybrid")
    lanes = {"chain": "Cheap cards that build Flow", "finisher": "Big Finishers that cash it in"}
    twists = {"current": "Flow no longer halves", "riptide": "Finishers also draw a card",
              "eddy": "Start each turn with 1 Flow"}  # fmt: skip
    starters = ("flow.jab", "flow.crescendo")
    effects = EFFECTS
    scales = {"flow": ("Flow you have", EXPECTED_FLOW)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(flow=0, hold=False)

    def card_played(self, battle, h, card, rng) -> None:  # noqa: ANN001
        s = gm.state(h)
        s["flow"] = min(MAX_FLOW, int(s.get("flow", 0)) + 1)

    def end_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        s = gm.state(h)
        if not s.pop("hold", False) and gm.twist(h) != "current":
            s["flow"] = int(s.get("flow", 0)) // 2

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        if gm.twist(h) == "eddy":
            s = gm.state(h)
            s["flow"] = min(MAX_FLOW, int(s.get("flow", 0)) + 1)

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("flow", 0)) if of == "flow" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        return {"kind": "counter", "label": self.resource, "value": int(gm.state(h).get("flow", 0)), "max": MAX_FLOW,
                "note": "Halves at the end of your turn"}  # fmt: skip

    def estimate(self, battle, h, e) -> int:  # noqa: ANN001
        return int(gm.state(h).get("flow", 0)) * int(e.get("per", 1)) if e["do"] == "finisher" else 0

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        flow = int(gm.state(h).get("flow", 0))
        out = 0.0
        for e in card.get("effects", []):
            if e["do"] == "finisher":
                others = sum(1 for c in h["hand"] if c["uid"] != card["uid"] and c["cost"] < h["actions"])
                out -= 8.0 if others and flow < 4 else 0.0  # build Flow first
        if int(card.get("cost", 1)) == 0:
            out += 1.5  # free Flow
        return out


gm.register(Flow())
