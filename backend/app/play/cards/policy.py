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


def _damage(card: dict[str, Any], effects: list[dict[str, Any]]) -> int:
    return sum(
        int(e.get("amount", 0)) * int(e.get("hits", 1))
        for e in effects
        if e["do"] == "damage"
    )


def _effects(h: dict[str, Any], card: dict[str, Any]) -> list[dict[str, Any]]:
    if card.get("spend") and not eng.can_pay(h, card):
        return card.get("fallback") or []
    return card["effects"]


def _score(
    battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any]
) -> tuple[float, str | None]:
    """How good playing this card is right now, and at whom."""
    effects = _effects(h, card)
    cost = max(0.5, card["cost"])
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
                    d = st.attack_damage(dmg, h["statuses"], f["statuses"], battle.get("status_defs"))
                    if (
                        "followup" in card.get("keywords", [])
                        and f["id"] in battle["setups"]
                    ):
                        d = int(d * 1.5)
                    through = max(0, d - f["guard"])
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
    if card["target"] == "ally" and target is None:
        target = h["id"]
    if (
        card.get("spend")
        and eng.can_pay(h, card)
        and not _hard_fight(battle)
        and h["hp"] > h["max_hp"] * 0.4
    ):
        score *= 0.55  # keep slots and pool points for the hard fights
    return score / cost, target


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
        if battle["status"] != "active" or h["actions"] < 0:
            return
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
