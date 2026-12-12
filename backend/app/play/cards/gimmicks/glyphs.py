"""Glyphs: inscribe up to 3 glyphs; each acts by itself at the end of your turn for 3 turns.
Unleash fires every glyph at once."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import dmg, draw, grd, heal, sts, wrd

SLOTS = 3
TURNS = 3
SHARE = 0.65  # per turn a glyph acts, of its effects' value


def _fire(battle, rng, h, g) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    eng._trigger(battle, rng, h, {"name": "", "uid": ""}, g["effects"])


def _inscribe(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    import copy

    from app.play.cards import engine as eng

    glyphs = gm.state(h).setdefault("glyphs", [])
    if len(glyphs) >= _slots(h):
        glyphs.pop(0)
    turns = int(e.get("turns", TURNS)) + (1 if gm.twist(h) == "lasting" else 0)
    glyphs.append({"name": card.get("name", ""), "left": turns, "effects": copy.deepcopy(e.get("effects") or [])})
    eng._log(battle, "glyph", actor=h["name"], card=card.get("name", ""))


def _slots(h: dict[str, Any]) -> int:
    return SLOTS + (1 if gm.twist(h) == "fourth" else 0)


def _unleash(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    if gm.twist(h) == "chain":
        from app.play.cards import engine as eng

        eng._draw(h, 1, rng, battle)
    for g in list(gm.state(h).get("glyphs", [])):
        if battle["status"] == "active":
            _fire(battle, rng, h, g)


def _text(e: dict[str, Any]) -> str:
    return (f"Inscribe a glyph: at the end of each of your next {int(e.get('turns', TURNS))} turns, "
            f"{gm.lower_first(gm.inner_text(e.get('effects') or []))}.")  # fmt: skip


EFFECTS = {
    "glyph": gm.Effect(lambda e, lv: SHARE * int(e.get("turns", TURNS)) * gm.inner_value(e.get("effects") or [], lv), _text, _inscribe),
    "unleash": gm.Effect(lambda e, lv: 3.5 * p(lv), lambda e: "Unleash: every glyph acts once now.", _unleash),
}  # fmt: skip

G = "glyphs"
T = maker(G)


def glyph(*effects: dict[str, Any], turns: int = TURNS) -> dict[str, Any]:
    return {"do": "glyph", "turns": turns, "effects": list(effects)}


UNLEASH = {"do": "unleash"}

RECIPES = [
    T("spark-glyph", "Spark Glyph", "spell", 1, "self", [glyph(dmg())], lane="spark"),
    T("ward-glyph", "Ward Glyph", "spell", 1, "self", [glyph(grd())], lane="ward"),
    T("unleash", "Unleash", "spell", 1, "self", [UNLEASH, draw(1)], lane="overload"),
    T("quick-sigil", "Quick Sigil", "spell", 0, "self", [glyph(dmg(), turns=2)], lane="spark"),
    T("binding-rune", "Binding Rune", "spell", 1, "self", [glyph(sts("restrained", 0.15))], lane="ward"),
    T("rune-strike", "Rune Strike", "attack", 1, "foe", [dmg(0.6), glyph(dmg(0.3), turns=2)], lane="spark"),
    T("mending-mark", "Mending Mark", "spell", 1, "self", [glyph(heal())], lane="ward"),
    T("overload", "Overload", "spell", 2, "self", [UNLEASH, UNLEASH, draw(1)], rarity="uncommon", lane="overload"),
    T("thunder-glyph", "Thunder Glyph", "spell", 2, "self", [glyph(dmg())], rarity="uncommon", lane="spark"),
    T("aegis-glyph", "Aegis Glyph", "spell", 1, "self", [glyph(wrd())], rarity="uncommon", lane="ward"),
    T("sigil-of-insight", "Sigil of Insight", "spell", 1, "self", [glyph(draw(1), grd(0.2), turns=2)], rarity="uncommon", lane="overload"),
    T("flash-inscription", "Flash Inscription", "gambit", 0, "self", [UNLEASH], ("fade",), rarity="uncommon", lane="overload"),
    T("grand-glyph", "Grand Glyph", "spell", 2, "self", [glyph(dmg(), grd(0.5))], rarity="rare", lane="spark"),
    T("runic-cascade", "Runic Cascade", "spell", 1, "self", [UNLEASH, glyph(dmg(0.5), turns=2)], rarity="rare", lane="overload"),
    T("fortress-of-runes", "Fortress of Runes", "spell", 2, "self", [glyph(grd(), wrd(0.4))], rarity="rare", lane="ward"),
]  # fmt: skip


class Glyphs(gm.Gimmick):
    id = G
    name = "Glyphs"
    resource = "Glyphs"
    blurb = ("Inscribe up to 3 glyphs (a 4th replaces the oldest). Each acts by itself at the end of your "
             "turn for 3 turns. Unleash makes every glyph act once more, right now.")  # fmt: skip
    widget = "slots"
    roles = ("caster", "support", "hybrid")
    lanes = {"spark": "Glyphs that strike", "ward": "Glyphs that protect", "overload": "Fire them again and again"}
    twists = {"fourth": "A fourth glyph slot", "lasting": "Glyphs last 1 turn longer",
              "chain": "Unleash also draws a card"}  # fmt: skip
    starters = ("glyphs.spark-glyph", "glyphs.ward-glyph")
    effects = EFFECTS
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(glyphs=[])

    def end_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        s = gm.state(h)
        keep = []
        for g in s.get("glyphs", []):
            if battle["status"] == "active":
                _fire(battle, rng, h, g)
            g["left"] -= 1
            if g["left"] > 0:
                keep.append(g)
        s["glyphs"] = keep

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        return {"kind": "slots", "label": self.resource, "max": _slots(h),
                "slots": [{"name": g["name"], "left": g["left"], "text": gm.inner_text(g["effects"])}
                          for g in gm.state(h).get("glyphs", [])]}  # fmt: skip

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        dos = [e["do"] for e in card.get("effects", [])]
        n = len(gm.state(h).get("glyphs", []))
        if "unleash" in dos:
            return 3.0 * n - 6.0
        if "glyph" in dos:
            return 5.0 - (3.0 if n >= SLOTS else 0.0)
        return 0.0


gm.register(Glyphs())
