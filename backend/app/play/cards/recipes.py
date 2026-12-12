"""Card recipes: ready-made card designs built from the mechanic library's blocks.

A recipe says *what* a card does (its effects, keywords, triggers, cost and target); the
numbers are left as shares (``S(1.0)``) that ``build`` fills in for a level and rarity, so
every recipe lands on the value curve at every level. A world (or, later, a class gimmick)
picks recipes and names them; the code sets the numbers.

``NEUTRAL`` holds the cards any class can use: loot scrolls teach them. Gimmick recipes
join them in later stages, tagged with their gimmick and lane.
"""

from __future__ import annotations

import copy
import hashlib
import random
from dataclasses import dataclass
from typing import Any

from app.play.cards import catalog as cat


@dataclass(frozen=True)
class S:
    """A number left to the builder: this share of the card's budget."""

    share: float = 1.0


# ---- shorthand for writing recipes ----------------------------------------------------------


def dmg(s: float = 1.0, **kw: Any) -> dict[str, Any]:
    return {"do": "damage", "amount": S(s), **kw}


def grd(s: float = 1.0, **kw: Any) -> dict[str, Any]:
    return {"do": "guard", "amount": S(s), **kw}


def wrd(s: float = 1.0, **kw: Any) -> dict[str, Any]:
    return {"do": "ward", "amount": S(s), **kw}


def heal(s: float = 1.0, **kw: Any) -> dict[str, Any]:
    return {"do": "heal", "amount": S(s), **kw}


def sts(status: str, s: float | None = 0.3, stacks: int | None = None, **kw: Any) -> dict[str, Any]:
    return {"do": "status", "status": status, "stacks": stacks if stacks is not None else S(s or 0.3), **kw}


def draw(n: int = 1, **kw: Any) -> dict[str, Any]:
    return {"do": "draw", "n": n, **kw}


def act(n: int = 1, **kw: Any) -> dict[str, Any]:
    return {"do": "action", "n": n, **kw}


def might(s: float = 1.0) -> dict[str, Any]:
    return {"do": "might", "amount": S(s)}


def fx(do: str, **kw: Any) -> dict[str, Any]:
    return {"do": do, **kw}


def R(key: str, name: str, type_: str, cost: int, target: str, effects: list[dict[str, Any]],
      kw: tuple[str, ...] = (), rarity: str = "common", tags: tuple[str, ...] = (), **extra: Any) -> dict[str, Any]:  # fmt: skip
    return {"key": key, "name": name, "type": type_, "cost": cost, "target": target, "effects": effects,
            "keywords": list(kw), "rarity": rarity, "tags": list(tags), **extra}  # fmt: skip


# ---- the neutral library -------------------------------------------------------------------

POISON, BURN = "poisoned", "burning"

