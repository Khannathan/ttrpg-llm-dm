"""Command: a banner-bearer (a squire with its own HP and one Action a turn) fights at your
side. Orders send your whole side (the squire, companions, thralls) to strike your target
at once; Rally guards them all; Formation sends the banner-bearer to take the blows."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p, summon
from app.play.cards.recipes import S, draw, dmg, grd

SQUIRE_HP = 0.35  # of its commander's max HP
SQUIRE_STRIKE = 0.6  # of a 1-cost card
EXPECTED_ALLIES = 1.0


def _allies(battle, h) -> list[dict[str, Any]]:  # noqa: ANN001
    from app.play.cards import engine as eng

    return [f for f in eng.party(battle) if f["id"] != h["id"]]


def _order(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    if gm.twist(h) == "drillmaster":
        eng._draw(h, 1, rng, battle)
    for a in _allies(battle, h):
        for f in [x for x in aimed if x["side"] == "foe" and eng.alive(x)]:
            eng._hit(battle, a, f, int(e.get("amount", 1)), attack=True, card=card.get("name"))


def _rally(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    for a in eng.party(battle):
        a["guard"] = min(a["guard"] + int(e.get("amount", 1)), eng.DEFENSE_CAP * a["max_hp"])


def _formation(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    """The banner-bearer steps up and draws the foes' attacks until your next turn."""
    from app.play.cards import engine as eng
    from app.play.cards import statuses as st

    m = next((f for f in battle["fighters"] if f["id"] == gm.state(h).get("squire")), None)
    if m and eng.alive(m):
        st.add(m["statuses"], "taunting")
        eng.retarget_taunts(battle, m)
        eng._log(battle, "formation", actor=h["name"])


EFFECTS = {
    "order": gm.Effect(lambda e, lv: 1.0 * EXPECTED_ALLIES * int(e.get("amount", 1)),
                       lambda e: f"Order: each of your allies strikes the foe for {e.get('amount', 1)}.", _order, on_foe=True, damage=True),
    "rally": gm.Effect(lambda e, lv: 1.0 * (1 + EXPECTED_ALLIES) * int(e.get("amount", 1)) * 0.85,
                       lambda e: f"Rally: you and every ally gain {e.get('amount', 1)} Guard.", _rally),
    "formation": gm.Effect(lambda e, lv: 2.5 * p(lv), lambda e: "Formation: your banner-bearer steps up and draws the foes' attacks.", _formation),
}  # fmt: skip

G = "command"
T = maker(G)


def order(s: float = 1.0) -> dict[str, Any]:
    return {"do": "order", "amount": S(s)}


def rally(s: float = 1.0) -> dict[str, Any]:
    return {"do": "rally", "amount": S(s)}


RECIPES = [
    T("charge", "Charge!", "technique", 1, "foe", [order()], ("reach",), lane="orders"),
    T("hold-fast", "Hold Fast", "guard", 1, "all_allies", [rally()], lane="rally"),
    T("lead-from-the-front", "Lead from the Front", "attack", 1, "foe", [dmg(0.5), order(0.5)], lane="orders"),
    T("shield-wall", "Shield Wall", "guard", 1, "self", [grd(0.5), rally(0.5)], lane="rally"),
    T("fall-back", "Fall Back", "technique", 0, "self", [{"do": "formation"}, grd(0.3)], lane="formation"),
    T("focus-fire", "Focus Fire", "technique", 0, "foe", [order(0.8)], ("reach",), lane="orders"),
    T("muster", "Muster", "gambit", 1, "self", [rally(0.5), draw(1)], lane="rally"),
    T("pincer", "Pincer", "technique", 2, "row", [order()], ("reach",), rarity="uncommon", lane="orders"),
    T("rotate-lines", "Rotate the Lines", "technique", 1, "self", [{"do": "formation"}, rally(0.6)], rarity="uncommon", lane="formation"),
    T("war-banner", "War Banner", "guard", 2, "all_allies", [rally(), draw(1)], rarity="uncommon", lane="rally"),
    T("coordinated-strike", "Coordinated Strike", "attack", 1, "foe", [dmg(0.6), order(0.6)], ("reach",), rarity="uncommon", lane="orders"),
    T("rearguard", "Rearguard", "guard", 1, "self", [{"do": "formation"}, grd(0.7)], rarity="uncommon", lane="formation"),
    T("total-war", "Total War", "technique", 2, "all_foes", [order()], ("reach",), rarity="rare", lane="orders"),
    T("last-bastion", "Last Bastion", "guard", 2, "all_allies", [rally(), rally(0.5)], rarity="rare", lane="rally"),
    T("grand-strategy", "Grand Strategy", "technique", 1, "self", [{"do": "formation"}, rally(0.5), draw(2)], ("fade",), rarity="rare", lane="formation"),
]  # fmt: skip


class Command(gm.Gimmick):
    id = G
    name = "Command"
    resource = "Command"
    blurb = ("A banner-bearer with its own HP fights at your side. Orders send your whole side (the banner-"
             "bearer, companions, any minions) to strike your target at once; Rally guards everyone; Formation puts the banner-bearer in front.")  # fmt: skip
    widget = "minion"
    roles = ("support", "martial", "hybrid")
    lanes = {"orders": "Strike together", "rally": "Shield everyone", "formation": "Let the banner-bearer take the blows"}
    twists = {"standard": "The banner-bearer gives everyone 1 Might", "veteran": "A tougher banner-bearer", "drillmaster": "Orders also draw a card"}
    starters = ("command.charge", "command.hold-fast")
    effects = EFFECTS
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        from app.play.cards import catalog as cat

        level = int(h.get("level", 1))
        tough = 1.5 if gm.twist(h) == "veteran" else 1.0
        hp = max(4, round(h["max_hp"] * SQUIRE_HP * tough))
        strike = max(1, round(cat.budget(1, level) * SQUIRE_STRIKE * tough))
        deck = [cat.card("squire:strike", "Banner Strike", "attack", 1, "foe", [{"do": "damage", "amount": strike}], source="command")
                for _ in range(3)]  # fmt: skip
        m = summon(battle, h, "squire", "Banner-bearer", hp, deck, rng)
        gm.state(h).update(squire=m["id"])
        if gm.twist(h) == "standard":  # the banner lifts every heart
            from app.play.cards import engine as eng
            from app.play.cards.gimmicks._common import status

            for f in eng.party(battle):
                status(battle, f, "might", 1)

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        from app.play.cards import engine as eng

        m = next((f for f in battle["fighters"] if f["id"] == gm.state(h).get("squire")), None)
        allies = len([a for a in _allies(battle, h) if eng.alive(a)])
        return {"kind": "minion", "label": f"Allies ready: {allies}", "name": m["name"] if m else "",
                "hp": m["hp"] if m else 0, "max_hp": m["max_hp"] if m else 0, "rank": 0, "fallen": not (m and eng.alive(m))}  # fmt: skip

    def estimate(self, battle, h, e) -> int:  # noqa: ANN001
        return int(e.get("amount", 1)) * len(_allies(battle, h)) if e["do"] == "order" else 0


gm.register(Command())
