"""How the game plays a hand: for companions, for heroes whose player is away, and for the
balance simulator. Greedy and readable: finish off a foe if it can, block what's coming,
heal a friend in trouble, then deal the most damage it can for the Actions it has.

Spend cards (slots, points, pool) are saved for fights with an elite or a boss unless the
hero is in danger, the way a sensible player would.
"""

from __future__ import annotations

import copy
import random
from typing import Any

from app.play.cards import engine as eng
from app.play.cards import statuses as st

MAX_PLAYS = 15


def incoming(battle: dict[str, Any], h: dict[str, Any]) -> int:
    """Damage the foes have shown they'll deal to this hero this round (before Guard)."""
    total = 0
    for f in eng.foes(battle):
        i = f.get("intent") or {}
        if i.get("kind") == "area" or (
            i.get("kind") == "attack" and i.get("target") == h["id"]
        ):
            per = st.attack_damage(int(i["amount"]), f["statuses"], h["statuses"], battle.get("status_defs"))
            total += per * int(i.get("hits", 1))
    return total


def _hard_fight(battle: dict[str, Any]) -> bool:
    return any(f["threat"] in ("elite", "boss") for f in eng.foes(battle))


def _damage(card: dict[str, Any], effects: list[dict[str, Any]], battle: dict[str, Any] | None = None,
            h: dict[str, Any] | None = None, f: dict[str, Any] | None = None) -> int:
    """The damage a card's effects deal (to foe ``f``, when given: conditions and scaling
    are worked out against it)."""
    from app.play.cards import gimmicks as gm

    total = 0
    for e in effects:
        if e["do"] in gm.DAMAGE_LIKE and battle is not None and h is not None:
            g = gm.of_fighter(h)
            total += g.estimate(battle, h, e) if g else 0
            continue
        if e["do"] in gm.DAMAGE_LIKE:
            total += int(e.get("amount", 0) or e.get("per", 0))
            continue
        if e["do"] != "damage":
            continue
        if battle is not None and h is not None:
            if e.get("if") and not eng._holds(battle, h, e, f):
                continue
            amount = eng._scaled(battle, h, e, f)
        else:
            amount = int(e.get("amount", 0))
        total += amount * int(e.get("hits", 1))
    return total


def _effects(h: dict[str, Any], card: dict[str, Any]) -> list[dict[str, Any]]:
    effects = card["effects"]
    if card.get("spend") and not eng.can_pay(h, card):
        effects = card.get("fallback") or []
    if card.get("x"):
        effects = eng._times(effects, max(1, h["actions"]))
    return effects


