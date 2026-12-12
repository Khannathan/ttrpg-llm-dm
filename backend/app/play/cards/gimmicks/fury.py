"""Fury: gain Fury whenever a foe hurts you (2 more when it breaks your Guard). Rampage
cards spend it all; Taunt cards draw the blows that feed it."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import bump, maker, p
from app.play.cards.recipes import S, dmg, draw, grd

MAX_FURY = 12
BROKEN_BONUS = 2
EXPECTED_FURY = 4.0


ENDLESS_FLOOR = 2  # the Endless twist: Fury never drops below this


def _gain(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    bump(gm.state(h), "fury", int(e.get("n", 1)), MAX_FURY)


def _rampage(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    s = gm.state(h)
    fury, s["fury"] = int(s.get("fury", 0)), (ENDLESS_FLOOR if gm.twist(h) == "endless" else 0)
    for f in [x for x in aimed if x["side"] == "foe" and eng.alive(x)]:
        if fury:
            eng._hit(battle, h, f, fury * int(e.get("per", 1)), attack=True, card=card.get("name"))


EFFECTS = {
    "fury": gm.Effect(lambda e, lv: 1.1 * p(lv) * int(e.get("n", 1)), lambda e: f"Gain {e.get('n', 1)} Fury.", _gain),
    "rampage": gm.Effect(lambda e, lv: 0.8 * EXPECTED_FURY * float(e.get("per", 1)),
                         lambda e: f"Rampage: deal {e.get('per', 1)} damage for each Fury you have, then lose it all.",
                         _rampage, on_foe=True, damage=True),
}  # fmt: skip

G = "fury"
T = maker(G)


def rampage(s: float = 1.0) -> dict[str, Any]:
    return {"do": "rampage", "per": S(s)}


def rage(n: int) -> dict[str, Any]:
    return {"do": "fury", "n": n}


RECIPES = [
    T("bloodied-roar", "Bloodied Roar", "guard", 1, "self", [grd(0.6), rage(1)], ("taunt",), lane="taunt"),
    T("rampage", "Rampage", "attack", 1, "foe", [rampage()], lane="rampage"),
    T("grit-teeth", "Grit Teeth", "guard", 1, "self", [grd()], lane="retaliate"),
    T("lash-out", "Lash Out", "attack", 1, "foe", [dmg(0.5, scale={"of": "fury", "per": S(0.2)})], lane="retaliate"),
    T("goad", "Goad", "guard", 0, "self", [grd(0.6)], ("taunt",), lane="taunt"),
    T("seething", "Seething", "gambit", 1, "self", [rage(2), draw(1)], lane="rampage"),
    T("vengeful-strike", "Vengeful Strike", "attack", 1, "foe", [dmg(0.6), dmg(0.6, **{"if": "wounded"})], lane="retaliate"),
    T("wild-rampage", "Wild Rampage", "attack", 2, "row", [rampage()], rarity="uncommon", lane="rampage"),
    T("thick-hide", "Thick Hide", "guard", 1, "self", [grd(0.7), rage(1)], rarity="uncommon", lane="taunt"),
    T("answer-in-kind", "Answer in Kind", "attack", 1, "foe", [grd(0.3), dmg(0.6, **{"if": "foe_attacking"}), rage(1)], rarity="uncommon", lane="retaliate"),
    T("war-cry", "War Cry", "technique", 1, "all_foes", [rage(2), grd(0.4)], ("taunt", "reach"), rarity="uncommon", lane="taunt"),
    T("boiling-blood", "Boiling Blood", "gambit", 0, "self", [rage(3)], ("fade",), hp=3, rarity="uncommon", lane="rampage"),
    T("berserk", "Berserk", "attack", 2, "all_foes", [rampage()], rarity="rare", lane="rampage"),
    T("unstoppable", "Unstoppable", "guard", 2, "self", [grd(0.5, scale={"of": "fury", "per": S(0.3)})], ("taunt",), rarity="rare", lane="taunt"),
    T("red-mist", "Red Mist", "attack", 1, "foe", [dmg(0.4, scale={"of": "fury", "per": S(0.35)})], rarity="rare", lane="retaliate"),
]  # fmt: skip


class Fury(gm.Gimmick):
    id = G
    name = "Fury"
    resource = "Fury"
    blurb = ("Every blow that hurts you adds 1 Fury, and 2 more when a blow breaks your Guard. Rampage "
             "cards spend it all for a huge hit; Taunt cards pull the foes onto you to feed it.")  # fmt: skip
    widget = "counter"
    roles = ("martial", "hybrid")
    lanes = {"retaliate": "Hit back harder the more you're hurt", "rampage": "Store Fury and spend it big",
             "taunt": "Draw every blow onto yourself"}  # fmt: skip
    twists = {"thorns": "Foes that hit you take 1 damage per Fury", "endless": "Fury never drops below 2",
              "bloodlust": "A foe falling gives 2 Fury"}  # fmt: skip
    starters = ("fury.bloodied-roar", "fury.rampage")
    effects = EFFECTS
    scales = {"fury": ("Fury you have", EXPECTED_FURY)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(fury=ENDLESS_FLOOR if gm.twist(h) == "endless" else 0)

    def hit_taken(self, battle, h, src, lost, broke) -> None:  # noqa: ANN001
        if lost or broke:
            bump(gm.state(h), "fury", (1 if lost else 0) + (BROKEN_BONUS if broke else 0), MAX_FURY)
        fury = int(gm.state(h).get("fury", 0))
        if gm.twist(h) == "thorns" and fury and battle["status"] == "active":
            from app.play.cards import engine as eng

            if eng.alive(src):
                eng._lose(battle, src, fury, "thorns")

    def foe_down(self, battle, h, foe) -> None:  # noqa: ANN001
        if gm.twist(h) == "bloodlust":
            bump(gm.state(h), "fury", 2, MAX_FURY)

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("fury", 0)) if of == "fury" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        return {"kind": "counter", "label": self.resource, "value": int(gm.state(h).get("fury", 0)), "max": MAX_FURY,
                "note": "Grows when you're hurt"}  # fmt: skip

    def estimate(self, battle, h, e) -> int:  # noqa: ANN001
        return int(gm.state(h).get("fury", 0)) * int(e.get("per", 1)) if e["do"] == "rampage" else 0

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        fury = int(gm.state(h).get("fury", 0))
        if any(e["do"] == "rampage" for e in card.get("effects", [])) and fury < 3:
            return -8.0
        return 0.0


gm.register(Fury())
