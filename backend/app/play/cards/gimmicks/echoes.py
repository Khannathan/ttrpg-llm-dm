"""Echoes: your Echo copies come back at three-quarter strength instead of half, Mirror cards
copy the last card you played, and Reverb cards grow with every echo you've played."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, scaled
from app.play.cards.recipes import S, dmg, draw, fx, grd, wrd

ECHO_BOOST = 1.5  # an echo's numbers are halved by the engine; this brings them to 3/4

G = "echoes"
T = maker(G)
MIRROR = fx("replay")

RECIPES = [
    T("resound", "Resound", "attack", 1, "foe", [dmg()], ("echo",), lane="echo"),
    T("mirror-image", "Mirror Image", "gambit", 1, "self", [MIRROR, grd(0.3)], lane="mirror"),
    T("ringing-guard", "Ringing Guard", "guard", 1, "self", [grd()], ("echo",), lane="echo"),
    T("reverb", "Reverb", "attack", 1, "foe", [dmg(0.4, scale={"of": "echoes", "per": S(0.3)})], lane="reverb"),
    T("double-take", "Double Take", "attack", 0, "foe", [dmg(0.6)], ("echo",), lane="echo"),
    T("reflection", "Reflection", "gambit", 0, "self", [MIRROR], ("fade",), lane="mirror"),
    T("harmonic-ward", "Harmonic Ward", "spell", 1, "self", [wrd(0.8)], ("echo",), lane="echo"),
    T("sonic-boom", "Sonic Boom", "attack", 2, "row", [dmg()], ("echo",), rarity="uncommon", lane="echo"),
    T("hall-of-mirrors", "Hall of Mirrors", "gambit", 1, "self", [MIRROR, grd(0.3)], rarity="uncommon", lane="mirror"),
    T("crescendo-echo", "Crescendo Echo", "guard", 1, "self", [grd(0.4, scale={"of": "echoes", "per": S(0.3)})], rarity="uncommon", lane="reverb"),
    T("rolling-thunder", "Rolling Thunder", "attack", 1, "foe", [dmg(0.8), draw(1)], ("echo",), rarity="uncommon", lane="reverb"),
    T("repeat-performance", "Repeat Performance", "attack", 1, "foe", [dmg(0.6), MIRROR], rarity="uncommon", lane="mirror"),
    T("endless-echo", "Endless Echo", "attack", 2, "all_foes", [dmg()], ("echo",), rarity="rare", lane="echo"),
    T("deafening-roar", "Deafening Roar", "attack", 2, "all_foes", [dmg(0.4, scale={"of": "echoes", "per": S(0.25)})], rarity="rare", lane="reverb"),
    T("perfect-mirror", "Perfect Mirror", "technique", 0, "self", [MIRROR, grd(0.5)], ("fade",), rarity="rare", lane="mirror"),
]  # fmt: skip


class Echoes(gm.Gimmick):
    id = G
    name = "Echoes"
    resource = "Echoes"
    blurb = ("Echo cards come back to your hand next turn as a copy at three-quarter strength that costs 1 less "
             "(others' echoes are half strength, full cost). Mirror cards copy the last card you played; Reverb cards grow with every echo you play.")  # fmt: skip
    widget = "slots"
    roles = ("caster", "support", "skirmisher")
    lanes = {"echo": "Everything happens twice", "mirror": "Copy your best card", "reverb": "Grow with every echo"}
    twists = {"resonance": "Echoes cost nothing", "chorus": "Echoes also give Guard", "feedback": "Echoes echo once more"}
    starters = ("echoes.resound", "echoes.mirror-image")
    scales = {"echoes": ("echo you've played this fight", 3.0)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(echoes=0)

    def boost(self, battle, h, kind, amount, card, target=None) -> int:  # noqa: ANN001
        if card and str(card.get("key", "")).startswith("echo:"):
            return scaled(amount, ECHO_BOOST)
        return amount

    def card_played(self, battle, h, card, rng) -> None:  # noqa: ANN001
        from app.play.cards import engine as eng
        from app.play.cards.gimmicks._common import guard, small

        if str(card.get("key", "")).startswith("echo:"):
            gm.state(h)["echoes"] = int(gm.state(h).get("echoes", 0)) + 1
            if gm.twist(h) == "chorus":
                guard(battle, h, small(h, 2))
            if gm.twist(h) == "feedback" and not card.get("_fed"):  # an echo echoes once more
                again = eng._echo(card)
                again["_fed"] = True
                again["name"] = card["name"]
                h.setdefault("next_hand", []).append(again)
        self._free(h)

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        self._free(h)

    def _free(self, h) -> None:  # noqa: ANN001
        """Echoes cost 1 less; with Resonance, nothing."""
        for c in h["hand"] + h.get("next_hand", []):
            if str(c.get("key", "")).startswith("echo:"):
                cost = int(c.get("cost", 0))
                c["_discount"] = max(int(c.get("_discount", 0)), cost if gm.twist(h) == "resonance" else min(1, cost))

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("echoes", 0)) if of == "echoes" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        return {"kind": "slots", "label": "Echoing next turn", "max": 10,
                "slots": [{"name": c["name"], "left": 1, "text": "returns next turn"} for c in h.get("next_hand") or []]}  # fmt: skip


gm.register(Echoes())
