"""Shadow: vanish to become Hidden. Foes pick someone else while anyone else stands, and a
blow that does land on you loses 30%. Your next attack from Hidden deals 60% more and
breaks it; Hidden also ends as your next turn starts."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p, scaled
from app.play.cards.recipes import dmg, draw, grd, sts

AMBUSH = 1.6
HIDDEN_TAKEN = 0.7
VANISH_PRICE = 4.0  # at level 1: half a round's blows and a stronger next attack


def _vanish(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    gm.state(h)["hidden"] = True
    gm.state(h)["from_hiding"] = False
    eng._log(battle, "vanish", actor=h["name"])
    if gm.twist(h) == "shade":
        eng._draw(h, 1, rng, battle)
    for f in eng.foes(battle):  # foes already aiming at you look elsewhere
        if (f.get("intent") or {}).get("target") == h["id"]:
            pick = eng._pick_target(battle, f, rng)
            if pick:
                f["intent"]["target"] = pick


EFFECTS = {
    "vanish": gm.Effect(lambda e, lv: VANISH_PRICE * p(lv), lambda e: "Become Hidden.", _vanish),
}

G = "shadow"
T = maker(G)
VANISH = {"do": "vanish"}
POISON = "poisoned"

RECIPES = [
    T("slip-away", "Slip Away", "gambit", 1, "self", [VANISH, grd(0.3)], lane="vanish"),
    T("backstab", "Backstab", "attack", 1, "foe", [dmg()], lane="ambush"),
    T("smoke-bomb", "Smoke Bomb", "gambit", 1, "self", [VANISH, grd(0.5)], lane="vanish"),
    T("envenom", "Envenom", "attack", 1, "foe", [dmg(0.5), sts(POISON, 0.25)], lane="poison"),
    T("garrote", "Garrote", "attack", 2, "foe", [dmg()], lane="ambush"),
    T("shadow-step", "Shadow Step", "gambit", 0, "self", [VANISH], ("fade",), lane="vanish"),
    T("toxic-edge", "Toxic Edge", "attack", 0, "foe", [dmg(0.4), sts(POISON, 0.15)], lane="poison"),
    T("assassinate", "Assassinate", "attack", 2, "foe", [dmg(), dmg(0.5, **{"if": "foe_unguarded"})], rarity="uncommon", lane="ambush"),
    T("fade-to-black", "Fade to Black", "guard", 1, "self", [grd(0.5), VANISH], rarity="uncommon", lane="vanish"),
    T("venom-cloud", "Venom Cloud", "spell", 1, "all_foes", [sts(POISON, 0.25)], ("reach",), rarity="uncommon", lane="poison"),
    T("knife-in-the-dark", "Knife in the Dark", "attack", 1, "foe", [dmg()], ("reach",), rarity="uncommon", lane="ambush"),
    T("vanishing-cut", "Vanishing Cut", "attack", 1, "foe", [dmg(0.5), VANISH], rarity="uncommon", lane="vanish"),
    T("deathmark", "Deathmark", "attack", 2, "foe", [dmg(0.8), sts(POISON, 0.3)], ("pierce",), rarity="rare", lane="poison"),
    T("unseen-blade", "Unseen Blade", "attack", 1, "foe", [dmg(), VANISH], ("fade",), rarity="rare", lane="ambush"),
    T("one-with-shadow", "One with Shadow", "technique", 1, "self", [VANISH, draw(2)], ("fade",), rarity="rare", lane="vanish"),
]  # fmt: skip


class Shadow(gm.Gimmick):
    id = G
    name = "Shadow"
    resource = "Hidden"
    blurb = ("Vanish to become Hidden: foes pick someone else while anyone else stands, and blows that land "
             "on you lose 30%. Your next attack from Hidden deals 60% more and breaks it.")  # fmt: skip
    widget = "toggle"
    roles = ("skirmisher", "hybrid")
    lanes = {"ambush": "Big blows from Hidden", "vanish": "Hide again and again", "poison": "Poisoned blades"}
    twists = {"lingering": "Hidden lasts until you attack", "shade": "Vanishing draws a card", "nightblade": "From Hidden, attacks Poison"}
    starters = ("shadow.slip-away", "shadow.backstab")
    effects = EFFECTS
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(hidden=False)

    def hidden(self, h) -> bool:  # noqa: ANN001
        return bool(gm.state(h).get("hidden"))

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        if gm.twist(h) != "lingering":  # Lingering: Hidden lasts until you attack from it
            gm.state(h)["hidden"] = False

    def boost(self, battle, h, kind, amount, card, target=None) -> int:  # noqa: ANN001
        if kind == "damage" and gm.state(h).get("hidden"):
            gm.state(h)["from_hiding"] = True
            if gm.twist(h) == "nightblade" and target is not None and target["side"] == "foe":
                from app.play.cards.gimmicks._common import status

                status(battle, target, "poisoned", 2)
            return scaled(amount, AMBUSH)
        return amount

    def card_played(self, battle, h, card, rng) -> None:  # noqa: ANN001
        s = gm.state(h)
        if s.pop("from_hiding", False) and not any(e["do"] == "vanish" for e in card.get("effects", [])):
            s["hidden"] = False

    def incoming(self, battle, h, src, amount) -> int:  # noqa: ANN001
        return scaled(amount, HIDDEN_TAKEN) if gm.state(h).get("hidden") else amount

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        on = bool(gm.state(h).get("hidden"))
        return {"kind": "toggle", "label": self.resource, "value": "Hidden" if on else "Seen", "options": ["Seen", "Hidden"],
                "note": "Next attack deals 60% more; blows on you lose 30%" if on else "Vanish to hide"}  # fmt: skip

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        hid = gm.state(h).get("hidden")
        dos = {e["do"] for e in card.get("effects", [])}
        if "vanish" in dos:
            return -4.0 if hid else 4.0
        if "damage" in dos and hid:
            return 4.0
        return 0.0


gm.register(Shadow())