NEUTRAL: list[dict[str, Any]] = [
    # attacks
    R("n.quick-jab", "Quick Jab", "attack", 0, "foe", [dmg()], tags=("tempo",)),
    R("n.heavy-swing", "Heavy Swing", "attack", 2, "foe", [dmg()]),
    R("n.crushing-blow", "Crushing Blow", "attack", 3, "foe", [dmg(), sts("prone", stacks=1)], rarity="uncommon"),
    R("n.twin-cut", "Twin Cut", "attack", 1, "foe", [dmg(0.5, hits=2)]),
    R("n.flurry", "Flurry", "attack", 2, "foe", [dmg(0.33, hits=3)], rarity="uncommon"),
    R("n.sweeping-arc", "Sweeping Arc", "attack", 1, "row", [dmg()], tags=("aoe",)),
    R("n.whirlwind", "Whirlwind", "attack", 2, "all_foes", [dmg()], tags=("aoe",)),
    R("n.blade-storm", "Blade Storm", "attack", 2, "all_foes", [dmg(0.5, hits=2)], rarity="rare", tags=("aoe",)),
    R("n.lunge", "Lunge", "attack", 1, "foe", [dmg()], ("reach",)),
    R("n.feinting-strike", "Feinting Strike", "attack", 1, "foe", [dmg()], ("setup",), tags=("combo",)),
    R("n.exploit-opening", "Exploit the Opening", "attack", 1, "foe", [dmg()], ("followup",), tags=("combo",)),
    R("n.guard-breaker", "Guard Breaker", "attack", 1, "foe", [fx("strip_guard"), dmg()], rarity="uncommon"),
    R("n.shield-slam", "Shield Slam", "attack", 1, "foe", [dmg(0.4, scale={"of": "guard", "per": 1})], rarity="uncommon", tags=("guard",)),
    R("n.avalanche-of-steel", "Avalanche of Steel", "attack", 2, "foe", [dmg(0.3, scale={"of": "guard", "per": 2})], rarity="rare", tags=("guard",)),
    R("n.reckless-charge", "Reckless Charge", "attack", 1, "foe", [dmg()], hp=3, tags=("hp",)),
    R("n.blood-strike", "Blood Strike", "attack", 2, "foe", [dmg()], ("drain",), hp=4, rarity="uncommon", tags=("hp",)),
    R("n.opening-strike", "Opening Strike", "attack", 1, "foe", [dmg()], ("opening",)),
    R("n.coup-de-grace", "Coup de Grace", "attack", 1, "foe", [dmg(0.6), dmg(0.6, **{"if": "third"})], rarity="uncommon", tags=("tempo",)),
    R("n.patient-strike", "Patient Strike", "attack", 1, "foe", [dmg()], ("charge",), rarity="uncommon"),
    R("n.echoing-strike", "Echoing Strike", "attack", 1, "foe", [dmg()], ("echo",), rarity="uncommon"),
    R("n.piercing-thrust", "Piercing Thrust", "attack", 1, "foe", [dmg()], ("pierce", "reach")),
    R("n.bloodletting-cut", "Bloodletting Cut", "attack", 1, "foe", [dmg()], ("drain",), rarity="uncommon", tags=("hp",)),
    R("n.feast", "Feast", "attack", 2, "foe", [dmg()], ("drain",), rarity="rare", tags=("hp",)),
    R("n.hamstring", "Hamstring", "attack", 1, "foe", [dmg(0.6), sts("restrained", stacks=1)]),
    R("n.pocket-sand", "Pocket Sand", "gambit", 0, "foe", [sts("blinded", 0.2)], ("reach",)),
    R("n.dreadful-roar", "Dreadful Roar", "technique", 1, "all_foes", [dmg(0.6), sts("frightened", 0.15)], tags=("aoe", "status")),
    R("n.trip", "Trip", "attack", 1, "foe", [dmg(0.4), sts("prone", stacks=1)]),
    R("n.concussive-blow", "Concussive Blow", "attack", 2, "foe", [dmg(0.6), sts("stunned", stacks=1)], rarity="rare", tier=2),
    R("n.execute", "Execute", "attack", 1, "foe", [dmg(0.6), dmg(0.8, **{"if": "foe_has", "if_status": "prone"})], rarity="uncommon"),
    R("n.first-blood", "First Blood", "attack", 0, "foe", [dmg(0.6), dmg(0.6, **{"if": "first"})], tags=("tempo",)),
    R("n.tempo-strike", "Tempo Strike", "attack", 0, "foe", [dmg(0.7), draw(1, **{"if": "first"})], rarity="uncommon", tags=("tempo",)),
    R("n.desperate-lunge", "Desperate Lunge", "attack", 1, "foe", [dmg(0.6), dmg(0.9, **{"if": "wounded"})], tags=("hp",)),
    R("n.riposte", "Riposte", "attack", 1, "foe", [grd(0.4), dmg(0.7, **{"if": "foe_attacking"})]),
    R("n.press-the-attack", "Press the Attack", "attack", 1, "foe", [dmg(0.5, scale={"of": "played", "per": S(0.3)})], rarity="uncommon", tags=("tempo",)),
    R("n.last-stand", "Last Stand", "attack", 1, "foe", [dmg(0.5, scale={"of": "missing", "per": S(0.2)})], rarity="uncommon", tags=("hp",)),
    R("n.vengeance", "Vengeance", "attack", 2, "foe", [dmg(0.5, scale={"of": "missing", "per": S(0.25)})], rarity="rare", tags=("hp",)),
    R("n.crowd-breaker", "Crowd Breaker", "attack", 1, "foe", [dmg(0.5, scale={"of": "foes", "per": S(0.25)})]),
    R("n.jugglers-barrage", "Juggler's Barrage", "attack", 1, "foe", [dmg(0.4, scale={"of": "hand", "per": S(0.15)})], rarity="uncommon", tags=("draw",)),
    R("n.remembered-pain", "Remembered Pain", "attack", 1, "foe", [dmg(0.5, scale={"of": "faded", "per": S(0.4)})], rarity="uncommon", tags=("fade",)),
    R("n.shoulder-check", "Shoulder Check", "attack", 1, "foe", [dmg(0.6), fx("shove")]),
    R("n.hook-and-drag", "Hook and Drag", "attack", 1, "foe", [fx("shove"), dmg(0.6)], ("reach",), rarity="uncommon"),
    R("n.hidden-knife", "Hidden Knife", "attack", 0, "foe", [dmg()], ("sly", "reach"), rarity="uncommon", tags=("discard",)),
    R("n.practiced-strike", "Practiced Strike", "attack", 1, "foe", [dmg()], ("recycle",), tags=("tempo",)),
    R("n.unstable-bolt", "Unstable Bolt", "spell", 1, "foe", [dmg()], ("volatile", "reach")),
    R("n.chain-spark", "Chain Spark", "spell", 1, "foe", [dmg(0.6), dmg(0.6, **{"if": "third"})], ("reach",), tags=("tempo",)),
    R("n.cleaving-guard", "Cleaving Guard", "attack", 1, "row", [dmg(0.6), grd(0.3)], tags=("aoe", "guard")),
    R("n.ruin", "Ruin", "spell", 3, "all_foes", [dmg()], ("reach",), rarity="rare", tags=("aoe",)),
    R("n.storm-of-blows", "Storm of Blows", "attack", 0, "foe", [dmg()], x=True, rarity="uncommon", tags=("x",)),
    R("n.reap", "Reap", "attack", 0, "all_foes", [dmg()], x=True, rarity="rare", tags=("x", "aoe")),
    R("n.overcharge", "Overcharge", "spell", 0, "foe", [dmg()], ("pierce", "reach"), x=True, rarity="rare", tags=("x",)),
    # poison and fire
    R("n.venom-dart", "Venom Dart", "attack", 0, "foe", [sts(POISON, 0.4)], ("reach",), tags=("poison",)),
    R("n.envenom", "Envenom", "technique", 1, "foe", [sts(POISON, 0.6)], tags=("poison",)),
    R("n.toxic-cloud", "Toxic Cloud", "spell", 2, "all_foes", [sts(POISON, 0.5)], ("reach",), rarity="uncommon", tags=("poison", "aoe")),
    R("n.thousand-cuts", "Thousand Cuts", "attack", 1, "foe", [dmg(0.2, hits=3), sts(POISON, 0.2)], rarity="uncommon", tags=("poison",)),
    R("n.catalyst", "Catalyst", "spell", 1, "foe", [sts(POISON, 0.3), fx("multiply", status=POISON, times=2)], ("reach",), rarity="rare", tags=("poison",)),
    R("n.contagion", "Contagion", "spell", 1, "foe", [sts(POISON, 0.25), fx("spread", status=POISON)], ("reach",), rarity="uncommon", tags=("poison", "aoe")),
    R("n.rupture", "Rupture", "spell", 1, "foe", [fx("detonate", status=POISON, per=S(0.25))], ("reach",), rarity="rare", tags=("poison",)),
    R("n.firebrand", "Firebrand", "attack", 1, "foe", [dmg(0.6), sts(BURN, 0.25)], tags=("burn",)),
    R("n.ignite", "Ignite", "spell", 1, "row", [sts(BURN, 0.3)], ("reach",), tags=("burn", "aoe")),
    R("n.burning-ground", "Burning Ground", "spell", 1, "all_foes", [sts(BURN, 0.25)], ("reach",), rarity="uncommon", tags=("burn", "aoe")),
    R("n.combust", "Combust", "spell", 1, "foe", [fx("detonate", status=BURN, per=S(0.25))], ("reach",), rarity="rare", tags=("burn",)),
    R("n.fan-the-flames", "Fan the Flames", "spell", 1, "foe", [sts(BURN, 0.2), fx("multiply", status=BURN, times=2)], ("reach",), rarity="rare", tags=("burn",)),
    R("n.ember-trail", "Ember Trail", "attack", 1, "foe", [dmg(0.8)], on={"draw": [sts(BURN, 0.15)]}, rarity="uncommon", tags=("burn",)),
    R("n.last-ember", "Last Ember", "spell", 1, "all_foes", [sts(BURN, 0.3)], ("fade", "reach"), on={"fade": [heal(0.2)]}, rarity="uncommon", tags=("burn", "fade")),
    # guard and protection
    R("n.brace", "Brace", "guard", 1, "self", [grd()], tags=("guard",)),
    R("n.hunker-down", "Hunker Down", "guard", 2, "self", [grd()], tags=("guard",)),
    R("n.quick-block", "Quick Block", "guard", 0, "self", [grd()], tags=("guard",)),
    R("n.shield-wall", "Shield Wall", "guard", 2, "all_allies", [grd()], rarity="uncommon", tags=("guard", "party")),
    R("n.fortify", "Fortify", "guard", 1, "self", [grd(0.6), fx("next_turn", effects=[grd(0.5)])], tags=("guard",)),
    R("n.ward-rune", "Ward Rune", "spell", 1, "self", [wrd()], tags=("guard",)),
    R("n.deflect", "Deflect", "guard", 1, "self", [grd(0.5), draw(1)], tags=("guard", "draw")),
    R("n.parry", "Parry", "guard", 1, "foe", [grd(0.6), grd(0.6, **{"if": "foe_attacking"})], ("reach",), tags=("guard",)),
    R("n.steel-yourself", "Steel Yourself", "guard", 1, "self", [grd(0.5, scale={"of": "missing", "per": S(0.15)})], rarity="uncommon", tags=("guard", "hp")),
    R("n.grim-resolve", "Grim Resolve", "guard", 2, "self", [grd(0.5, scale={"of": "missing", "per": S(0.15)}), might(0.1)], rarity="rare", tags=("guard", "hp")),
    R("n.challenge", "Challenge", "guard", 1, "self", [grd()], ("taunt",), tags=("guard", "party")),
    R("n.hold-the-line", "Hold the Line", "guard", 2, "self", [grd(0.7), wrd(0.3)], ("taunt",), rarity="uncommon", tags=("guard", "party")),
    R("n.cover-ally", "Cover Ally", "guard", 1, "ally", [grd()], tags=("guard", "party")),
    R("n.circle-of-wards", "Circle of Wards", "spell", 2, "all_allies", [wrd()], rarity="uncommon", tags=("guard", "party")),
    R("n.stoneskin", "Stoneskin", "spell", 1, "self", [grd()], ("volatile",), tags=("guard",)),
    R("n.lingering-guard", "Lingering Guard", "guard", 1, "self", [grd()], ("echo",), rarity="uncommon", tags=("guard",)),
    R("n.fall-back", "Fall Back", "guard", 1, "self", [grd(0.7), fx("keep_hand")], tags=("guard",)),
    R("n.blood-ward", "Blood Ward", "spell", 1, "self", [wrd()], hp=3, rarity="uncommon", tags=("guard", "hp")),
    R("n.raise-barricades", "Raise Barricades", "guard", 1, "self", [fx("create", card="bulwark", n=2, to="draw"), grd(0.4)], tags=("guard", "tokens")),
    R("n.ready-stance", "Ready Stance", "guard", 1, "self", [grd(0.7)], on={"draw": [grd(0.25)]}, rarity="uncommon", tags=("guard",)),
    R("n.last-barrier", "Last Barrier", "guard", 1, "self", [grd()], ("fade",), on={"fade": [wrd(0.4)]}, tags=("guard", "fade")),
    R("n.smoke-bomb", "Smoke Bomb", "guard", 1, "self", [grd()], ("sly",), rarity="uncommon", tags=("guard", "discard")),
    R("n.caltrops", "Caltrops", "guard", 1, "self", [grd(0.7)], on={"discard": [dmg(0.6)]}, rarity="uncommon", tags=("guard", "discard")),
    R("n.iron-reserve", "Iron Reserve", "guard", 0, "self", [grd()], x=True, rarity="uncommon", tags=("guard", "x")),
    # healing and support
    R("n.second-wind", "Second Wind", "technique", 1, "self", [heal()], ("fade",), tags=("hp",)),
    R("n.patch-up", "Patch Up", "spell", 1, "ally", [heal()], tags=("party",)),
    R("n.lifebloom", "Lifebloom", "spell", 1, "ally", [heal(0.5), fx("next_turn", effects=[heal(0.4)])], rarity="uncommon", tags=("party",)),
    R("n.field-dressing", "Field Dressing", "gambit", 1, "self", [fx("create", card="mend", n=2, to="hand"), heal(0.3)], rarity="uncommon", tags=("party", "tokens")),
    R("n.shake-it-off", "Shake It Off", "technique", 1, "self", [fx("cleanse"), grd(0.4)]),
    R("n.rally-cry", "Rally Cry", "technique", 1, "all_allies", [grd(0.6), draw(1)], rarity="uncommon", tags=("party", "draw")),
    R("n.shared-strength", "Shared Strength", "spell", 1, "all_allies", [wrd()], rarity="rare", tags=("party",)),
    # cards, actions and tempo
    R("n.steady-breath", "Steady Breath", "gambit", 1, "self", [draw(2)], tags=("draw",)),
    R("n.surge", "Surge", "gambit", 0, "self", [act(1)], ("fade",), rarity="uncommon", tags=("tempo",)),
    R("n.battle-plan", "Battle Plan", "gambit", 1, "self", [fx("next_turn", effects=[draw(2)]), grd(0.3)], tags=("draw",)),
    R("n.second-breath", "Second Breath", "gambit", 1, "self", [fx("next_turn", effects=[act(1)]), grd(0.3)], rarity="uncommon", tags=("tempo",)),
    R("n.scout-ahead", "Scout Ahead", "gambit", 1, "self", [fx("scry", n=3), draw(1), grd(0.3)], tags=("draw",)),
    R("n.foresight", "Foresight", "gambit", 0, "self", [fx("scry", n=5)], tags=("draw",)),
    R("n.rummage", "Rummage", "gambit", 1, "self", [draw(2), fx("discard", n=1)], tags=("draw", "discard")),
    R("n.sift", "Sift", "gambit", 0, "self", [fx("discard", n=1), draw(1)], tags=("draw", "discard")),
    R("n.recall", "Recall", "gambit", 1, "self", [fx("retrieve", n=1), grd(0.3)], tags=("draw",)),
    R("n.study-the-foe", "Study the Foe", "gambit", 0, "self", [fx("next_turn", effects=[draw(1)])], tags=("draw",)),
    R("n.quicken", "Quicken", "gambit", 0, "self", [fx("cost_down", n=1)], tags=("tempo",)),
    R("n.keep-moving", "Keep Moving", "gambit", 0, "self", [draw(1), act(1, **{"if": "third"})], ("fade",), rarity="uncommon", tags=("tempo",)),
    R("n.clear-mind", "Clear Mind", "gambit", 1, "self", [fx("fade_junk"), draw(1), grd(0.3)], rarity="uncommon", tags=("draw",)),
    R("n.purge", "Purge", "technique", 0, "self", [fx("cleanse"), fx("fade_junk")], ("fade",), tags=("draw",)),
    R("n.reconsider", "Reconsider", "gambit", 1, "self", [fx("replay")], rarity="rare", tags=("tempo",)),
    R("n.war-cry", "War Cry", "technique", 1, "self", [might(0.15), draw(1)], tags=("might",)),
    R("n.battle-rage", "Battle Rage", "technique", 1, "self", [might()], ("fade",), rarity="uncommon", tags=("might",)),
    R("n.whetstone", "Whetstone", "gambit", 0, "self", [might()], ("fade",), tags=("might",)),
    R("n.prepare", "Prepare", "gambit", 0, "self", [fx("keep_hand"), fx("scry", n=2)], rarity="uncommon", tags=("draw",)),
    R("n.knife-fan", "Knife Fan", "gambit", 1, "self", [fx("create", card="spark", n=2, to="hand"), grd(0.15)], tags=("tokens",)),
    R("n.insightful", "Moment of Insight", "gambit", 1, "self", [fx("create", card="insight", n=2, to="hand"), grd(0.2)], rarity="uncommon", tags=("tokens", "draw")),
    R("n.spark-storm", "Spark Storm", "spell", 0, "self", [fx("create", card="spark", n=2, to="hand")], x=True, rarity="rare", tags=("tokens", "x")),
    R("n.lay-an-ambush", "Lay an Ambush", "technique", 1, "self", [fx("next_turn", effects=[might()])], rarity="uncommon", tags=("might",)),
    R("n.meditate", "Meditate", "spell", 1, "self", [fx("next_turn", effects=[draw(1), wrd(0.5)])], tags=("draw",)),
    # dark bargains: power now, a price later
    R("n.desperate-gamble", "Desperate Gamble", "gambit", 1, "self", [draw(3), fx("add_junk", card="daze", n=2)], rarity="uncommon", tags=("draw", "junk")),
    R("n.dark-bargain", "Dark Bargain", "gambit", 1, "self", [act(2), fx("add_junk", card="wound", n=1)], ("fade",), rarity="rare", tags=("tempo", "junk")),
    R("n.blood-rush", "Blood Rush", "gambit", 0, "self", [draw(1), act(1)], ("fade",), hp=4, rarity="uncommon", tags=("hp", "tempo")),
    R("n.overexert", "Overexert", "gambit", 0, "self", [act(1), draw(1)], ("fade",), on={"fade": [fx("add_junk", card="fatigue", n=2)]}, rarity="uncommon", tags=("tempo", "junk")),
]  # fmt: skip