def _score(
    battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any]
) -> tuple[float, str | None]:
    """How good playing this card is right now, and at whom."""
    effects = _effects(h, card)
    cost = max(0.5, eng.cost_of(h, card))
    danger = max(0, incoming(battle, h) - h["guard"] - h["ward"])
    score = 0.0
    target: str | None = None
    if card["type"] == "junk":
        return 0.2, None
    dmg = _damage(card, effects)
    if dmg and card["target"] in ("foe", "row", "all_foes"):
        aims = eng.targets_for(battle, h, card)
        focus = _focus(battle, h)
        if focus and card["target"] == "foe":
            aims = [a for a in aims if a == focus]
        elif focus and card["target"] == "row":
            row = eng.get(battle, focus)["row"]
            aims = [a for a in aims if eng.get(battle, a)["row"] == row]
        if card["target"] == "all_foes" or (card["target"] in ("foe", "row") and aims):

            def worth(fid: str | None) -> float:
                fs = (
                    eng.foes(battle)
                    if fid is None
                    else (
                        [eng.get(battle, fid)]
                        if card["target"] == "foe"
                        else [
                            f
                            for f in eng.foes(battle)
                            if f["row"] == eng.get(battle, fid)["row"]
                        ]
                    )
                )
                total = 0.0
                for f in fs:
                    d = st.attack_damage(_damage(card, effects, battle, h, f), h["statuses"], f["statuses"], battle.get("status_defs"))
                    if (
                        "followup" in card.get("keywords", [])
                        and f["id"] in battle["setups"]
                    ):
                        d = int(d * 1.5)
                    guard = 0 if "pierce" in card.get("keywords", []) or any(e["do"] == "strip_guard" for e in effects) else f["guard"]
                    through = max(0, d - guard)
                    total += min(through, f["hp"])
                    if through >= f["hp"]:
                        total += 6 + (f.get("intent") or {}).get(
                            "amount", 0
                        )  # a kill stops its move
                return total

            if card["target"] == "all_foes":
                score, target = worth(None), None
            else:
                best = max(
                    aims, key=lambda fid: (worth(fid), -eng.get(battle, fid)["hp"])
                )
                score, target = worth(best), best
    for e in effects:
        if e["do"] == "guard":
            score += min(int(e["amount"]), danger) * 1.3 + 0.3
        elif e["do"] == "ward":
            score += min(int(e["amount"]), danger) * 1.1 + int(e["amount"]) * 0.3
        elif e["do"] == "heal":
            friends = (
                eng.party(battle)
                if card["target"] == "all_allies"
                else [min(eng.party(battle), key=lambda p: p["hp"] / p["max_hp"])]
            )
            for p in friends:
                missing = p["max_hp"] - p["hp"]
                urgent = 1.5 if p["hp"] < p["max_hp"] * 0.5 else 0.5
                score += min(int(e["amount"]), missing) * urgent
            if card["target"] == "ally":
                target = friends[0]["id"]
        elif e["do"] == "status" and not dmg:
            score += 3.0 * int(e.get("stacks", 1))
        elif e["do"] == "might":
            score += 3.0 * int(e["amount"])
        elif e["do"] == "draw":
            score += 4.0 * int(e.get("n", 1))
        elif e["do"] == "action":
            score += 7.0 * int(e.get("n", 1))
        elif e["do"] == "status" and dmg:
            score += 1.5 * int(e.get("stacks", 1))
        else:
            score += _library_score(battle, h, card, e, target)
    kws = card.get("keywords", [])
    if "drain" in kws and dmg and h["hp"] < h["max_hp"]:
        score += 0.4 * min(dmg, h["max_hp"] - h["hp"])
    if "echo" in kws:
        score *= 1.3
    if "recycle" in kws:
        score += 1.0
    if "volatile" in kws:
        score += 1.0  # use it or lose it
    if card.get("hp_cost"):
        score -= int(card["hp_cost"]) * (2.0 if h["hp"] < h["max_hp"] * 0.4 else 0.8)
    if card["target"] == "ally" and target is None:
        target = h["id"]
    if card["target"] in ("foe", "row") and target is None:
        target = _status_target(battle, h, card, effects)
    from app.play.cards import gimmicks as gm

    g = gm.of_fighter(h)
    if g and (card.get("gimmick") == g.id or any(e["do"] in g.effects for e in effects)):
        score += g.score(battle, h, card)
    if (
        card.get("spend")
        and int(card["spend"]["tier"]) >= 3  # Focus fills every fight; limited uses don't
        and eng.can_pay(h, card)
        and not _hard_fight(battle)
        and h["hp"] > h["max_hp"] * 0.4
    ):
        score *= 0.55  # keep limited uses for the hard fights
    return score / cost, target


def _status_target(battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any], effects: list[dict[str, Any]]) -> str | None:
    """A foe for a card that deals no damage (a status, a mark, a shove): the one holding
    most of the status it works with, else the toughest it can reach."""
    aims = eng.targets_for(battle, h, card)
    if not aims:
        return None
    focus = _focus(battle, h)
    if focus in aims:
        return focus
    wanted = next((e.get("status") for e in effects if e.get("status")), None)

    def key(fid: str) -> tuple[int, int]:
        f = eng.get(battle, fid)
        return (int(f["statuses"].get(wanted, 0)) if wanted else 0, f["hp"])

    return max(aims, key=key)


