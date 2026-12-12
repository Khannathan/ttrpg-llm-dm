"""Verses: each Verse card you play in a row builds the Chorus (any other card breaks the
run, but keeps the Chorus). As your turn ends every ally gains Guard for the Chorus; a
Finale spends it all on one great effect."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import S, dmg, draw, grd, heal

MAX_CHORUS = 8
GUARD_PER = 1.0  # Guard per Chorus to every ally as your turn ends, at level 1
EXPECTED_CHORUS = 3.0


def _finale(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    s = gm.state(h)
    chorus, s["chorus"] = int(s.get("chorus", 0)), 0
    if not chorus:
        return
    n = chorus * int(e.get("per", 1))
    if e.get("as") == "heal":
        for f in eng.party(battle):
            healed = min(n, f["max_hp"] - f["hp"])
            f["hp"] += healed
            if healed:
                eng._log(battle, "heal", actor=h["name"], target=f["name"], amount=healed)
        return
    for f in [x for x in aimed if x["side"] == "foe" and eng.alive(x)]:
        eng._hit(battle, h, f, n, attack=True, card=card.get("name"))


EFFECTS = {
    "finale": gm.Effect(lambda e, lv: 0.8 * EXPECTED_CHORUS * float(e.get("per", 1)) * (1.5 if e.get("as") == "heal" else 1.0),
                        lambda e: f"Finale: {'every ally heals' if e.get('as') == 'heal' else 'deal'} {e.get('per', 1)} "
                        f"{'HP' if e.get('as') == 'heal' else 'damage'} for each Chorus, then the Chorus ends.",
                        _finale, on_foe=True, damage=True),
}  # fmt: skip

G = "verses"
T = maker(G)


def V(key: str, name: str, type_: str, cost: int, target: str, effects: list, kw=(), rarity="common", lane="chorus", **x):  # noqa: ANN001
    return T(key, name, type_, cost, target, effects, kw, rarity, lane, verse=True, **x)


def fin(s: float = 1.0, as_: str = "damage") -> dict[str, Any]:
    return {"do": "finale", "per": S(s), "as": as_}


RECIPES = [
    V("opening-verse", "Opening Verse", "spell", 1, "foe", [dmg(0.8)], ("reach",)),
    T("grand-finale", "Grand Finale", "attack", 1, "foe", [fin()], ("reach",), lane="finale"),
    V("rousing-verse", "Rousing Verse", "spell", 1, "all_allies", [grd(0.6)]),
    V("quick-refrain", "Quick Refrain", "spell", 0, "foe", [dmg(0.6)], ("reach",)),
    V("soothing-verse", "Soothing Verse", "spell", 1, "ally", [heal(0.8)]),
    T("discordant-note", "Discordant Note", "spell", 1, "foe", [dmg(0.6), {"do": "status", "status": "frightened", "stacks": S(0.15)}], ("reach",), lane="discord"),
    V("marching-song", "Marching Song", "spell", 1, "self", [draw(1), grd(0.4)]),
    T("encore", "Encore", "spell", 2, "all_foes", [fin(0.8)], ("reach",), rarity="uncommon", lane="finale"),
    T("hymn-of-healing", "Hymn of Healing", "spell", 1, "all_allies", [fin(0.7, "heal")], rarity="uncommon", lane="finale"),
    V("battle-hymn", "Battle Hymn", "spell", 1, "row", [dmg(0.6)], ("reach",), rarity="uncommon"),
    T("jarring-chord", "Jarring Chord", "spell", 1, "all_foes", [{"do": "status", "status": "blinded", "stacks": S(0.12)}], ("reach",), rarity="uncommon", lane="discord"),
    V("swelling-chorus", "Swelling Chorus", "spell", 1, "foe", [dmg(0.4, scale={"of": "chorus", "per": S(0.3)})], ("reach",), rarity="uncommon"),
    T("symphony", "Symphony", "spell", 3, "all_foes", [fin()], ("reach",), rarity="rare", lane="finale"),
    V("anthem", "Anthem", "spell", 1, "all_allies", [grd(0.4), draw(1)], rarity="rare"),
    T("cacophony", "Cacophony", "spell", 2, "all_foes", [dmg(0.6), {"do": "status", "status": "frightened", "stacks": S(0.15)}], ("reach",), rarity="rare", lane="discord"),
]  # fmt: skip


class Verses(gm.Gimmick):
    id = G
    name = "Verses"
    resource = "Chorus"
    blurb = ("Each Verse you play in a row adds 1 Chorus (any other card breaks the run but keeps the Chorus). "
             "As your turn ends every ally gains Guard for the Chorus; a Finale spends it on one great blow or a mass heal.")  # fmt: skip
    widget = "meter"
    roles = ("support", "caster", "hybrid")
    lanes = {"chorus": "Verses in a row", "finale": "Cash the Chorus in", "discord": "Unsettle the foes"}
    twists = {"ballad": "The Chorus also heals half as much as it guards", "war-song": "Filling the Chorus gives every ally Might 1", "canon": "A Verse after a Verse draws a card"}
    starters = ("verses.opening-verse", "verses.grand-finale")
    effects = EFFECTS
    scales = {"chorus": ("Chorus", EXPECTED_CHORUS)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(chorus=0, run=0)

    def card_played(self, battle, h, card, rng) -> None:  # noqa: ANN001
        s = gm.state(h)
        if card.get("verse"):
            s["run"] = int(s.get("run", 0)) + 1
            before = int(s.get("chorus", 0))
            s["chorus"] = min(MAX_CHORUS, before + min(2, int(s["run"])))
            if gm.twist(h) == "canon" and int(s["run"]) == 2:
                from app.play.cards import engine as eng

                eng._draw(h, 1, rng, battle)
            if gm.twist(h) == "war-song" and before < MAX_CHORUS <= int(s["chorus"]):
                from app.play.cards import engine as eng
                from app.play.cards.gimmicks._common import status

                for f in eng.party(battle):
                    status(battle, f, "might", 1)
        else:
            s["run"] = 0

    def end_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        from app.play.cards import engine as eng

        s = gm.state(h)
        s["run"] = 0
        n = round(int(s.get("chorus", 0)) * GUARD_PER * p(int(h.get("level", 1))))
        if n:
            for f in eng.party(battle):
                f["guard"] = min(f["guard"] + n, eng.DEFENSE_CAP * f["max_hp"])
                if gm.twist(h) == "ballad":
                    from app.play.cards.gimmicks._common import heal

                    heal(battle, f, max(1, n // 2), by=h)

    def card_value(self, card, level) -> float:  # noqa: ANN001
        return 0.5 * p(level) if card.get("verse") else 0.0  # a Verse also builds the Chorus

    def card_text(self, card) -> list[str]:  # noqa: ANN001
        return ["Verse."] if card.get("verse") else []

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("chorus", 0)) if of == "chorus" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        c = int(gm.state(h).get("chorus", 0))
        return {"kind": "meter", "label": self.resource, "value": c, "max": MAX_CHORUS,
                "note": f"Every ally gains {round(c * GUARD_PER * p(int(h.get('level', 1))))} Guard as your turn ends"}  # fmt: skip

    def estimate(self, battle, h, e) -> int:  # noqa: ANN001
        return int(gm.state(h).get("chorus", 0)) * int(e.get("per", 1)) if e["do"] == "finale" and e.get("as") != "heal" else 0

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        c = int(gm.state(h).get("chorus", 0))
        if any(e["do"] == "finale" for e in card.get("effects", [])) and c < 4:
            return -6.0
        return 2.0 if card.get("verse") else 0.0


gm.register(Verses())
