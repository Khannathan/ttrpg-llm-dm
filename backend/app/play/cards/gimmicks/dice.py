"""Fortune Dice: roll 3 fate dice at the start of each turn. Fate cards spend your highest
die for damage or Guard by its pips; others reroll the low ones or count what's left."""

from __future__ import annotations

from typing import Any

from app.play.cards import gimmicks as gm
from app.play.cards.gimmicks._common import maker, p
from app.play.cards.recipes import S, dmg, draw, grd

DICE = 3
EXPECTED_DIE = 4.0  # the highest die left, on average, when a Fate card spends it
EXPECTED_TOTAL = 8.0


def _take(h: dict[str, Any]) -> int:
    dice = gm.state(h).setdefault("dice", [])
    if not dice:
        return 0
    top = max(dice)
    dice.remove(top)
    return top


def _fate(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    from app.play.cards import engine as eng

    pips = _take(h)
    if not pips:
        return
    amount = pips * int(e.get("per", 1))
    eng._log(battle, "fate", actor=h["name"], pips=pips)
    if e.get("as") == "guard":
        h["guard"] = min(h["guard"] + amount, eng.DEFENSE_CAP * h["max_hp"])
        return
    for f in [x for x in aimed if x["side"] == "foe" and eng.alive(x)]:
        eng._hit(battle, h, f, amount, attack=True, card=card.get("name"))


def _reroll(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    dice = gm.state(h).setdefault("dice", [])
    gm.state(h)["dice"] = [d if d >= 4 else rng.randint(1, 6) for d in dice]


def _add(battle, rng, h, e, aimed, card) -> None:  # noqa: ANN001
    gm.state(h).setdefault("dice", []).extend(rng.randint(1, 6) for _ in range(int(e.get("n", 1))))


def _fate_text(e: dict[str, Any]) -> str:
    what = "gain Guard" if e.get("as") == "guard" else "deal damage"
    per = int(e.get("per", 1))
    return f"Spend your highest fate die: {what} equal to {'its pips' if per == 1 else f'{per} times its pips'}."


EFFECTS = {
    "fate": gm.Effect(lambda e, lv: 0.85 * EXPECTED_DIE * float(e.get("per", 1)), _fate_text, _fate,
                      on_foe=False, damage=False),
    "fate_hit": gm.Effect(lambda e, lv: 0.85 * EXPECTED_DIE * float(e.get("per", 1)), _fate_text, _fate,
                          on_foe=True, damage=True),
    "reroll": gm.Effect(lambda e, lv: 2.0 * p(lv), lambda e: "Reroll every fate die showing 3 or less.", _reroll),
    "more_dice": gm.Effect(lambda e, lv: 0.85 * 3.5 * 1.4 * p(lv) * int(e.get("n", 1)),
                           lambda e: f"Roll {e.get('n', 1)} more fate {'die' if int(e.get('n', 1)) == 1 else 'dice'}.", _add),
}  # fmt: skip

G = "dice"
T = maker(G)


def fate(s: float = 1.0) -> dict[str, Any]:
    return {"do": "fate_hit", "per": S(s)}


def fate_guard(s: float = 1.0) -> dict[str, Any]:
    return {"do": "fate", "as": "guard", "per": S(s)}


REROLL = {"do": "reroll"}

RECIPES = [
    T("loaded-strike", "Loaded Strike", "attack", 1, "foe", [fate()], lane="high"),
    T("lucky-guard", "Lucky Guard", "guard", 1, "self", [fate_guard()], lane="high"),
    T("roll-again", "Roll Again", "gambit", 0, "self", [REROLL], lane="reroll"),
    T("gamblers-cut", "Gambler's Cut", "attack", 2, "foe", [dmg(0.4, scale={"of": "pips", "per": S(0.15)})], lane="doubles"),
    T("charmed-blow", "Charmed Blow", "attack", 2, "foe", [fate(), dmg(0.4)], lane="high"),
    T("hedge-bet", "Hedge Bet", "guard", 2, "self", [grd(0.4, scale={"of": "pips", "per": S(0.15)})], lane="doubles"),
    T("weighted-die", "Weighted Die", "gambit", 1, "self", [REROLL, draw(1)], lane="reroll"),
    T("double-down", "Double Down", "attack", 1, "foe", [fate(0.6), fate(0.6)], rarity="uncommon", lane="high"),
    T("snake-eyes", "Snake Eyes", "attack", 0, "foe", [fate(0.8)], ("fade",), rarity="uncommon", lane="high"),
    T("extra-die", "Extra Die", "gambit", 1, "self", [{"do": "more_dice", "n": 1}, grd(0.4)], rarity="uncommon", lane="doubles"),
    T("fortunes-shield", "Fortune's Shield", "guard", 1, "self", [REROLL, fate_guard(0.8)], rarity="uncommon", lane="reroll"),
    T("all-in", "All In", "attack", 2, "row", [fate()], rarity="uncommon", lane="high"),
    T("jackpot", "Jackpot", "attack", 2, "all_foes", [dmg(0.3, scale={"of": "pips", "per": S(0.15)})], rarity="rare", lane="doubles"),
    T("fated", "Fated", "technique", 1, "self", [{"do": "more_dice", "n": 1}, REROLL, draw(1)], rarity="rare", lane="reroll"),
    T("the-sure-thing", "The Sure Thing", "attack", 1, "foe", [REROLL, fate()], rarity="rare", lane="reroll"),
]  # fmt: skip


class Dice(gm.Gimmick):
    id = G
    name = "Fortune Dice"
    resource = "Fate"
    blurb = ("Roll 3 fate dice at the start of each turn. Fate cards spend your highest die for damage or "
             "Guard by its pips; reroll cards turn low dice around; some cards count every pip you hold.")  # fmt: skip
    widget = "dice"
    roles = ("skirmisher", "caster", "hybrid")
    lanes = {"high": "Spend big dice on big hits", "doubles": "Hold dice and count them", "reroll": "Bend the odds"}
    twists = {"weighted": "Dice never roll 1", "fourth": "Roll 4 dice", "kept": "Keep one unspent die for next turn"}
    starters = ("dice.loaded-strike", "dice.lucky-guard")
    effects = EFFECTS
    scales = {"pips": ("pip on your fate dice", EXPECTED_TOTAL)}
    recipes = RECIPES

    def setup(self, battle, h, growth, rng) -> None:  # noqa: ANN001
        gm.state(h).update(dice=[])

    def start_turn(self, battle, h, rng) -> None:  # noqa: ANN001
        s = gm.state(h)
        low = 2 if gm.twist(h) == "weighted" else 1
        kept = [max(s.get("dice") or [0])] if gm.twist(h) == "kept" and s.get("dice") else []
        s["dice"] = kept + [rng.randint(low, 6) for _ in range(DICE + (1 if gm.twist(h) == "fourth" else 0))]

    def count(self, battle, h, of) -> int:  # noqa: ANN001
        return sum(gm.state(h).get("dice", [])) if of == "pips" else 0

    def view(self, battle, h) -> dict[str, Any]:  # noqa: ANN001
        return {"kind": "dice", "label": self.resource, "dice": sorted(gm.state(h).get("dice", []), reverse=True)}

    def estimate(self, battle, h, e) -> int:  # noqa: ANN001
        dice = gm.state(h).get("dice", [])
        return max(dice) * int(e.get("per", 1)) if e["do"] == "fate_hit" and dice else 0

    def score(self, battle, h, card) -> float:  # noqa: ANN001
        dice = gm.state(h).get("dice", [])
        dos = [e["do"] for e in card.get("effects", [])]
        if ("fate" in dos or "fate_hit" in dos) and not dice:
            return -10.0
        if "reroll" in dos:
            return 2.0 * sum(1 for d in dice if d <= 3) - 2.0
        if "fate" in dos and dice:
            return max(dice) - 3.5
        return 0.0


gm.register(Dice())
