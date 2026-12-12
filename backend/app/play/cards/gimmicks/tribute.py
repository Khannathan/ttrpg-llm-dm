"""Tribute: a second currency that carries over between turns, and a Regalia forged from it.

Many cards earn Tribute; the big ones spend it on top of their Actions (``card["tribute"]``).
Tribute stays from turn to turn (up to 30). Every Tribute spent in a fight makes the
Regalia, the class's signature weapon card, hit harder for the rest of that fight.

The **forge** carries over: every 8 Tribute spent in fights makes an Ember, forge level n
needs 4 x n more Embers (capped at one level per 5 hero levels), each level adds 8% to the
Regalia, and every second level offers a choice of two riders (``RIDERS``).
"""

from __future__ import annotations

import random
from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.recipes import R, S, dmg, draw, grd, might, wrd

MAX_TRIBUTE = 30
PRICE = 0.8  # a point of Tribute earned, in damage points at level 1 (grows with level)
SPEND_BONUS = 2.2  # a point spent buys this much more than it cost to earn
FORGE_EVERY = 1  # Tribute spent in a fight per step of Regalia bonus
FORGE_STEP = 1  # damage a step (grows with level)
EMBER_EVERY = 8
EMBERS_PER_LEVEL = 4
RIDERS = {
    "reach": "Reach: it can hit the back row.",
    "row": "Sweeping: it hits the target's whole row.",
    "tithe": "Tithe: +1 Tribute each time it hits.",
    "swift": "Swift: it costs 1 less the first time you draw it each fight.",
    "guard": "Aegis: you gain Guard equal to half the damage it deals.",
    "keep": "Sovereign: it stays in your hand at the end of your turn.",
}


def _p(level: int) -> float:
    from app.play.cards.catalog import power

    return power(level)


def _step(h: dict[str, Any], level: int) -> int:
    """What each step of Tribute spent adds to the Regalia this fight (the Anvil twist doubles it)."""
    return max(1, round(FORGE_STEP * _p(level) * (2 if gm.twist(h) == "anvil" else 1)))