def _library_score(battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any], e: dict[str, Any],
                   target: str | None) -> float:
    """A rough worth for the mechanic library's effects (blocks.py), in the same points."""
    do = e["do"]
    n = int(e.get("n", 1))
    if e.get("if") and not eng._holds(battle, h, e, eng.get(battle, target) if target else None):
        return 0.0
    f = eng.get(battle, target) if target else None
    if do == "lose_hp":
        return -eng._scaled(battle, h, e, None) * (2.0 if h["hp"] < h["max_hp"] * 0.4 else 0.8)
    if do == "discard":
        sly = sum(1 for c in h["hand"] if "sly" in c.get("keywords", []) and c["uid"] != card["uid"])
        return -1.5 * n + 3.0 * min(n, sly)
    if do == "create":
        return 3.0 * n if e.get("to", "hand") == "hand" else 1.5 * n
    if do == "retrieve":
        return 4.0 * min(n, sum(1 for c in h["discard"] if c["type"] != "junk"))
    if do == "scry":
        return 0.5 * n
    if do == "cost_down":
        return 3.0 if any(eng.cost_of(h, c) > 0 for c in h["hand"] if c["uid"] != card["uid"]) else 0.0
    if do == "next_turn":
        worth = {"guard": 0.8, "ward": 0.8, "heal": 0.6, "draw": 3.5, "action": 6.0, "might": 2.5, "create": 2.5}
        return sum(worth.get(x["do"], 1.0) * int(x.get("amount", x.get("n", 1))) for x in e.get("effects") or []) * 0.8
    if do == "detonate" and f:
        return float(f["statuses"].get(e.get("status", ""), 0) * int(e.get("per", 1)))
    if do == "multiply" and f:
        return 1.5 * f["statuses"].get(e.get("status", ""), 0) * (int(e.get("times", 2)) - 1)
    if do == "spread" and f:
        return 1.2 * f["statuses"].get(e.get("status", ""), 0) * max(0, len(eng.foes(battle)) - 1)
    if do == "strip_guard" and f:
        return 0.5 * f["guard"]
    if do == "shove":
        return 1.0
    if do == "replay":
        last = h.get("last_card")
        return 0.0 if not last or last["type"] == "junk" else 6.0
    if do == "fade_junk":
        return 3.0 * sum(1 for c in h["hand"] if c["type"] == "junk")
    if do == "add_junk":
        return -2.0 * n
    if do == "keep_hand":
        return 0.5 * max(0, len(h["hand"]) - 1 - h["actions"])
    return 0.0


def _focus(battle: dict[str, Any], h: dict[str, Any]) -> str | None:
    """The foe a companion was told to focus, while it still stands (then the order lapses)."""
    if h.get("order") != "focus" or not h.get("focus_id"):
        return None
    try:
        f = eng.get(battle, h["focus_id"])
    except eng.CardError:
        f = None
    if f and eng.alive(f):
        return f["id"]
    h["order"], h["focus_id"] = "free", None
    return None


def _allowed(battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any]) -> bool:
    """Holding back: no attacks, only guarding, warding, healing and helping."""
    if h.get("order") != "hold":
        return True
    return not _damage(card, _effects(h, card)) and card["target"] not in ("foe", "row", "all_foes")


def preview(battle: dict[str, Any], hero_id: str) -> list[dict[str, Any]]:
    """What this companion means to play this round if nothing changes: [{card, target}].
    Played out on a copy of the fight; the real turn comes after the players end theirs."""
    trial = copy.deepcopy(battle)
    h = eng.get(trial, hero_id)
    if h["ready"] or not eng.alive(h):
        return []
    rng = random.Random(0)
    # Companions ahead of this one in the line act first, as they will for real.
    for other in eng.party(trial):
        if other["id"] == hero_id:
            break
        if (other["controlled"] == "ai" or other.get("auto")) and not other["ready"]:
            play_turn(trial, rng, other["id"])
    start = len(trial["log"])
    play_turn(trial, rng, hero_id)
    out = []
    for e in trial["log"][start:]:
        if e["type"] == "card" and e.get("actor") == h["name"]:
            aim = e.get("target_id")
            out.append({"card": e["card"], "target": aim if aim != hero_id else None})
        elif e["type"] == "belt" and e.get("actor") == h["name"]:
            out.append({"card": e["item"], "target": None})
    return out


def play_turn(battle: dict[str, Any], rng: random.Random, hero_id: str) -> None:
    """Play this hero's hand until nothing worth playing is left. Doesn't end the turn."""
    h = eng.get(battle, hero_id)
    if h["belt"] and h["hp"] < h["max_hp"] * 0.3:
        best = max(
            range(len(h["belt"])), key=lambda i: int(h["belt"][i].get("heal", 0))
        )
        eng.use_belt(battle, hero_id, best)
    for _ in range(MAX_PLAYS):
        if battle["status"] != "active" or h["actions"] < 0 or not eng.alive(h):
            return  # a hero can fall on their own turn (a foe's Thorns, an HP cost)
        options = []
        for c in h["hand"]:
            if not eng.playable(battle, h, c)[0] or not _allowed(battle, h, c):
                continue
            score, target = _score(battle, h, c)
            if c["target"] in ("foe", "row") and target is None:
                continue
            options.append((score, c["uid"], target))
        options = [o for o in options if o[0] > 0.15]
        if not options:
            return
        _, uid, target = max(options, key=lambda o: o[0])
        eng.play_card(battle, rng, hero_id, uid, target)
