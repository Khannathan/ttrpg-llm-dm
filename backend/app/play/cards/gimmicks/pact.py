"""Pact: borrow power now and owe Debt. As your turn ends you pay half your Debt in HP
(never the last of it). Repay cards clear Debt for Guard; Default cards turn it all into
damage, but leave a Regret in your deck."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import S, act, dmg, draw, grd

DEBT_PRICE = 0.9  # what a point of Debt costs, in damage points (it's paid in HP)
EXPECTED_DEBT = 5.0
MAX_DEBT = 20


def _borrow(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    s = gm.state(h)
    s["debt"] = min(MAX_DEBT, int(s.get("debt", 0)) + int(e.get("n", 1)))
    if gm.twist(h) == "collateral":  # each Debt taken on also gives 1 Ward
        h["ward"] = int(h.get("ward", 0)) + int(e.get("n", 1))


def _repay(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    s = gm.state(h)
    n = min(int(s.get("debt", 0)), int(e.get("n", 1)))
    s["debt"] = int(s.get("debt", 0)) - n
    if n:
        h["guard"] = min(h["guard"] + n * int(e.get("per", 1)), eng.DEFENSE_CAP * h["max_hp"])


def _default(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import catalog as cat
    from app.play.cards import engine as eng

    s = gm.state(h)
    debt, s["debt"] = int(s.get("debt", 0)), 0
    if not debt:
        return
    for _ in range(2 if gm.twist(h) == "usury" else 1):
        for f in [x for x in aimed if x["side"] == "foe" and eng.alive(x)]:
            eng._hit(battle, h, f, debt * int(e.get("per", 1)), attack=True, card=card.get("name"))
    h["discard"].append(cat.junk("regret", int(h.get("level", 1))))


EFFECTS = {
    "borrow": gm.Effect(lambda e, lv: -DEBT_PRICE * p(lv) * int(e.get("n", 1)), lambda e: f"Take on {e.get('n', 1)} Debt.", _borrow),
    "repay": gm.Effect(lambda e, lv: 0.6 * min(int(e.get("n", 1)), EXPECTED_DEBT) * float(e.get("per", 1)),
                       lambda e: f"Repay up to {e.get('n', 1)} Debt; gain {e.get('per', 1)} Guard for each.", _repay),
    "default": gm.Effect(lambda e, lv: 0.75 * EXPECTED_DEBT * float(e.get("per", 1)) - 2.0 * p(lv),
                         lambda e: f"Default: deal {e.get('per', 1)} damage for each Debt you owe, clear it, and add a Regret to your discard pile.",
                         _default, on_foe=True, damage=True),
}  # fmt: skip

G = "pact"
T = maker(G)


def owe(n: int) -> dict[str, Any]:
    return {"do": "borrow", "n": n}


RECIPES = [
    T("dark-loan", "Dark Loan", "gambit", 0, "self", [act(1), owe(3)], ("fade",), lane="borrow"),
    T("collect", "Collect", "guard", 1, "self", [{"do": "repay", "n": 5, "per": S(0.35)}, grd(0.3)], lane="repay"),
    T("borrowed-might", "Borrowed Might", "attack", 1, "foe", [dmg(), owe(2)], lane="borrow"),
    T("foreclose", "Foreclose", "attack", 1, "foe", [{"do": "default", "per": S()}], lane="default"),
    T("easy-credit", "Easy Credit", "gambit", 0, "self", [draw(2), owe(6)], lane="borrow"),
    T("interest", "Interest", "attack", 1, "foe", [dmg(0.4, scale={"of": "debt", "per": S(0.25)})], lane="default"),
    T("settle-up", "Settle Up", "guard", 1, "self", [{"do": "repay", "n": 3, "per": S(0.5)}, draw(1)], lane="repay"),
    T("blood-contract", "Blood Contract", "attack", 2, "all_foes", [dmg(), owe(4)], rarity="uncommon", lane="borrow"),
    T("mortgage", "Mortgage", "gambit", 1, "self", [act(2), owe(3)], ("fade",), rarity="uncommon", lane="borrow"),
    T("debt-collector", "Debt Collector", "attack", 2, "row", [{"do": "default", "per": S()}], rarity="uncommon", lane="default"),
    T("clean-slate", "Clean Slate", "guard", 2, "self", [{"do": "repay", "n": 10, "per": S(0.3)}, grd(0.3)], rarity="uncommon", lane="repay"),
    T("loan-shark", "Loan Shark", "attack", 1, "foe", [dmg(0.6), owe(1), draw(1)], rarity="uncommon", lane="borrow"),
    T("bankruptcy", "Bankruptcy", "attack", 2, "all_foes", [{"do": "default", "per": S()}], rarity="rare", lane="default"),
    T("devils-bargain", "Devil's Bargain", "gambit", 0, "self", [act(2), owe(6), dmg(0.4)], ("fade",), rarity="rare", lane="borrow"),
    T("ledger-of-souls", "Ledger of Souls", "guard", 1, "self", [grd(0.4, scale={"of": "debt", "per": S(0.3)})], rarity="rare", lane="repay"),
]  # fmt: skip


class Pact(gm.Gimmick):
    id = G
    name = "Pact"
    resource = "Debt"
    blurb = ("Borrow Actions, cards and power now and owe Debt. As your turn ends you pay half your Debt in HP "
             "(never the last of it). Repay cards clear it for Guard; Default turns it all into damage.")  # fmt: skip
    widget = "counter"
    roles = ("caster", "skirmisher", "hybrid")
    lanes = {"borrow": "Spend now, pay later", "repay": "Turn Debt into Guard", "default": "Turn Debt into damage"}
    twists = {"grace": "Pay a third instead of half", "usury": "Default hits twice", "collateral": "Debt also gives Ward"}
    starters = ("pact.dark-loan", "pact.foreclose")
    effects = EFFECTS
    scales = {"debt": ("Debt you owe", EXPECTED_DEBT)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(debt=0)

    def end_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        from app.play.cards import engine as eng

        s = gm.state(h)
        debt = int(s.get("debt", 0))
        due = (debt + 2) // 3 if gm.twist(h) == "grace" else (debt + 1) // 2
        pay = max(0, min(due, h["hp"] - 1))
        if due:
            s["debt"] = int(s["debt"]) - due
            if pay:
                eng._lose(battle, h, pay, "debt")

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("debt", 0)) if of == "debt" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        d = int(gm.state(h).get("debt", 0))
        return {"kind": "counter", "label": self.resource, "value": d, "max": MAX_DEBT,
                "note": f"You'll pay {(d + 1) // 2} HP as your turn ends" if d else "Debt-free"}  # fmt: skip

    def estimate(self, battle, h, e) -> int:  # noqa: ANN001
        return int(gm.state(h).get("debt", 0)) * int(e.get("per", 1)) if e["do"] == "default" else 0

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        debt = int(gm.state(h).get("debt", 0))
        out = 0.0
        for e in card.get("effects", []):
            if e["do"] == "borrow" and h["hp"] * 3 < h["max_hp"]:
                out -= 2.0 * int(e.get("n", 1))
            if e["do"] == "default" and debt < 3:
                out -= 8.0
        return out


gm.register(Pact())