def _tribute(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    s = gm.state(h)
    s["tribute"] = min(MAX_TRIBUTE, int(s.get("tribute", 0)) + int(e.get("n", 1)))


def _regalia(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    s = gm.state(h)
    level = int(h.get("level", 1))
    riders = set(s.get("riders") or [])
    mult = 1 + gm.GROWTH_PER_RANK * int(s.get("forge", 0))
    bonus = (int(s.get("spent", 0)) // FORGE_EVERY) * _step(h, level)
    amount = round(int(e.get("amount", 1)) * mult) + bonus
    hit = [x for x in aimed if x["side"] == "foe" and eng.alive(x)]
    if "row" in riders and hit:
        hit = [f for f in eng.foes(battle) if f["row"] == hit[0]["row"]]
    dealt = 0
    for f in hit:
        lost = eng._hit(battle, h, f, amount, attack=True, card=card.get("name"))
        dealt += amount
        if "tithe" in riders and lost >= 0:
            s["tribute"] = min(MAX_TRIBUTE, int(s.get("tribute", 0)) + 1)
    if "guard" in riders and dealt:
        h["guard"] += dealt // 2


EFFECTS = {
    "tribute": gm.Effect(lambda e, lv: PRICE * _p(lv) * int(e.get("n", 1)),
                         lambda e: f"Gain {e.get('n', 1)} Tribute.", _tribute),
    "regalia": gm.Effect(lambda e, lv: float(e.get("amount", 0)),
                         lambda e: f"Deal {e.get('amount', 0)} damage, +1 for every Tribute you've spent this fight "
                         "and for each forge level.", _regalia, on_foe=True, damage=True),
}  # fmt: skip


def gain(n: int, **kw: Any) -> dict[str, Any]:
    return {"do": "tribute", "n": n, **kw}


G = "tribute"


def T(key: str, name: str, type_: str, cost: int, target: str, effects: list, kw=(), rarity="common", lane="", **x):  # noqa: ANN001
    return R(f"tribute.{key}", name, type_, cost, target, effects, kw, rarity, ("tribute",), gimmick=G, lane=lane, **x)


RECIPES = [
    T("regalia", "Regalia", "attack", 1, "foe", [{"do": "regalia", "amount": S()}], lane="forge"),
    T("levy", "Levy", "guard", 1, "self", [grd(), gain(2)], lane="hoard"),
    T("tithe", "Tithe", "gambit", 0, "self", [gain(1), grd(0.5)], lane="hoard"),
    T("taxing-blow", "Taxing Blow", "attack", 1, "foe", [dmg(), gain(1)], lane="hoard"),
    T("royal-decree", "Royal Decree", "spell", 1, "all_foes", [dmg()], ("reach",), tribute=3, lane="decree"),
    T("edict-of-iron", "Edict of Iron", "guard", 1, "self", [grd()], tribute=2, lane="decree"),
    T("coffers", "Coffers", "guard", 1, "self", [grd(0.5, scale={"of": "tribute", "per": 1})], lane="hoard"),
    T("crown-strike", "Crown Strike", "attack", 1, "foe", [dmg(0.5, scale={"of": "tribute", "per": 1})], rarity="uncommon", lane="hoard"),
    T("hoard", "Hoard", "gambit", 1, "self", [gain(3), grd(0.3)], rarity="uncommon", lane="hoard"),
    T("royal-guard", "Royal Guard", "guard", 2, "all_allies", [grd()], tribute=2, rarity="uncommon", lane="decree"),
    T("requisition", "Requisition", "gambit", 1, "self", [draw(2), grd(0.2)], tribute=2, rarity="uncommon", lane="decree"),
    T("spoils-of-war", "Spoils of War", "attack", 1, "foe", [dmg(), gain(2, **{"if": "first"})], rarity="uncommon", lane="hoard"),
    T("treasury-ward", "Treasury Ward", "spell", 1, "self", [wrd()], tribute=1, lane="decree"),
    T("hammer-of-state", "Hammer of State", "attack", 2, "foe", [dmg()], tribute=2, rarity="uncommon", lane="forge"),
    T("coronation", "Coronation", "technique", 0, "self", [might()], ("fade",), tribute=3, rarity="rare", lane="forge"),
    T("grand-proclamation", "Grand Proclamation", "spell", 1, "all_allies", [grd(), draw(1)], tribute=4, rarity="rare", lane="decree"),
    T("kings-ransom", "King's Ransom", "attack", 2, "foe", [dmg(0.4, scale={"of": "tribute", "per": 2})], rarity="rare", lane="hoard"),
]  # fmt: skip


class Tribute(gm.Gimmick):
    id = G
    name = "Tribute"
    resource = "Tribute"
    blurb = ("Cards earn Tribute, which carries over between turns; big cards spend it. Every Tribute spent "
             "makes your Regalia hit harder this fight, and its forge grows between fights.")  # fmt: skip
    widget = "counter"
    roles = ("martial", "support", "hybrid")
    lanes = {"hoard": "Pile up Tribute and hit with it", "decree": "Spend it on big effects",
             "forge": "Feed the Regalia"}  # fmt: skip
    twists = {"crown": "Start each fight with 3 Tribute", "mint": "Gain 1 Tribute each turn",
              "anvil": "The Regalia grows twice as fast in a fight"}  # fmt: skip
    starters = ("tribute.regalia", "tribute.levy")
    effects = EFFECTS
    scales = {"tribute": ("Tribute you hold", 4.0)}
    recipes = RECIPES
    grows = True

    def level_of(self, growth: dict[str, Any], level: int) -> int:
        return gm.rank_of(int(growth.get("embers", 0)), EMBERS_PER_LEVEL, gm.rank_cap(level))

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        riders = [r for r in growth.get("riders") or [] if r in RIDERS]
        gm.state(h).update(tribute=3 if gm.twist(h) == "crown" else 0, spent=0, forge=self.level_of(growth, int(h.get("level", 1))), riders=riders)
        for pile in ("draw", "hand"):
            for c in h[pile]:
                if c.get("key") == "tribute.regalia":
                    if "reach" in riders and "reach" not in c["keywords"]:
                        c["keywords"].append("reach")
                    if "keep" in riders and "keep" not in c["keywords"]:
                        c["keywords"].append("keep")
                    if "swift" in riders and int(c["cost"]) > 0:
                        c["_discount"] = 1

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        if gm.twist(h) == "mint":
            s = gm.state(h)
            s["tribute"] = min(MAX_TRIBUTE, int(s.get("tribute", 0)) + 1)

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return int(gm.state(h).get("tribute", 0)) if of == "tribute" else 0

    def can_pay(self, h, card) -> tuple[bool, str]:  # noqa: ANN001
        need = int(card.get("tribute", 0))
        have = int(gm.state(h).get("tribute", 0))
        return (True, "") if have >= need else (False, f"Needs {need} {self.resource}")

    def pay(self, battle, h, card) -> None:  # noqa: ANN001
        need = int(card.get("tribute", 0))
        if need:
            s = gm.state(h)
            s["tribute"] = int(s.get("tribute", 0)) - need
            s["spent"] = int(s.get("spent", 0)) + need

    def card_value(self, card, level) -> float:  # noqa: ANN001
        return -PRICE * SPEND_BONUS * _p(level) * int(card.get("tribute", 0))  # a price, like HP

    def card_text(self, card) -> list[str]:  # noqa: ANN001
        n = int(card.get("tribute", 0))
        return [f"Also costs {n} {self.resource}."] if n else []

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        s = gm.state(h)
        level = int(h.get("level", 1))
        bonus = (int(s.get("spent", 0)) // FORGE_EVERY) * _step(h, level)
        return {"kind": "counter", "label": self.resource, "value": int(s.get("tribute", 0)), "max": MAX_TRIBUTE,
                "note": f"Regalia +{bonus} this fight" + (f", forge level {s.get('forge')}" if s.get("forge") else "")}  # fmt: skip

    def estimate(self, battle, h, e) -> int:  # noqa: ANN001
        if e["do"] != "regalia":
            return 0
        s = gm.state(h)
        level = int(h.get("level", 1))
        mult = 1 + gm.GROWTH_PER_RANK * int(s.get("forge", 0))
        return round(int(e.get("amount", 1)) * mult) + (int(s.get("spent", 0)) // FORGE_EVERY) * _step(h, level)

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        bonus = 0.0
        for e in card.get("effects", []):
            if e["do"] == "tribute":
                bonus += 2.0 * int(e.get("n", 1))
        bonus -= 0.5 * int(card.get("tribute", 0))  # spending is the point, but not for nothing
        return bonus

    # ---- the forge ----
    def after_fight(self, sheet, h, battle) -> list[str]:  # noqa: ANN001
        g = gm.growth(sheet, self.id)
        level = int(sheet.get("level", 1))
        before = self.level_of(g, level)
        spent = int(g.get("carry", 0)) + int(gm.state(h).get("spent", 0))
        g["embers"] = int(g.get("embers", 0)) + spent // EMBER_EVERY
        g["carry"] = spent % EMBER_EVERY
        after = self.level_of(g, level)
        out = []
        if after > before:
            out.append(f"Your Regalia's forge reaches level {after}.")
        self._offer(g, after)
        if g.get("offer") and after > before:
            out.append("Choose a new rider for it on your deck screen.")
        return out

    def _offer(self, g: dict[str, Any], level: int) -> None:
        """Every second forge level: a choice of two riders not taken yet."""
        owed = level // 2 - len(g.get("riders") or [])
        if owed <= 0 or g.get("offer"):
            return
        left = [r for r in RIDERS if r not in (g.get("riders") or [])]
        rng = random.Random(len(g.get("riders") or []) * 7919 + int(g.get("embers", 0)))
        rng.shuffle(left)
        g["offer"] = left[:2]

    def choose(self, sheet: dict[str, Any], option: str) -> str:
        g = gm.growth(sheet, self.id)
        if option not in (g.get("offer") or []):
            raise ValueError("That rider isn't on offer")
        g.setdefault("riders", []).append(option)
        g["offer"] = []
        self._offer(g, self.level_of(g, int(sheet.get("level", 1))))
        return RIDERS[option]

    def reset(self, sheet: dict[str, Any]) -> None:
        """A guild trainer clears the riders; the choices are offered again."""
        g = gm.growth(sheet, self.id)
        g["riders"], g["offer"] = [], []
        self._offer(g, self.level_of(g, int(sheet.get("level", 1))))

    def describe_growth(self, sheet) -> dict[str, Any]:  # noqa: ANN001
        g = gm.growth(sheet, self.id)
        level = int(sheet.get("level", 1))
        lvl, cap = self.level_of(g, level), gm.rank_cap(level)
        return {"label": "Regalia forge", "rank": lvl, "cap": cap, "points": int(g.get("embers", 0)),
                "next": gm.points_for(lvl + 1, EMBERS_PER_LEVEL) if lvl < gm.MAX_RANK else None,
                "unit": "Embers", "text": f"+{round(gm.GROWTH_PER_RANK * 100 * lvl)}% Regalia damage",
                "riders": [{"id": r, "text": RIDERS[r]} for r in g.get("riders") or [] if r in RIDERS],
                "offer": [{"id": r, "text": RIDERS[r]} for r in g.get("offer") or []]}  # fmt: skip


gm.register(Tribute())
