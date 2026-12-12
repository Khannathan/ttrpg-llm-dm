"""Rot: Poison you multiply, spread and burst. When a poisoned foe falls, half its Poison
creeps onto another foe."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker
from app.play.cards.recipes import S, dmg, draw, fx, grd, sts

POISON = "poisoned"
CREEP_SHARE = 0.5
SYNERGY_TAX = 1.5  # what Rot's rules (Poison creeping on) add to each of its cards, at level 1

G = "rot"
T = maker(G)


def rot(s: float = 0.3) -> dict[str, Any]:
    return sts(POISON, s)


RECIPES = [
    T("blight-touch", "Blight Touch", "spell", 1, "foe", [rot(0.5)], ("reach",), lane="multiply"),
    T("fester", "Fester", "spell", 1, "foe", [rot(0.2), fx("multiply", status=POISON, times=2)], ("reach",), lane="multiply"),
    T("rotting-cut", "Rotting Cut", "attack", 1, "foe", [dmg(0.5), rot(0.25)], lane="spread"),
    T("miasma", "Miasma", "spell", 1, "all_foes", [rot(0.3)], ("reach",), lane="spread"),
    T("spore-cloud", "Spore Cloud", "spell", 1, "foe", [rot(0.2), fx("spread", status=POISON)], ("reach",), rarity="uncommon", lane="spread"),
    T("burst-pustule", "Burst Pustule", "spell", 1, "foe", [fx("detonate", status=POISON, per=S(0.25))], ("reach",), lane="burst"),
    T("mould-ward", "Mould Ward", "guard", 1, "self", [grd(0.7), rot(0.1)], lane="spread"),
    T("feed-the-rot", "Feed the Rot", "attack", 1, "foe", [dmg(0.4, scale={"of": "foe_status", "status": POISON, "per": S(0.25)})], lane="burst"),
    T("creeping-doom", "Creeping Doom", "spell", 2, "all_foes", [rot(0.45)], ("reach",), rarity="uncommon", lane="spread"),
    T("virulence", "Virulence", "spell", 1, "foe", [fx("multiply", status=POISON, times=3), dmg(0.2)], ("reach",), rarity="rare", lane="multiply"),
    T("putrid-blast", "Putrid Blast", "spell", 2, "row", [fx("detonate", status=POISON, per=S(0.3))], ("reach",), rarity="uncommon", lane="burst"),
    T("carrion-feast", "Carrion Feast", "attack", 1, "foe", [dmg(0.6), draw(1, **{"if": "foe_has", "if_status": POISON})], rarity="uncommon", lane="burst"),
    T("plague-lord", "Plague Lord", "spell", 2, "all_foes", [rot(0.3), fx("multiply", status=POISON, times=2)], ("reach",), rarity="rare", lane="multiply"),
    T("final-rot", "Final Rot", "spell", 2, "all_foes", [fx("detonate", status=POISON, per=S(0.3))], ("reach",), rarity="rare", lane="burst"),
    T("the-long-decay", "The Long Decay", "technique", 0, "foe", [rot(0.6)], ("reach", "fade"), rarity="rare", lane="multiply"),
]  # fmt: skip


class Rot(gm.Gimmick):
    id = G
    name = "Rot"
    resource = "Rot"
    blurb = ("Your cards stack Poison and then multiply it, spread it to other foes, or burst it all at once. "
             "When a poisoned foe falls, half its Poison creeps onto another foe.")  # fmt: skip
    widget = "foe_marks"
    roles = ("caster", "skirmisher", "support")
    lanes = {"multiply": "Pile it high and double it", "spread": "Rot every foe at once", "burst": "Set it off for big hits"}
    twists = {"virulent": "Poison ticks for 1 more", "contagion": "All Poison creeps when a foe falls",
              "necrosis": "Poisoned foes hit you 15% softer"}  # fmt: skip
    starters = ("rot.blight-touch", "rot.burst-pustule")
    recipes = RECIPES

    def card_value(self, card, level) -> float:  # noqa: ANN001
        from app.play.cards.gimmicks._common import p

        return SYNERGY_TAX * p(level)

    def foe_down(self, battle, h, foe) -> None:  # noqa: ANN001
        from app.play.cards import engine as eng
        from app.play.cards import statuses as st

        n = int(int(foe["statuses"].get(POISON, 0)) * (1.0 if gm.twist(h) == "contagion" else CREEP_SHARE))
        rest = [f for f in eng.foes(battle) if f["id"] != foe["id"]]
        if n and rest:
            to = min(rest, key=lambda f: (f["statuses"].get(POISON, 0), f["id"]))
            st.add(to["statuses"], POISON, n, eng._defs(battle))
            foe["statuses"][POISON] = 0
            eng._log(battle, "creep", actor=foe["name"], target=to["name"], stacks=n)

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        if gm.twist(h) == "virulent":  # Poison bites 1 harder
            from app.play.cards import engine as eng

            for f in list(eng.foes(battle)):
                if f["statuses"].get(POISON) and battle["status"] == "active":
                    eng._lose(battle, f, 1, "virulent")

    def incoming(self, battle, h, src, amount) -> int:  # noqa: ANN001
        if gm.twist(h) == "necrosis" and src["statuses"].get(POISON):
            return round(amount * 0.85)
        return amount

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        from app.play.cards import engine as eng

        return {"kind": "foe_marks", "label": "Poison",
                "marks": [{"id": f["id"], "name": f["name"], "stacks": int(f["statuses"].get(POISON, 0)), "hp": f["hp"]}
                          for f in eng.foes(battle) if f["statuses"].get(POISON)]}  # fmt: skip


gm.register(Rot())
