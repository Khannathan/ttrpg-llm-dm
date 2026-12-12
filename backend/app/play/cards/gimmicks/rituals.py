"""Rituals: cards begin rites that finish 1 to 3 turns later with a far bigger effect than a
card could have now. Hasten cards bring every rite closer."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import dmg, draw, grd, heal, sts, wrd

SHARE = {1: 0.7, 2: 0.55, 3: 0.45}  # what a rite finishing in n turns is worth, of its effects
MAX_RITES = 4


def _finish(battle, rng, h, rite) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    eng._log(battle, "rite", actor=h["name"], card=rite["name"])
    eng._trigger(battle, rng, h, {"name": "", "uid": ""}, rite["effects"])
    s = gm.state(h)
    if gm.twist(h) == "echoing" and not s.get("echoed") and battle["status"] == "active":
        s["echoed"] = True  # the first rite each fight finishes twice
        eng._trigger(battle, rng, h, {"name": "", "uid": ""}, rite["effects"])
    if gm.twist(h) == "choir":
        from app.play.cards.gimmicks._common import guard, small

        guard(battle, h, small(h, 3))


def _begin(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    import copy

    rites = gm.state(h).setdefault("rites", [])
    if len(rites) >= MAX_RITES:
        rites.pop(0)
    left = int(e.get("turns", 1))
    if gm.twist(h) == "blood-rite":  # a turn sooner, paid in blood (never lethal)
        from app.play.cards import engine as eng

        left = max(1, left - 1)
        eng._lose(battle, h, max(0, min(h["hp"] - 1, round(h["max_hp"] * 0.05))), "blood rite")
    rites.append({"name": card.get("name", ""), "left": left, "effects": copy.deepcopy(e.get("effects") or [])})


def _hasten(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    s = gm.state(h)
    keep = []
    for r in s.get("rites", []):
        r["left"] -= int(e.get("n", 1))
        if r["left"] <= 0:
            _finish(battle, rng, h, r)
        else:
            keep.append(r)
    s["rites"] = keep


def _text(e: dict[str, Any]) -> str:
    n = int(e.get("turns", 1))
    when = "At the start of your next turn" if n == 1 else f"In {n} turns"
    return f"Begin a rite. {when}: {gm.lower_first(gm.inner_text(e.get('effects') or []))}."


EFFECTS = {
    "ritual": gm.Effect(lambda e, lv: SHARE.get(int(e.get("turns", 1)), 0.5) * gm.inner_value(e.get("effects") or [], lv), _text, _begin),
    "hasten": gm.Effect(lambda e, lv: 2.5 * p(lv) * int(e.get("n", 1)),
                        lambda e: f"Every rite you've begun finishes {e.get('n', 1)} turn{'s' if int(e.get('n', 1)) != 1 else ''} sooner.",
                        _hasten),
}  # fmt: skip

G = "rituals"
T = maker(G)


def rite(turns: int, *effects: dict[str, Any]) -> dict[str, Any]:
    return {"do": "ritual", "turns": turns, "effects": list(effects)}


HASTEN = {"do": "hasten", "n": 1}

RECIPES = [
    T("rite-of-ruin", "Rite of Ruin", "spell", 1, "self", [rite(2, dmg())], lane="patience"),
    T("quickening", "Quickening", "gambit", 0, "self", [HASTEN], lane="hasten"),
    T("slow-curse", "Slow Curse", "spell", 1, "self", [rite(1, dmg(0.7), sts("frightened", 0.1))], lane="chain"),
    T("rite-of-stone", "Rite of Stone", "guard", 1, "self", [grd(0.5), rite(1, grd(0.6))], lane="patience"),
    T("long-incantation", "Long Incantation", "spell", 2, "self", [rite(3, dmg())], lane="patience"),
    T("chant", "Chant", "gambit", 1, "self", [HASTEN, draw(1)], lane="hasten"),
    T("rite-of-mending", "Rite of Mending", "spell", 1, "self", [rite(2, heal())], lane="patience"),
    T("chained-rite", "Chained Rite", "spell", 1, "self", [rite(1, dmg(0.5)), rite(2, dmg(0.5))], rarity="uncommon", lane="chain"),
    T("hurried-rite", "Hurried Rite", "attack", 1, "foe", [dmg(0.5), HASTEN], rarity="uncommon", lane="hasten"),
    T("rite-of-warding", "Rite of Warding", "spell", 1, "self", [rite(2, wrd())], rarity="uncommon", lane="patience"),
    T("drumbeat", "Drumbeat", "gambit", 1, "self", [{"do": "hasten", "n": 2}, draw(1)], ("fade",), rarity="uncommon", lane="hasten"),
    T("thrice-spoken", "Thrice Spoken", "spell", 2, "self", [rite(1, dmg(0.4)), rite(2, dmg(0.4)), rite(3, dmg(0.4))], rarity="uncommon", lane="chain"),
    T("great-working", "Great Working", "spell", 3, "self", [rite(3, dmg(), dmg())], rarity="rare", lane="patience"),
    T("cascade-of-rites", "Cascade of Rites", "spell", 1, "self", [rite(1, draw(2)), rite(2, dmg(0.6))], rarity="rare", lane="chain"),
    T("moment-of-truth", "Moment of Truth", "technique", 1, "self", [{"do": "hasten", "n": 3}], ("fade",), rarity="rare", lane="hasten"),
]  # fmt: skip


class Rituals(gm.Gimmick):
    id = G
    name = "Rituals"
    resource = "Rites"
    blurb = ("Your cards begin rites that finish 1 to 3 turns later, each far stronger than a card played "
             "now. Hasten cards bring every rite closer; a long fight is your friend.")  # fmt: skip
    widget = "slots"
    roles = ("caster", "support")
    lanes = {"patience": "Slow, huge rites", "hasten": "Finish rites early", "chain": "Many small rites in a row"}
    twists = {"choir": "Rites also give Guard when they finish", "blood-rite": "Rites finish a turn sooner but cost 5% of your HP to begin",
              "echoing": "The first rite each fight finishes twice"}  # fmt: skip
    starters = ("rituals.rite-of-ruin", "rituals.quickening")
    effects = EFFECTS
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(rites=[])

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        s = gm.state(h)
        keep = []
        for r in s.get("rites", []):
            r["left"] -= 1
            if r["left"] <= 0:
                if battle["status"] == "active":
                    _finish(battle, rng, h, r)
            else:
                keep.append(r)
        s["rites"] = keep

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        return {"kind": "slots", "label": self.resource, "max": MAX_RITES,
                "slots": [{"name": r["name"], "left": r["left"], "text": gm.inner_text(r["effects"])}
                          for r in gm.state(h).get("rites", [])]}  # fmt: skip

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        dos = [e["do"] for e in card.get("effects", [])]
        rites = gm.state(h).get("rites", [])
        if "hasten" in dos and not rites:
            return -8.0
        if "ritual" in dos:
            return 4.0 + 2.0 * len([e for e in card["effects"] if e["do"] == "ritual"])  # the policy sees no damage now
        return 0.0


gm.register(Rituals())
