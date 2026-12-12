"""Coin: a war chest in every fight. You start with some Coin and earn more from cards and
each foe that falls; big cards cost Coin as well as Actions; Invest pays back double next
turn; Jackpot cards hit harder the fuller the chest."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import S, dmg, draw, grd

START = 3
BOUNTY = 3  # Coin for each foe that falls
PLUNDER, MISER_START = 5, 8  # the Plunderer and Miser twists
COIN_PRICE = 0.7  # a Coin, in damage points at level 1
SPEND_BONUS = 2.5  # a card that costs Coin gets this much more per Coin
EXPECTED_CHEST = 6.0


def _earn(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    s = gm.state(h)
    s["coin"] = int(s.get("coin", 0)) + int(e.get("n", 1))


def _invest(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    s = gm.state(h)
    n = min(int(s.get("coin", 0)), int(e.get("n", 1)))
    s["coin"] = int(s.get("coin", 0)) - n
    s["invested"] = int(s.get("invested", 0)) + n * 2


EFFECTS = {
    "earn": gm.Effect(lambda e, lv: COIN_PRICE * p(lv) * int(e.get("n", 1)), lambda e: f"Gain {e.get('n', 1)} Coin.", _earn),
    "invest": gm.Effect(lambda e, lv: 0.7 * COIN_PRICE * p(lv) * int(e.get("n", 1)),
                        lambda e: f"Invest up to {e.get('n', 1)} Coin: it comes back doubled next turn.", _invest),
}  # fmt: skip

G = "coin"
T = maker(G)


def earn(n: int, **kw: Any) -> dict[str, Any]:
    return {"do": "earn", "n": n, **kw}


RECIPES = [
    T("hired-blade", "Hired Blade", "attack", 1, "foe", [dmg()], coin=2, lane="bribe"),
    T("pocket-change", "Pocket Change", "attack", 1, "foe", [dmg(0.6), earn(2)], lane="invest"),
    T("bought-protection", "Bought Protection", "guard", 1, "self", [grd()], coin=2, lane="bribe"),
    T("tithe-collector", "Tithe Collector", "gambit", 1, "self", [earn(3), draw(1)], lane="invest"),
    T("venture", "Venture", "gambit", 0, "self", [{"do": "invest", "n": 3}], lane="invest"),
    T("gold-rush", "Gold Rush", "attack", 1, "foe", [dmg(0.4, scale={"of": "coin", "per": S(0.25)})], lane="jackpot"),
    T("bribe", "Bribe", "gambit", 0, "foe", [{"do": "status", "status": "frightened", "stacks": S(0.3)}], ("reach",), coin=2, lane="bribe"),
    T("mercenary-volley", "Mercenary Volley", "attack", 2, "all_foes", [dmg()], ("reach",), coin=4, rarity="uncommon", lane="bribe"),
    T("compound-interest", "Compound Interest", "gambit", 1, "self", [{"do": "invest", "n": 6}, draw(1)], rarity="uncommon", lane="invest"),
    T("golden-guard", "Golden Guard", "guard", 1, "self", [grd(0.4, scale={"of": "coin", "per": S(0.25)})], rarity="uncommon", lane="jackpot"),
    T("plunder", "Plunder", "attack", 1, "foe", [dmg(0.7), earn(2, **{"if": "foe_unguarded"})], rarity="uncommon", lane="invest"),
    T("bought-time", "Bought Time", "gambit", 0, "self", [{"do": "action", "n": 1}, grd(0.2)], ("fade",), coin=1, rarity="uncommon", lane="bribe"),
    T("jackpot", "Jackpot", "attack", 2, "foe", [dmg(0.4, scale={"of": "coin", "per": S(0.4)})], rarity="rare", lane="jackpot"),
    T("kings-army", "King's Army", "attack", 2, "all_foes", [dmg(), grd(0.4)], ("reach",), coin=6, rarity="rare", lane="bribe"),
    T("midas-touch", "Midas Touch", "technique", 1, "self", [earn(5), draw(1)], ("fade",), rarity="rare", lane="jackpot"),
]  # fmt: skip


class Coin(gm.Gimmick):
    id = G
    name = "Coin"
    resource = "Coin"
    blurb = ("A war chest for every fight: start with 3 Coin and earn 3 more for each foe that falls. Big cards "
             "cost Coin as well as Actions; Invest pays back double next turn; Jackpot cards grow with the chest.")  # fmt: skip
    widget = "counter"
    roles = ("support", "skirmisher", "hybrid")
    lanes = {"bribe": "Pay for power", "invest": "Grow the chest", "jackpot": "Hit with the whole chest"}
    twists = {"stipend": "Gain 1 Coin each turn", "plunderer": "Foes drop 5 Coin", "miser": "Start with 8 Coin"}
    starters = ("coin.hired-blade", "coin.pocket-change")
    effects = EFFECTS
    scales = {"coin": ("Coin in your chest", EXPECTED_CHEST)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(coin=MISER_START if gm.twist(h) == "miser" else START, invested=0)

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        s = gm.state(h)
        s["coin"] = int(s.get("coin", 0)) + int(s.get("invested", 0)) + (1 if gm.twist(h) == "stipend" else 0)
        s["invested"] = 0

    def foe_down(self, battle, h, foe) -> None:  # noqa: ANN001
        gm.state(h)["coin"] = int(gm.state(h).get("coin", 0)) + (PLUNDER if gm.twist(h) == "plunderer" else BOUNTY)

    def can_pay(self, h, card) -> tuple[bool, str]:  # noqa: ANN001
        need = int(card.get("coin", 0))
        return (True, "") if int(gm.state(h).get("coin", 0)) >= need else (False, f"Needs {need} Coin")

    def pay(self, battle, h, card) -> None:  # noqa: ANN001
        if card.get("coin"):
            gm.state(h)["coin"] = int(gm.state(h).get("coin", 0)) - int(card["coin"])

    def card_value(self, card, level) -> float:  # noqa: ANN001
        return -COIN_PRICE * SPEND_BONUS * p(level) * int(card.get("coin", 0))

    def card_text(self, card) -> list[str]:  # noqa: ANN001
        n = int(card.get("coin", 0))
        return [f"Also costs {n} Coin."] if n else []

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("coin", 0)) if of == "coin" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        s = gm.state(h)
        inv = int(s.get("invested", 0))
        return {"kind": "counter", "label": self.resource, "value": int(s.get("coin", 0)), "max": 30,
                "note": f"{inv} coming back next turn" if inv else f"+{BOUNTY} for each foe that falls"}  # fmt: skip

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        out = sum(1.5 * int(e.get("n", 1)) for e in card.get("effects", []) if e["do"] == "earn")
        return out - 0.4 * int(card.get("coin", 0))


gm.register(Coin())
