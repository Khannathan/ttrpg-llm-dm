"""Bulwark: your Guard doesn't fall away as your turn starts; half of it stays. Bash cards
hit for the Guard you hold; Reflect cards send part of each blow back."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import S, dmg, draw, grd, wrd

KEEP = 0.5
REFLECT_PRICE = 2.5  # per point reflected, at level 1, over the foes' phase
SYNERGY_TAX = 1.0


def _reflect(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    s = gm.state(h)
    s["reflect"] = int(s.get("reflect", 0)) + int(e.get("n", 1))


EFFECTS = {
    "reflect": gm.Effect(lambda e, lv: REFLECT_PRICE * int(e.get("n", 1)),
                         lambda e: f"Until your next turn, each foe that hits you takes {e.get('n', 1)} damage back.", _reflect),
}  # fmt: skip

G = "bulwark"
T = maker(G)


def bash(s: float = 1.0, per: float = 0.5) -> dict[str, Any]:
    return dmg(s, scale={"of": "guard", "per": S(per)})


def reflect(s: float = 1.0) -> dict[str, Any]:
    return {"do": "reflect", "n": S(s)}


RECIPES = [
    T("raise-the-wall", "Raise the Wall", "guard", 1, "self", [grd()], lane="fortress"),
    T("shield-bash", "Shield Bash", "attack", 1, "foe", [bash(0.3, 0.12)], lane="bash"),
    T("thorned-shield", "Thorned Shield", "guard", 1, "self", [grd(0.6), reflect(0.25)], lane="reflect"),
    T("stone-skin", "Stone Skin", "guard", 2, "self", [grd()], lane="fortress"),
    T("ram", "Ram", "attack", 1, "foe", [dmg(0.8), {"do": "shove"}], lane="bash"),
    T("mirror-shield", "Mirror Shield", "guard", 1, "self", [reflect(0.6)], lane="reflect"),
    T("brace-for-it", "Brace for It", "guard", 0, "self", [grd()], lane="fortress"),
    T("tower-shield", "Tower Shield", "guard", 2, "self", [grd(), wrd(0.3)], rarity="uncommon", lane="fortress"),
    T("crushing-weight", "Crushing Weight", "attack", 2, "foe", [bash(0.3, 0.2)], rarity="uncommon", lane="bash"),
    T("spiked-bulwark", "Spiked Bulwark", "guard", 1, "self", [grd(0.5), reflect(0.4)], rarity="uncommon", lane="reflect"),
    T("shield-wall-charge", "Shield Charge", "attack", 2, "row", [bash(0.3, 0.1)], rarity="uncommon", lane="bash"),
    T("hold-the-gate", "Hold the Gate", "guard", 1, "self", [grd(0.7), draw(1)], ("taunt",), rarity="uncommon", lane="fortress"),
    T("unbreakable", "Unbreakable", "guard", 2, "self", [grd(), reflect(0.4)], rarity="rare", lane="reflect"),
    T("earthshaker", "Earthshaker", "attack", 2, "all_foes", [bash(0.3, 0.12)], rarity="rare", lane="bash"),
    T("living-fortress", "Living Fortress", "technique", 1, "self", [grd(0.6), wrd(0.4), draw(1)], ("fade",), rarity="rare", lane="fortress"),
]  # fmt: skip


class Bulwark(gm.Gimmick):
    id = G
    name = "Bulwark"
    resource = "Guard"
    blurb = ("Half your Guard stays when your turn starts instead of falling away, so it piles up. Bash cards "
             "hit for the Guard you hold; Reflect cards send part of each blow back.")  # fmt: skip
    widget = "meter"
    roles = ("martial", "support", "hybrid")
    lanes = {"fortress": "Pile Guard sky-high", "bash": "Hit with your shield", "reflect": "Make them pay for every blow"}
    twists = {"keep-all": "All your Guard stays", "rampart": "As your turn ends, allies gain a quarter of your Guard", "spikes": "Reflect 1 always"}
    starters = ("bulwark.raise-the-wall", "bulwark.shield-bash")
    effects = EFFECTS
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(reflect=0)

    def keep_guard(self, battle, h) -> int:  # noqa: ANN001
        return h["guard"] if gm.twist(h) == "keep-all" else int(h["guard"] * KEEP)

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        gm.state(h)["reflect"] = 0

    def hit_taken(self, battle, h, src, lost, broke) -> None:  # noqa: ANN001
        from app.play.cards import engine as eng

        n = max(int(gm.state(h).get("reflect", 0)), 1 if gm.twist(h) == "spikes" else 0)
        if n and eng.alive(src):
            eng._hit(battle, h, src, n, attack=False, label="reflect")

    def end_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        if gm.twist(h) == "rampart" and h["guard"] >= 4:  # your wall covers your friends
            from app.play.cards import engine as eng
            from app.play.cards.gimmicks._common import guard

            for f in eng.party(battle):
                if f["id"] != h["id"]:
                    guard(battle, f, h["guard"] // 4, by=h)

    def card_value(self, card, level) -> float:  # noqa: ANN001
        return SYNERGY_TAX * p(level)

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        from app.play.cards import engine as eng

        r = int(gm.state(h).get("reflect", 0))
        return {"kind": "meter", "label": self.resource, "value": h["guard"], "max": int(eng.DEFENSE_CAP * h["max_hp"]),
                "note": "Half stays next turn" + (f" · reflecting {r}" if r else "")}  # fmt: skip


gm.register(Bulwark())
