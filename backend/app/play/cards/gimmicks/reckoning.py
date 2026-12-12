"""Reckoning: stack a mark of doom on foes; a foe whose Reckoning reaches its HP falls.

Reckoning is a status that never fades. As the heroes' phase ends (before the foes act),
any foe whose Reckoning is at least its HP is claimed (engine._claim), boss or not. Damage
brings a foe down to its Reckoning; Reckoning cards stack it, double it and spread it.
When a foe is claimed, the hero draws an extra card next turn.
"""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.recipes import R, dmg, draw, fx, grd, sts

STATUS = "reckoning"


def mark(s: float = 1.0) -> dict[str, Any]:
    return sts(STATUS, s)


def _claim_now(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    for f in [x for x in aimed if x["side"] == "foe" and eng.alive(x)]:
        n = int(f["statuses"].get(STATUS, 0))
        if n and n >= f["hp"]:
            eng._log(battle, "claimed", target=f["name"], stacks=n)
            f["claimed"] = True
            f["hp"] = 0
            eng._down(battle, f)


EFFECTS = {
    "claim": gm.Effect(lambda e, lv: 1.5, lambda e: "If the foe's Reckoning has reached its HP, it falls now.",
                       _claim_now, on_foe=True),
}

G = "reckoning"


def T(key: str, name: str, type_: str, cost: int, target: str, effects: list, kw=(), rarity="common", lane="", **x):  # noqa: ANN001
    return R(f"reckoning.{key}", name, type_, cost, target, effects, kw, rarity, ("reckoning",), gimmick=G, lane=lane, **x)


RECIPES = [
    T("mark-of-reckoning", "Mark of Reckoning", "spell", 1, "foe", [mark()], ("reach",), lane="stack"),
    T("knell", "Knell", "attack", 1, "foe", [dmg(0.5), mark(0.5)], lane="stack"),
    T("death-knell", "Death Knell", "spell", 0, "foe", [mark()], ("reach",), lane="stack"),
    T("doom-blade", "Doom Blade", "attack", 1, "foe", [dmg(0.6), mark(0.4)]),
    T("grim-ledger", "Grim Ledger", "guard", 1, "foe", [grd(0.5), mark(0.5)], ("reach",)),
    T("ashes", "Ashes to Ashes", "spell", 1, "row", [mark()], ("reach",), lane="spread"),
    T("verdict", "Verdict", "spell", 1, "foe", [mark(), {"do": "claim"}], ("reach",), lane="stack"),
    T("wither", "Wither", "spell", 0, "foe", [mark(), draw(1)], ("fade", "reach")),
    T("sentence", "Sentence", "spell", 2, "all_foes", [mark()], ("reach",), rarity="uncommon", lane="spread"),
    T("spread-the-toll", "Spread the Toll", "spell", 1, "foe", [mark(0.4), fx("spread", status=STATUS)], ("reach",), rarity="uncommon", lane="spread"),
    T("echoing-knell", "Echoing Knell", "spell", 1, "foe", [mark()], ("echo", "reach"), rarity="uncommon", lane="stack"),
    T("dread-omen", "Dread Omen", "spell", 1, "foe", [sts("frightened", 0.15), mark(0.6)], ("reach",), rarity="uncommon"),
    T("hasten-the-end", "Hasten the End", "spell", 1, "foe", [mark(0.3), fx("multiply", status=STATUS, times=2)], ("reach",), rarity="rare", lane="hasten"),
    T("inevitable", "Inevitable", "spell", 2, "all_foes", [mark(0.4), fx("multiply", status=STATUS, times=2)], ("reach",), rarity="rare", lane="hasten"),
    T("last-judgement", "Last Judgement", "spell", 2, "foe", [mark(), {"do": "claim"}, draw(1)], ("reach",), rarity="rare", lane="hasten"),
]  # fmt: skip


class Reckoning(gm.Gimmick):
    id = G
    name = "Reckoning"
    resource = "Reckoning"
    blurb = ("Stack Reckoning on foes; it never fades. As your turn ends, any foe whose Reckoning is at least "
             "its HP falls, boss or not. Each foe claimed this way gives you an extra card next turn.")  # fmt: skip
    widget = "foe_marks"
    roles = ("caster", "support", "hybrid")
    lanes = {"stack": "Pile Reckoning on one foe", "spread": "Mark every foe at once",
             "hasten": "Double it and claim early"}  # fmt: skip
    twists = {"toll": "Every foe gains 1 Reckoning each turn", "harvest": "A claimed foe heals you",
              "pall": "Foes with Reckoning hit you a fifth softer"}  # fmt: skip
    starters = ("reckoning.mark-of-reckoning", "reckoning.knell")
    effects = EFFECTS
    recipes = RECIPES

    def foe_down(self, battle, h, foe) -> None:  # noqa: ANN001
        if foe.get("claimed") or (foe["statuses"].get(STATUS, 0) and foe["hp"] <= 0):
            h.setdefault("next", []).append({"do": "draw", "n": 1})
            if gm.twist(h) == "harvest":
                from app.play.cards.gimmicks._common import heal, share

                heal(battle, h, share(h, 0.08))

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        if gm.twist(h) == "toll":
            from app.play.cards import engine as eng
            from app.play.cards.gimmicks._common import status

            for f in eng.foes(battle):
                status(battle, f, STATUS, 1)

    def incoming(self, battle, h, src, amount) -> int:  # noqa: ANN001
        if gm.twist(h) == "pall" and src["statuses"].get(STATUS):
            return round(amount * 0.8)
        return amount

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        from app.play.cards import engine as eng

        return {"kind": "foe_marks", "label": self.resource,
                "marks": [{"id": f["id"], "name": f["name"], "stacks": int(f["statuses"].get(STATUS, 0)), "hp": f["hp"]}
                          for f in eng.foes(battle) if f["statuses"].get(STATUS)]}  # fmt: skip

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        # Reckoning is worth most on a foe it will soon claim: the policy's status worth is
        # flat, so add a little for marks on a foe already close.
        from app.play.cards import engine as eng

        if not any(e.get("status") == STATUS for e in card.get("effects", [])):
            return 0.0
        close = max((f["statuses"].get(STATUS, 0) / max(1, f["hp"]) for f in eng.foes(battle)), default=0)
        return 4.0 * close


gm.register(Reckoning())
