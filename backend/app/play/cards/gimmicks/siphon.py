"""Siphon: a share of the damage your attacks deal heals you. Healing past full becomes
Vigor, and your next attack adds all your Vigor to its damage."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import S, dmg, draw, grd, heal

DRAIN_SHARE = 0.35
MAX_VIGOR_SHARE = 0.25  # of max HP
GLUTTONY_SHARE = 0.5
SYNERGY_TAX = 0.3


def _cap(h: dict[str, Any]) -> int:
    return int(h["max_hp"] * (GLUTTONY_SHARE if gm.twist(h) == "gluttony" else MAX_VIGOR_SHARE))


def _gain(h: dict[str, Any], n: int) -> None:
    room = h["max_hp"] - h["hp"]
    h["hp"] += min(room, n)
    if n > room:
        s = gm.state(h)
        before = int(s.get("vigor", 0))
        s["vigor"] = min(_cap(h), before + n - room)
        if gm.twist(h) == "surge":  # Vigor gained also comes as Guard
            from app.play.cards import engine as eng

            h["guard"] = min(h["guard"] + s["vigor"] - before, eng.DEFENSE_CAP * h["max_hp"])


def _transfer(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    """Heal: anything past full becomes Vigor."""
    _gain(h, int(e.get("amount", 1)))


def _share(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    """Give all your Vigor to the most hurt ally as healing."""
    from app.play.cards import engine as eng

    s = gm.state(h)
    v, s["vigor"] = int(s.get("vigor", 0)), 0
    allies = [f for f in eng.party(battle) if f["hp"] < f["max_hp"]]
    if v and allies:
        to = min(allies, key=lambda f: f["hp"] / max(1, f["max_hp"]))
        healed = min(v, to["max_hp"] - to["hp"])
        to["hp"] += healed
        eng._log(battle, "heal", actor=h["name"], target=to["name"], amount=healed)


EFFECTS = {
    "siphon_heal": gm.Effect(lambda e, lv: 0.9 * int(e.get("amount", 1)),
                             lambda e: f"Heal {e.get('amount', 1)} HP; past full, it becomes Vigor.", _transfer),
    "share_vigor": gm.Effect(lambda e, lv: 3.0 * p(lv), lambda e: "Give all your Vigor to your most hurt ally as healing.", _share),
}  # fmt: skip

G = "siphon"
T = maker(G)


def vig(s: float = 1.0) -> dict[str, Any]:
    return {"do": "siphon_heal", "amount": S(s)}


RECIPES = [
    T("drain-life", "Drain Life", "attack", 1, "foe", [dmg()], ("drain",), lane="drain"),
    T("gather-vigor", "Gather Vigor", "spell", 1, "self", [vig()], lane="vigor"),
    T("vampiric-touch", "Vampiric Touch", "spell", 1, "foe", [dmg(0.8)], ("reach",), lane="drain"),
    T("blood-tide", "Blood Tide", "attack", 2, "foe", [dmg()], ("drain",), lane="drain"),
    T("overflow", "Overflow", "spell", 0, "self", [vig(0.8)], ("fade",), lane="vigor"),
    T("vigorous-strike", "Vigorous Strike", "attack", 1, "foe", [dmg(0.7), vig(0.3)], lane="vigor"),
    T("life-link", "Life Link", "spell", 1, "ally", [{"do": "share_vigor"}, heal(0.3)], lane="share"),
    T("feast-of-souls", "Feast of Souls", "attack", 2, "all_foes", [dmg(0.8)], ("drain",), rarity="uncommon", lane="drain"),
    T("swelling-power", "Swelling Power", "spell", 1, "self", [vig(), draw(1)], rarity="uncommon", lane="vigor"),
    T("lifeblood-ward", "Lifeblood Ward", "guard", 1, "self", [grd(0.6), vig(0.4)], rarity="uncommon", lane="vigor"),
    T("communion", "Communion", "spell", 1, "all_allies", [heal(0.6)], rarity="uncommon", lane="share"),
    T("transfusion", "Transfusion", "spell", 0, "ally", [{"do": "share_vigor"}], ("fade",), rarity="uncommon", lane="share"),
    T("exsanguinate", "Exsanguinate", "attack", 2, "foe", [dmg(), vig(0.3)], ("drain", "pierce"), rarity="rare", lane="drain"),
    T("font-of-life", "Font of Life", "spell", 1, "all_allies", [heal(0.5), {"do": "share_vigor"}], rarity="rare", lane="share"),
    T("brimming", "Brimming", "technique", 1, "self", [vig(), vig(0.5)], ("fade",), rarity="rare", lane="vigor"),
]  # fmt: skip


class Siphon(gm.Gimmick):
    id = G
    name = "Siphon"
    resource = "Vigor"
    blurb = ("About a third of the damage your attacks deal heals you. Healing past full becomes Vigor, and your next "
             "attack adds all your Vigor to its damage.")  # fmt: skip
    widget = "meter"
    roles = ("martial", "caster", "support")
    lanes = {"drain": "Drain on every blow", "vigor": "Store Vigor for a huge hit", "share": "Pour it into your allies"}
    twists = {"gluttony": "Vigor can reach half your HP", "bloodbond": "Drain also heals an ally", "surge": "Vigor also adds Guard"}
    starters = ("siphon.drain-life", "siphon.gather-vigor")
    effects = EFFECTS
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(vigor=0)

    def dealt(self, battle, h, target, lost) -> None:  # noqa: ANN001
        n = int(lost * DRAIN_SHARE)
        if n:
            _gain(h, n)
        if n and gm.twist(h) == "bloodbond":  # the drink is shared with the most hurt ally
            from app.play.cards import engine as eng
            from app.play.cards.gimmicks._common import heal

            hurt = [f for f in eng.party(battle) if f["id"] != h["id"] and f["hp"] < f["max_hp"]]
            if hurt:
                heal(battle, min(hurt, key=lambda f: f["hp"] / max(1, f["max_hp"])), n, by=h)

    def boost(self, battle, h, kind, amount, card, target=None) -> int:  # noqa: ANN001
        s = gm.state(h)
        if kind == "damage" and int(s.get("vigor", 0)):
            v, s["vigor"] = int(s["vigor"]), 0
            return amount + v
        return amount

    def card_value(self, card, level) -> float:  # noqa: ANN001
        return SYNERGY_TAX * p(level)

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        v = int(gm.state(h).get("vigor", 0))
        return {"kind": "meter", "label": self.resource, "value": v, "max": max(1, _cap(h)),
                "note": f"Your next attack deals {v} more" if v else "Healing past full becomes Vigor"}  # fmt: skip


gm.register(Siphon())
