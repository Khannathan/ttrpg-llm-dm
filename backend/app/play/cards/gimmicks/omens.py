"""Omens: see what's coming. Foresee cards mark the top of your deck as Foretold (and clear
junk out of the way); a Foretold card hits and guards 40% harder when you play it. At the
start of each turn the next card on your deck is foretold by itself."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p, scaled
from app.play.cards.recipes import S, dmg, draw, grd

FORETOLD = 1.4
PER_CARD = 1.4  # a card foretold, in damage points at level 1


def _mark(h: dict[str, Any], n: int) -> int:
    top = h["draw"][:n]
    junk = [c for c in top if c["type"] == "junk"]
    rest = [c for c in top if c["type"] != "junk"]
    for c in rest:
        c["_foretold"] = True
    h["discard"].extend(junk)
    h["draw"] = rest + h["draw"][n:]
    return len(rest)


def _foresee(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    if len(h["draw"]) < int(e.get("n", 1)) and h["discard"]:  # reshuffle first, so there is something to see
        rng.shuffle(h["discard"])
        h["draw"].extend(h["discard"])
        h["discard"] = []
    n = _mark(h, int(e.get("n", 1)))
    gm.state(h)["seen"] = int(gm.state(h).get("seen", 0)) + n
    eng._log(battle, "foresee", actor=h["name"], n=n)


EFFECTS = {
    "foresee": gm.Effect(lambda e, lv: PER_CARD * p(lv) * int(e.get("n", 1)),
                         lambda e: f"Foresee {e.get('n', 1)}: the top {e.get('n', 1)} cards of your deck become Foretold (junk among them is discarded).",
                         _foresee),
}  # fmt: skip

G = "omens"
T = maker(G)


def see(n: int) -> dict[str, Any]:
    return {"do": "foresee", "n": n}


RECIPES = [
    T("read-the-signs", "Read the Signs", "gambit", 1, "self", [see(2), draw(1)], lane="scry"),
    T("prophetic-strike", "Prophetic Strike", "attack", 1, "foe", [dmg(0.7), see(1)], lane="prophecy"),
    T("glimpse", "Glimpse", "gambit", 0, "self", [see(2)], lane="scry"),
    T("omen-ward", "Omen Ward", "guard", 1, "self", [grd(0.7), see(1)], lane="prophecy"),
    T("stack-the-deck", "Stack the Deck", "gambit", 1, "self", [see(4)], lane="stack"),
    T("foreknowledge", "Foreknowledge", "attack", 1, "foe", [dmg(0.4, scale={"of": "seen", "per": S(0.12)})], lane="stack"),
    T("certain-blow", "Certain Blow", "attack", 2, "foe", [dmg()], lane="prophecy"),
    T("star-chart", "Star Chart", "gambit", 1, "self", [see(1), draw(1), grd(0.4)], rarity="uncommon", lane="scry"),
    T("fated-guard", "Fated Guard", "guard", 2, "self", [grd(), see(2)], rarity="uncommon", lane="prophecy"),
    T("inevitability", "Inevitability", "attack", 1, "row", [dmg(0.8)], rarity="uncommon", lane="prophecy"),
    T("open-the-eye", "Open the Eye", "technique", 0, "self", [see(4)], ("fade",), rarity="uncommon", lane="stack"),
    T("weave-of-fate", "Weave of Fate", "guard", 1, "self", [grd(0.4, scale={"of": "seen", "per": S(0.12)})], rarity="uncommon", lane="stack"),
    T("prophecy-fulfilled", "Prophecy Fulfilled", "attack", 2, "all_foes", [dmg(0.8), see(2)], rarity="rare", lane="prophecy"),
    T("all-seeing", "All-Seeing", "gambit", 1, "self", [see(6), draw(1)], ("fade",), rarity="rare", lane="scry"),
    T("doom-foretold", "Doom Foretold", "attack", 1, "foe", [dmg(0.5, scale={"of": "seen", "per": S(0.18)})], rarity="rare", lane="stack"),
]  # fmt: skip


class Omens(gm.Gimmick):
    id = G
    name = "Omens"
    resource = "Omens"
    blurb = ("Foresee cards mark the top of your deck as Foretold and clear junk away. A Foretold card hits "
             "and guards 40% harder when you play it. Each turn, the next card on your deck is foretold by itself.")  # fmt: skip
    widget = "peek"
    roles = ("caster", "support", "skirmisher")
    lanes = {"scry": "See deep and draw well", "prophecy": "Make big cards Foretold", "stack": "Count every card you've seen"}
    twists = {"clear-sight": "Foretold cards cost 1 less", "dread": "Foretold attacks also Frighten",
              "second-sight": "Two cards foretold each turn"}  # fmt: skip
    starters = ("omens.read-the-signs", "omens.prophetic-strike")
    effects = EFFECTS
    scales = {"seen": ("card you've foreseen this fight", 5.0)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(seen=0)

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        n = 2 if gm.twist(h) == "second-sight" else 1
        gm.state(h)["seen"] = int(gm.state(h).get("seen", 0)) + _mark(h, n)
        if gm.twist(h) == "clear-sight":
            for c in h["draw"][:n] + h["hand"]:
                if c.get("_foretold") and int(c.get("cost", 0)) > 0:
                    c["_discount"] = 1

    def boost(self, battle, h, kind, amount, card, target=None) -> int:  # noqa: ANN001
        if card and card.get("_foretold") and kind in ("damage", "guard"):
            if kind == "damage" and gm.twist(h) == "dread" and target is not None and target["side"] == "foe":
                from app.play.cards.gimmicks._common import status

                status(battle, target, "frightened", 1)
            return scaled(amount, FORETOLD)
        return amount

    def card_played(self, battle, h, card, rng) -> None:  # noqa: ANN001
        card.pop("_foretold", None)
        for pile in ("discard", "faded", "draw"):
            for c in h[pile]:
                if c.get("uid") == card.get("uid"):
                    c.pop("_foretold", None)

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("seen", 0)) if of == "seen" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        return {"kind": "peek", "label": "Next on your deck",
                "cards": [{"name": c["name"], "foretold": bool(c.get("_foretold"))} for c in h["draw"][:3]],
                "foretold_in_hand": sum(1 for c in h["hand"] if c.get("_foretold"))}  # fmt: skip

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        return 3.0 if card.get("_foretold") else 0.0


gm.register(Omens())
