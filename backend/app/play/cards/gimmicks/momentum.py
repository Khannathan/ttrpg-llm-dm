"""Momentum: each card of the same type as the one before it adds to a chain, and every
link makes your blows and Guard 10% stronger (up to +50%). A card of another type starts
the chain over; Pivot cards keep it going whatever their type."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p, scaled
from app.play.cards.recipes import S, dmg, draw, grd

PER_LINK = 0.15
CRESCENDO = 0.15  # the Crescendo twist's per link
MAX_LINKS = 5
EXPECTED_CHAIN = 2.0


def _keep(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    gm.state(h)["keep_chain"] = True


EFFECTS = {
    "keep_chain": gm.Effect(lambda e, lv: 1.5 * p(lv), lambda e: "Pivot: this card keeps your chain going, whatever its type.", _keep),
}

G = "momentum"
T = maker(G)
KEEP = {"do": "keep_chain"}

RECIPES = [
    T("rolling-strike", "Rolling Strike", "attack", 1, "foe", [dmg()], lane="attack"),
    T("braced-step", "Braced Step", "guard", 1, "self", [grd()], lane="guard"),
    T("pivot-strike", "Pivot Strike", "attack", 1, "foe", [dmg(0.7), KEEP], lane="mixed"),
    T("quick-cut", "Quick Cut", "attack", 0, "foe", [dmg()], lane="attack"),
    T("stand-firm", "Stand Firm", "guard", 0, "self", [grd()], lane="guard"),
    T("building-pressure", "Building Pressure", "attack", 1, "foe", [dmg(0.4, scale={"of": "chain", "per": S(0.35)})], lane="attack"),
    T("steady-guard", "Steady Guard", "guard", 1, "self", [grd(0.4, scale={"of": "chain", "per": S(0.35)})], lane="guard"),
    T("unbroken-assault", "Unbroken Assault", "attack", 2, "foe", [dmg(), draw(1)], rarity="uncommon", lane="attack"),
    T("iron-rhythm", "Iron Rhythm", "guard", 1, "self", [grd(0.7), draw(1)], rarity="uncommon", lane="guard"),
    T("seamless", "Seamless", "gambit", 0, "self", [KEEP, grd(0.4)], rarity="uncommon", lane="mixed"),
    T("shifting-weight", "Shifting Weight", "guard", 1, "self", [grd(0.7), KEEP], rarity="uncommon", lane="mixed"),
    T("avalanche", "Avalanche", "attack", 2, "row", [dmg(0.5, scale={"of": "chain", "per": S(0.3)})], rarity="uncommon", lane="attack"),
    T("unstoppable-force", "Unstoppable Force", "attack", 2, "all_foes", [dmg(0.8)], rarity="rare", lane="attack"),
    T("immovable-object", "Immovable Object", "guard", 2, "self", [grd(0.5, scale={"of": "chain", "per": S(0.45)})], rarity="rare", lane="guard"),
    T("flowing-form", "Flowing Form", "technique", 1, "foe", [dmg(0.6), grd(0.5), KEEP], rarity="rare", lane="mixed"),
]  # fmt: skip


class Momentum(gm.Gimmick):
    id = G
    name = "Momentum"
    resource = "Chain"
    blurb = ("Each card of the same type as the one before adds a link to your chain, and every link makes your "
             "blows and Guard 10% stronger (up to +50%). Another type starts over; Pivot cards keep it going.")  # fmt: skip
    widget = "counter"
    roles = ("martial", "skirmisher", "hybrid")
    lanes = {"attack": "Attack after attack", "guard": "Guard after guard", "mixed": "Pivot between them"}
    twists = {"carry": "Your chain carries into next turn", "crescendo": "+15% a link", "rhythm": "A 4th link draws a card"}
    starters = ("momentum.rolling-strike", "momentum.pivot-strike")
    effects = EFFECTS
    scales = {"chain": ("link in your chain", EXPECTED_CHAIN)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(chain=0, last_type=None)

    def boost(self, battle, h, kind, amount, card, target=None) -> int:  # noqa: ANN001
        if kind not in ("damage", "guard") or not card:
            return amount
        s = gm.state(h)
        links = int(s.get("chain", 0)) + (1 if card.get("type") == s.get("last_type") else 0)
        per = CRESCENDO if gm.twist(h) == "crescendo" else PER_LINK
        return scaled(amount, 1 + per * min(MAX_LINKS, links))

    def card_played(self, battle, h, card, rng) -> None:  # noqa: ANN001
        s = gm.state(h)
        if s.pop("keep_chain", False) or card["type"] == s.get("last_type"):
            s["chain"] = min(MAX_LINKS, int(s.get("chain", 0)) + 1)
            if gm.twist(h) == "rhythm" and s["chain"] == 3:  # the 4th card in a row
                from app.play.cards import engine as eng

                eng._draw(h, 1, rng, battle)
        else:
            s["chain"] = 0
        s["last_type"] = card["type"] if not any(e["do"] == "keep_chain" for e in card.get("effects", [])) else s.get("last_type") or card["type"]

    def end_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        if gm.twist(h) != "carry":
            gm.state(h).update(chain=0, last_type=None)

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("chain", 0)) if of == "chain" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        s = gm.state(h)
        c, t = int(s.get("chain", 0)), s.get("last_type")
        return {"kind": "counter", "label": self.resource, "value": c, "max": MAX_LINKS,
                "note": f"+{round(PER_LINK * 100 * c)}%; play another {t} to grow it" if t else "Starts with your first card"}  # fmt: skip

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        return 2.5 if card["type"] == gm.state(h).get("last_type") else 0.0


gm.register(Momentum())