BY_KEY: dict[str, dict[str, Any]] = {r["key"]: r for r in NEUTRAL}


# ---- building a card from a recipe ---------------------------------------------------------


def _fill(obj: Any, t: float) -> Any:
    """Every share (S) in a recipe turned into a whole number for scale ``t``."""
    if isinstance(obj, S):
        return max(1, round(obj.share * t))
    if isinstance(obj, dict):
        return {k: _fill(v, t) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_fill(v, t) for v in obj]
    return obj


def _has_share(obj: Any) -> bool:
    if isinstance(obj, S):
        return True
    if isinstance(obj, dict):
        return any(_has_share(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_share(v) for v in obj)
    return False


def _shape(recipe: dict[str, Any], t: float, level: int, rarity: str) -> dict[str, Any]:
    c = cat.card(
        recipe["key"], recipe["name"], recipe["type"], int(recipe["cost"]), recipe["target"],
        _fill(copy.deepcopy(recipe["effects"]), t), list(recipe["keywords"]),
        flavour=recipe.get("flavour", ""), tier=int(recipe.get("tier", 0)), source="recipe",
    )  # fmt: skip
    if recipe.get("on"):
        c["on"] = _fill(copy.deepcopy(recipe["on"]), t)
    if recipe.get("x"):
        c["x"] = True
    if recipe.get("hp"):
        c["hp_cost"] = max(1, round(int(recipe["hp"]) * cat.power(level)))
    for k in EXTRA_KEYS:
        if k in recipe:
            c[k] = _fill(copy.deepcopy(recipe[k]), t)
    c["rarity"] = rarity
    c["tags"] = list(recipe.get("tags", []))
    return c


EXTRA_KEYS = ("gimmick", "tribute", "lane", "verse", "coin")  # gimmick fields a recipe may carry onto its card


# Balance sweep results (docs/gimmick-balance.md): a gimmick whose decks lose too often (or
# win too easily) next to a plain hero of its role gets its cards' value nudged here.
# A number, or {level: factor} points with straight lines between them (flat past the ends).
GIMMICK_TUNE: dict[str, float | dict[int, float]] = {  # rework stage 10 sweep
    "bulwark": 1.15,
    "command": {1: 1.15, 21: 0.88, 46: 0.95},
    "devotion": {1: 1.1, 21: 0.95},
    "dice": 1.1,
    "echoes": {1: 0.9, 21: 1.0},
    "elements": {1: 0.9, 21: 1.08, 46: 1.0},
    "fury": {1: 1.0, 21: 0.88},
    "momentum": {1: 1.0, 21: 1.2, 46: 1.05},
    "omens": {1: 0.9, 21: 1.0},
    "pact": {1: 1.3, 21: 1.0},
    "reckoning": {1: 1.0, 21: 1.12, 46: 1.3},
    "rituals": {1: 1.0, 46: 1.3},
    "rot": {21: 0.93, 46: 1.0},
    "stances": {1: 1.0, 21: 0.92},
    "thrall": {1: 1.0, 21: 0.85},
    "tribute": {1: 1.6, 21: 1.05},
    "verses": {1: 1.0, 21: 0.85},
}


def tune(gimmick: str, level: int) -> float:
    t = GIMMICK_TUNE.get(gimmick or "", 1.0)
    if not isinstance(t, dict):
        return float(t)
    pts = sorted((int(k), float(v)) for k, v in t.items())
    if level <= pts[0][0]:
        return pts[0][1]
    for (a, fa), (b, fb) in zip(pts, pts[1:]):
        if level <= b:
            return fa + (fb - fa) * (level - a) / (b - a)
    return pts[-1][1]


def target_value(recipe: dict[str, Any], level: int, rarity: str) -> float:
    cost = 1 if recipe.get("x") else int(recipe["cost"])
    tune_ = tune(str(recipe.get("gimmick") or ""), level)
    return cat.budget(cost, level, int(recipe.get("tier", 0)) if recipe.get("spend") else 0) * cat.rarity_factor({"rarity": rarity}) * tune_


def build(recipe: dict[str, Any] | str, level: int = 1, rarity: str | None = None) -> dict[str, Any]:
    """A card from a recipe, its numbers set so its value sits on the curve for this level
    (and rarity: rarer copies of a recipe hit ~10% harder a step)."""
    if isinstance(recipe, str):
        from app.play.cards import gimmicks

        recipe = BY_KEY.get(recipe) or gimmicks.recipe(recipe)
        if recipe is None:
            raise KeyError("no such recipe")
    rarity = rarity or recipe.get("rarity", "common")
    goal = target_value(recipe, level, rarity)
    if not _has_share(recipe["effects"]) and not _has_share(recipe.get("on") or {}):
        return _shape(recipe, 1.0, level, rarity)
    lo, hi = 0.0, 1.0
    while cat.value(_shape(recipe, hi, level, rarity), level) < goal and hi < 4096:
        hi *= 2
    for _ in range(40):
        mid = (lo + hi) / 2
        if cat.value(_shape(recipe, mid, level, rarity), level) <= goal:
            lo = mid
        else:
            hi = mid
    under, over = _shape(recipe, lo, level, rarity), _shape(recipe, hi, level, rarity)
    gap_under = goal - cat.value(under, level)
    gap_over = cat.value(over, level) - goal
    return over if gap_over < gap_under and not cat.check(over, level) else under


def pick(rng: random.Random, rarity: str, tags: tuple[str, ...] = ()) -> dict[str, Any]:
    """A neutral recipe of about this rarity (epic and up draw from the rare ones)."""
    want = {"common": "common", "uncommon": "uncommon"}.get(rarity, "rare")
    pool = [r for r in NEUTRAL if r["rarity"] == want and (not tags or set(tags) & set(r["tags"]))]
    return rng.choice(pool or NEUTRAL)


def stable_rng(*parts: Any) -> random.Random:
    return random.Random(int(hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12], 16))
