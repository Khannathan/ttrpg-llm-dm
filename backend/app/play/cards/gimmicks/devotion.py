"""Devotion: cards that help your side (Ward, healing, anything aimed at allies) and
Prayer cards build Devotion. At 12 you enter Radiance: your next 3 cards happen twice."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import S, dmg, draw, grd, heal, wrd

FULL = 12
RADIANT_CARDS = 3
PRAYER_PRICE = 1.0
HELPFUL = ("ward", "heal", "cleanse")


def _pray(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    s = gm.state(h)
    if not s.get("radiant"):
        s["devotion"] = min(FULL, int(s.get("devotion", 0)) + int(e.get("n", 1)))


def _martyr(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    """Take HP from yourself and give twice as much to the most hurt ally."""
    from app.play.cards import engine as eng

    allies = [f for f in eng.party(battle) if f["id"] != h["id"] and f["hp"] < f["max_hp"]]
    n = min(int(e.get("amount", 1)), h["hp"] - 1)
    if not allies or n <= 0:
        return
    to = min(allies, key=lambda f: f["hp"] / max(1, f["max_hp"]))
    eng._lose(battle, h, n, "price")
    healed = min(n * 2, to["max_hp"] - to["hp"])
    to["hp"] += healed
    eng._log(battle, "heal", actor=h["name"], target=to["name"], amount=healed)


EFFECTS = {
    "pray": gm.Effect(lambda e, lv: PRAYER_PRICE * p(lv) * int(e.get("n", 1)), lambda e: f"Gain {e.get('n', 1)} Devotion.", _pray),
    "martyr": gm.Effect(lambda e, lv: 0.9 * int(e.get("amount", 1)),
                        lambda e: f"Lose up to {e.get('amount', 1)} HP; your most hurt ally heals twice that.", _martyr),
}  # fmt: skip

G = "devotion"
T = maker(G)


def pray(n: int) -> dict[str, Any]:
    return {"do": "pray", "n": n}


RECIPES = [
    T("prayer", "Prayer", "spell", 1, "ally", [heal(0.5), pray(2)], lane="prayer"),
    T("smite", "Smite", "attack", 1, "foe", [dmg(0.7), pray(1)], lane="radiance"),
    T("shield-of-faith", "Shield of Faith", "guard", 1, "ally", [grd()], lane="prayer"),
    T("vigil", "Vigil", "guard", 0, "self", [grd(0.6)], lane="prayer"),
    T("litany", "Litany", "spell", 1, "self", [pray(3), draw(1)], lane="radiance"),
    T("blessed-ward", "Blessed Ward", "spell", 1, "all_allies", [wrd(0.6)], lane="prayer"),
    T("self-sacrifice", "Self-Sacrifice", "spell", 0, "self", [{"do": "martyr", "amount": S(0.7)}, pray(1)], lane="martyr"),
    T("holy-light", "Holy Light", "spell", 2, "all_allies", [heal(0.7)], rarity="uncommon", lane="prayer"),
    T("radiant-strike", "Radiant Strike", "attack", 1, "foe", [dmg(0.4, scale={"of": "devotion", "per": S(0.2)})], rarity="uncommon", lane="radiance"),
    T("hymn", "Hymn", "spell", 1, "all_allies", [grd(0.6), pray(1)], rarity="uncommon", lane="prayer"),
    T("bleeding-saint", "Bleeding Saint", "spell", 1, "self", [{"do": "martyr", "amount": S()}, grd(0.4)], rarity="uncommon", lane="martyr"),
    T("fervour", "Fervour", "gambit", 0, "self", [pray(4)], ("fade",), rarity="uncommon", lane="radiance"),
    T("halo", "Halo", "spell", 2, "all_allies", [wrd(0.6), heal(0.4)], rarity="rare", lane="prayer"),
    T("judgement-day", "Judgement Day", "attack", 2, "all_foes", [dmg(0.8), pray(2)], rarity="rare", lane="radiance"),
    T("martyrdom", "Martyrdom", "spell", 1, "self", [{"do": "martyr", "amount": S(0.8)}, pray(3)], ("fade",), rarity="rare", lane="martyr"),
]  # fmt: skip


class Devotion(gm.Gimmick):
    id = G
    name = "Devotion"
    resource = "Devotion"
    blurb = ("Every card that helps your side (Ward, healing, or aimed at an ally) adds 1 Devotion, "
             "and Prayers add more. At 12 you enter Radiance: your next 3 cards happen twice.")  # fmt: skip
    widget = "meter"
    roles = ("support", "caster", "hybrid")
    lanes = {"prayer": "Keep your friends standing", "radiance": "Reach Radiance fast", "martyr": "Bleed for your allies"}
    twists = {"choir": "Radiance also heals the party", "zeal": "Radiance lasts 4 cards", "penance": "Being hit adds Devotion"}
    starters = ("devotion.prayer", "devotion.smite")
    effects = EFFECTS
    scales = {"devotion": ("Devotion you have", 5.0)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(devotion=0, radiant=0)

    def extra_plays(self, battle, h, card) -> int:  # noqa: ANN001
        return 1 if int(gm.state(h).get("radiant", 0)) > 0 and card["type"] != "junk" else 0

    def card_played(self, battle, h, card, rng) -> None:  # noqa: ANN001
        from app.play.cards import engine as eng

        s = gm.state(h)
        if s.get("radiant"):
            s["radiant"] = int(s["radiant"]) - 1
            return
        helps = card["target"] in ("ally", "all_allies") or any(e["do"] in HELPFUL for e in card.get("effects", []))
        if helps:
            s["devotion"] = min(FULL, int(s.get("devotion", 0)) + 1)
        if int(s.get("devotion", 0)) >= FULL:
            s["devotion"], s["radiant"] = 0, RADIANT_CARDS + (1 if gm.twist(h) == "zeal" else 0)
            eng._log(battle, "radiance", actor=h["name"])
            if gm.twist(h) == "choir":
                from app.play.cards.gimmicks._common import heal, small

                for f in [x for x in battle["fighters"] if x["side"] == "party" and eng.alive(x)]:
                    heal(battle, f, small(h, 3), by=h)

    def hit_taken(self, battle, h, src, lost, broke) -> None:  # noqa: ANN001
        s = gm.state(h)
        if gm.twist(h) == "penance" and lost and not s.get("radiant"):
            s["devotion"] = min(FULL, int(s.get("devotion", 0)) + 1)

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("devotion", 0)) if of == "devotion" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        s = gm.state(h)
        if s.get("radiant"):
            return {"kind": "meter", "label": self.resource, "value": FULL, "max": FULL,
                    "note": f"Radiance: your next {s['radiant']} card{'s' if int(s['radiant']) != 1 else ''} happen twice"}  # fmt: skip
        return {"kind": "meter", "label": self.resource, "value": int(s.get("devotion", 0)), "max": FULL, "note": f"Radiance at {FULL}"}

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        if gm.state(h).get("radiant"):
            return 0.3 * int(card.get("cost", 1)) * 4.0  # spend Radiance on the big cards
        return 0.0


gm.register(Devotion())
