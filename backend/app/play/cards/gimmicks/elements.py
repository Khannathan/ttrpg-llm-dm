"""Elements: cards carry fire, frost or storm. Playing a different element right after
another sets off a reaction on the foe: storm after fire Overloads (damage to every foe),
fire after frost Shatters (a heavy hit), frost after storm Freezes (Restrained)."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import dmg, grd, sts

ELEMENTS = ("fire", "frost", "storm")
NAMES = {"fire": "Fire", "frost": "Frost", "storm": "Storm"}
REACTIONS = {("fire", "storm"): "overload", ("frost", "fire"): "shatter", ("storm", "frost"): "freeze"}
SHATTER, OVERLOAD = 5.0, 2.5  # at level 1
REACTION_PRICE = 1.5  # what an element is worth, given a reaction about half the time


def _react(battle, rng, h, kind, aimed) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng
    from app.play.cards import statuses as st

    level = int(h.get("level", 1))
    foes = [x for x in aimed if x["side"] == "foe" and eng.alive(x)] or eng.foes(battle)[:1]
    eng._log(battle, "reaction", actor=h["name"], reaction=kind.title())
    gm.state(h)["reactions"] = int(gm.state(h).get("reactions", 0)) + 1
    if kind == "shatter":
        for f in foes[:1]:
            eng._hit(battle, h, f, max(1, round(SHATTER * p(level))), attack=False, label="shatter")
            if gm.twist(h) == "pyre":
                st.add(f["statuses"], "burning", 2, eng._defs(battle))
    elif kind == "overload":
        for _ in range(2 if gm.twist(h) == "conduit" else 1):
            for f in list(eng.foes(battle)):
                eng._hit(battle, h, f, max(1, round(OVERLOAD * p(level))), attack=False, label="overload")
    elif kind == "freeze":
        for f in foes[:1]:
            st.add(f["statuses"], "restrained", 1, eng._defs(battle))
        if gm.twist(h) == "permafrost":
            from app.play.cards.gimmicks._common import guard, small

            guard(battle, h, small(h, 3))


def _element(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    s = gm.state(h)
    el = e.get("el", "fire")
    last = s.get("last")
    s["last"] = el
    kind = REACTIONS.get((last, el)) if last else None
    if kind:
        _react(battle, rng, h, kind, aimed)
    if e.get("attune"):
        s["attuned"] = el


EFFECTS = {
    "element": gm.Effect(lambda e, lv: REACTION_PRICE * p(lv), lambda e: f"{NAMES[e.get('el', 'fire')]} element.", _element),
}

G = "elements"
T = maker(G)


def el(name: str) -> dict[str, Any]:
    return {"do": "element", "el": name}


RECIPES = [
    T("firebolt", "Firebolt", "spell", 1, "foe", [dmg(0.8), el("fire")], ("reach",), lane="reactions"),
    T("frost-shard", "Frost Shard", "spell", 1, "foe", [dmg(0.6), el("frost")], ("reach",), lane="reactions"),
    T("spark-lash", "Spark Lash", "spell", 1, "foe", [dmg(0.7), el("storm")], ("reach",), lane="storm"),
    T("ice-wall", "Ice Wall", "guard", 1, "self", [grd(0.7), el("frost")], lane="attune"),
    T("cinders", "Cinders", "spell", 0, "foe", [dmg(0.5), el("fire")], ("reach",), lane="reactions"),
    T("static-guard", "Static Guard", "guard", 1, "self", [grd(0.7), el("storm")], lane="storm"),
    T("chill-touch", "Chill Touch", "spell", 1, "foe", [sts("restrained", 0.1), el("frost")], ("reach",), lane="attune"),
    T("chain-lightning", "Chain Lightning", "spell", 2, "all_foes", [dmg(0.7), el("storm")], ("reach",), rarity="uncommon", lane="storm"),
    T("fireball", "Fireball", "spell", 2, "row", [dmg(0.8), el("fire")], ("reach",), rarity="uncommon", lane="reactions"),
    T("blizzard", "Blizzard", "spell", 2, "all_foes", [dmg(0.5), el("frost")], ("reach",), rarity="uncommon", lane="attune"),
    T("elemental-weave", "Elemental Weave", "gambit", 1, "self", [el("frost"), el("fire"), grd(0.2)], rarity="uncommon", lane="reactions"),
    T("thunderclap", "Thunderclap", "spell", 1, "foe", [dmg(0.5), sts("frightened", 0.1), el("storm")], ("reach",), rarity="uncommon", lane="storm"),
    T("prismatic-ray", "Prismatic Ray", "spell", 2, "foe", [el("storm"), el("fire"), dmg(0.6), el("frost")], ("reach",), rarity="rare", lane="reactions"),
    T("absolute-zero", "Absolute Zero", "spell", 2, "foe", [dmg(0.7), el("frost"), sts("stunned", stacks=1)], ("reach",), rarity="rare", lane="attune", tier=2),
    T("tempest", "Tempest", "spell", 3, "all_foes", [dmg(0.8), el("storm"), el("fire")], ("reach",), rarity="rare", lane="storm"),
]  # fmt: skip


class Elements(gm.Gimmick):
    id = G
    name = "Elements"
    resource = "Element"
    blurb = ("Cards carry fire, frost or storm. Play a different element right after another for a "
             "reaction: storm after fire Overloads every foe, fire after frost Shatters one, frost after storm Freezes.")  # fmt: skip
    widget = "toggle"
    roles = ("caster", "hybrid", "skirmisher")
    lanes = {"reactions": "Chain elements for reactions", "attune": "Frost and control", "storm": "Storm and every foe at once"}
    twists = {"pyre": "Shatter also Burns", "permafrost": "Freeze also gives you Guard", "conduit": "Overload hits twice"}
    starters = ("elements.firebolt", "elements.frost-shard")
    effects = EFFECTS
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(last=None, reactions=0)

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        last = gm.state(h).get("last")
        nxt = [NAMES[b] for (a, b), _ in REACTIONS.items() if a == last]
        return {"kind": "toggle", "label": "Last element", "value": NAMES.get(last, "None"), "options": list(NAMES.values()),
                "note": f"Play {nxt[0]} next for a reaction" if nxt else "Play any element"}  # fmt: skip

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        last = gm.state(h).get("last")
        els = [e.get("el") for e in card.get("effects", []) if e["do"] == "element"]
        return 5.0 if els and (last, els[0]) in REACTIONS else 0.0


gm.register(Elements())
