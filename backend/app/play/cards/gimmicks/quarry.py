"""Quarry: mark one foe as your Quarry; your blows on it hit 15% harder. When your Quarry
falls the mark jumps to the weakest foe left and you get an Action back."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p, scaled
from app.play.cards.recipes import dmg, draw, grd, sts

QUARRY_DAMAGE = 1.15
HUNT_PRICE = 2.0


def _hunt(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    foe = next((x for x in aimed if x["side"] == "foe" and eng.alive(x)), None)
    if foe:
        gm.state(h)["quarry"] = foe["id"]
        eng._log(battle, "quarry", actor=h["name"], target=foe["name"])
        if gm.twist(h) == "pack-leader":  # the pack closes in: knocked prone, every blow lands harder
            from app.play.cards.gimmicks._common import status

            status(battle, foe, "prone", 1)


EFFECTS = {
    "hunt": gm.Effect(lambda e, lv: HUNT_PRICE * p(lv), lambda e: "Make this foe your Quarry.", _hunt, on_foe=True),
}

G = "quarry"
T = maker(G)
HUNT = {"do": "hunt"}

RECIPES = [
    T("mark-the-prey", "Mark the Prey", "attack", 1, "foe", [HUNT, dmg(0.6)], ("reach",), lane="hunt"),
    T("snare", "Snare", "gambit", 1, "foe", [HUNT, sts("restrained", 0.15)], ("reach",), lane="trap"),
    T("tracking-shot", "Tracking Shot", "attack", 1, "foe", [dmg()], ("reach",), lane="hunt"),
    T("bait", "Bait", "guard", 1, "self", [grd()], lane="trap"),
    T("go-for-the-throat", "Go for the Throat", "attack", 1, "foe", [dmg(0.6), dmg(0.5, **{"if": "foe_has", "if_status": "restrained"})], lane="trap"),
    T("pack-tactics", "Pack Tactics", "attack", 0, "foe", [dmg(0.7)], lane="pack"),
    T("hunters-patience", "Hunter's Patience", "gambit", 1, "self", [draw(2)], lane="hunt"),
    T("pin-down", "Pin Down", "attack", 2, "foe", [HUNT, dmg(0.6), sts("prone", stacks=1)], ("reach",), rarity="uncommon", lane="trap"),
    T("volley-of-arrows", "Volley of Arrows", "attack", 2, "row", [dmg()], ("reach",), rarity="uncommon", lane="pack"),
    T("the-kill", "The Kill", "attack", 2, "foe", [dmg(), dmg(0.5, **{"if": "wounded"})], ("reach",), rarity="uncommon", lane="hunt"),
    T("spike-pit", "Spike Pit", "spell", 1, "all_foes", [dmg(0.4), sts("restrained", 0.1)], ("reach",), rarity="uncommon", lane="trap"),
    T("howl", "Howl", "technique", 1, "all_foes", [sts("frightened", 0.15)], ("reach",), rarity="uncommon", lane="pack"),
    T("apex-predator", "Apex Predator", "attack", 2, "foe", [HUNT, dmg()], ("reach", "pierce"), rarity="rare", lane="hunt"),
    T("relentless", "Relentless", "attack", 1, "foe", [dmg(0.7), draw(1)], ("reach",), rarity="rare", lane="pack"),
    T("deadfall", "Deadfall", "spell", 2, "foe", [HUNT, dmg(), sts("stunned", stacks=1)], ("reach",), rarity="rare", lane="trap", tier=2),
]  # fmt: skip


class Quarry(gm.Gimmick):
    id = G
    name = "Quarry"
    resource = "Quarry"
    blurb = ("Mark one foe as your Quarry: your blows on it hit 15% harder. When it falls, the mark jumps to "
             "the weakest foe left and you get an Action back.")  # fmt: skip
    widget = "foe_marks"
    roles = ("skirmisher", "martial", "hybrid")
    lanes = {"hunt": "Mark and finish one foe at a time", "trap": "Pin your Quarry down", "pack": "Run with your allies"}
    twists = {"bloodhound": "Quarry takes 1 more from every blow", "trophy": "A fallen Quarry heals you", "pack-leader": "Marking a Quarry also knocks it prone"}
    starters = ("quarry.mark-the-prey", "quarry.snare")
    effects = EFFECTS
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(quarry=None)

    def boost(self, battle, h, kind, amount, card, target=None) -> int:  # noqa: ANN001
        if kind == "damage" and target and target["id"] == gm.state(h).get("quarry"):
            return scaled(amount, QUARRY_DAMAGE) + (1 if gm.twist(h) == "bloodhound" else 0)
        return amount

    def foe_down(self, battle, h, foe) -> None:  # noqa: ANN001
        from app.play.cards import engine as eng

        s = gm.state(h)
        if foe["id"] != s.get("quarry"):
            return
        if gm.twist(h) == "trophy":
            from app.play.cards.gimmicks._common import heal, share

            heal(battle, h, share(h, 0.06))
        rest = eng.foes(battle)
        s["quarry"] = min(rest, key=lambda f: (f["hp"], f["id"]))["id"] if rest else None
        if not h.get("ready"):
            h["actions"] = int(h["actions"]) + 1

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        from app.play.cards import engine as eng

        q = gm.state(h).get("quarry")
        return {"kind": "foe_marks", "label": self.resource,
                "marks": [{"id": f["id"], "name": f["name"], "stacks": 0, "hp": f["hp"], "text": "+15% from you"} for f in eng.foes(battle) if f["id"] == q]}  # fmt: skip

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        if any(e["do"] == "hunt" for e in card.get("effects", [])):
            return 1.0
        return 0.0


gm.register(Quarry())
