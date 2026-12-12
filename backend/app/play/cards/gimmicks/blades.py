"""Blades: cards make 0-cost Blade tokens in your hand (they Fade when played). Other cards
sharpen every Blade for the rest of the fight, or hit harder for each Blade you hold."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import S, dmg, draw, fx, grd

EXPECTED_BLADES = 4.0  # Blades still to be thrown after a Sharpen
EXPECTED_HELD = 2.0


def _sharpen(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    s = gm.state(h)
    s["sharp"] = int(s.get("sharp", 0)) + int(e.get("n", 1))


def _volley(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    """Throw every Blade in your hand at the target."""
    from app.play.cards import engine as eng

    blades = [c for c in h["hand"] if c.get("key") == "token:blade"]
    for c in blades:
        h["hand"].remove(c)
        h["faded"].append(c)
        for f in [x for x in aimed if x["side"] == "foe" and eng.alive(x)]:
            amount = int(next((x.get("amount", 0) for x in c["effects"] if x["do"] == "damage"), 0))
            eng._hit(battle, h, f, amount, attack=True, card=c["name"])


EFFECTS = {
    "sharpen": gm.Effect(lambda e, lv: 0.4 * EXPECTED_BLADES * int(e.get("n", 1)),
                         lambda e: f"Your Blades deal {e.get('n', 1)} more damage this fight.", _sharpen),
    "volley": gm.Effect(lambda e, lv: 0.3 * EXPECTED_HELD * 3.0 * p(lv),
                        lambda e: "Throw every Blade in your hand at the foe.", _volley, on_foe=True, damage=True),
}  # fmt: skip

G = "blades"
T = maker(G)


def blades(n: int, to: str = "hand") -> dict[str, Any]:
    return fx("create", card="blade", n=n, to=to)


RECIPES = [
    T("draw-steel", "Draw Steel", "gambit", 1, "self", [blades(2)], lane="storm"),
    T("whetstone", "Whetstone", "gambit", 1, "self", [{"do": "sharpen", "n": S(0.4)}, blades(1)], lane="sharpen"),
    T("knife-hand", "Knife Hand", "attack", 1, "foe", [dmg(0.6), blades(1)], lane="storm"),
    T("bladed-guard", "Bladed Guard", "guard", 1, "self", [grd(0.6), blades(1)], lane="storm"),
    T("fan-of-knives", "Fan of Knives", "attack", 1, "foe", [dmg(0.4, scale={"of": "blades", "per": S(0.35)})], lane="throw"),
    T("hidden-sheath", "Hidden Sheath", "gambit", 1, "self", [blades(1), grd(0.4), draw(1, **{"if": "first"})], lane="storm"),
    T("honed-edge", "Honed Edge", "attack", 1, "foe", [dmg(0.6), {"do": "sharpen", "n": S(0.2)}], lane="sharpen"),
    T("volley", "Volley", "attack", 1, "foe", [{"do": "volley"}, dmg(0.3)], ("reach",), rarity="uncommon", lane="throw"),
    T("blade-dance", "Blade Dance", "gambit", 2, "self", [blades(3), grd(0.3)], rarity="uncommon", lane="storm"),
    T("razor-wind", "Razor Wind", "attack", 1, "row", [dmg(0.4, scale={"of": "blades", "per": S(0.25)})], rarity="uncommon", lane="throw"),
    T("masterwork", "Masterwork", "technique", 1, "self", [{"do": "sharpen", "n": S(0.8)}], ("fade",), rarity="uncommon", lane="sharpen"),
    T("quiver-of-steel", "Quiver of Steel", "gambit", 1, "self", [blades(2, "draw"), blades(1)], rarity="uncommon", lane="storm"),
    T("thousand-cuts", "Thousand Cuts", "attack", 2, "all_foes", [{"do": "volley"}, dmg(0.4)], ("reach",), rarity="rare", lane="throw"),
    T("edge-of-perfection", "Edge of Perfection", "technique", 0, "self", [{"do": "sharpen", "n": S(0.5)}, blades(1)], ("fade",), rarity="rare", lane="sharpen"),
    T("storm-of-steel", "Storm of Steel", "gambit", 1, "self", [blades(2), draw(1), grd(0.3)], rarity="rare", lane="storm"),
]  # fmt: skip


class Blades(gm.Gimmick):
    id = G
    name = "Blades"
    resource = "Blades"
    blurb = ("Your cards make Blades: 0-cost attacks that Fade when played. Sharpen cards make every Blade "
             "hit harder for the rest of the fight; others hit harder for each Blade you hold, or throw them all.")  # fmt: skip
    widget = "counter"
    roles = ("skirmisher", "martial", "hybrid")
    lanes = {"storm": "Make Blades by the handful", "sharpen": "Make each Blade deadly", "throw": "Throw them all at once"}
    twists = {"poisoned": "Blades also Poison", "returning": "Blades come back once", "twin": "Make 1 more Blade each time"}
    starters = ("blades.draw-steel", "blades.knife-hand")
    effects = EFFECTS
    scales = {"blades": ("Blade in your hand", EXPECTED_HELD)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(sharp=0)

    def boost(self, battle, h, kind, amount, card, target=None) -> int:  # noqa: ANN001
        if kind == "damage" and card and card.get("key") == "token:blade":
            if gm.twist(h) == "poisoned" and target is not None and target["side"] == "foe":
                from app.play.cards.gimmicks._common import status

                status(battle, target, "poisoned", 1)
            return amount + int(gm.state(h).get("sharp", 0))
        return amount

    def card_played(self, battle, h, card, rng) -> None:  # noqa: ANN001
        from app.play.cards import blocks as blk
        from app.play.cards import catalog as cat
        from app.play.cards.gimmicks._common import hand_card

        if gm.twist(h) == "returning" and card.get("key") == "token:blade" and not card.get("_returned"):
            back = cat.copy_card(card)
            back["_returned"] = True  # once
            hand_card(h, back)
        if gm.twist(h) == "twin" and any(e.get("do") == "create" and e.get("card") == "blade" for e in card.get("effects", [])):
            hand_card(h, blk.token("blade", int(h.get("level", 1))))

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return sum(1 for c in h["hand"] if c.get("key") == "token:blade") if of == "blades" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        held = self.count(battle, h, "blades")
        sharp = int(gm.state(h).get("sharp", 0))
        return {"kind": "counter", "label": "Blades in hand", "value": held, "max": 10,
                "note": f"Sharpened +{sharp}" if sharp else "Not sharpened yet"}  # fmt: skip

    def estimate(self, battle, h, e) -> int:  # noqa: ANN001
        if e["do"] != "volley":
            return 0
        sharp = int(gm.state(h).get("sharp", 0))
        return sum(int(next((x.get("amount", 0) for x in c["effects"] if x["do"] == "damage"), 0)) + sharp
                   for c in h["hand"] if c.get("key") == "token:blade")  # fmt: skip

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        held = self.count(battle, h, "blades")
        dos = {e["do"] for e in card.get("effects", [])}
        if "volley" in dos and held < 2:
            return -6.0
        if card.get("key") == "token:blade" and any("sharpen" in {e["do"] for e in c.get("effects", [])} for c in h["hand"]):
            return -3.0  # sharpen first
        return 0.0


gm.register(Blades())
