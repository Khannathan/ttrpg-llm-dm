"""The card fight: rounds of a hero phase, then a foe phase. Run entirely by code.

1. Foes reveal intents: each shows its next move (attack N at a hero, guard, a special...).
2. Heroes draw up to 5 cards and get 3 Action points. Last round's Guard is gone.
3. Hero phase: every hero plays cards, in any order (all at once with friends). Companions
   and heroes whose player is away are played by ``policy``.
4. A hero ends their turn: unplayed cards are discarded, except those with Keep.
5. Foe phase: each foe does what its intent showed, left to right. Statuses tick.
6. An empty draw pile is refilled by shuffling the discard pile.

A battle is a plain dict, so it saves as JSON in the play state. Every function here
takes the ``random.Random`` to use, so tests and the simulator can be seeded.

The d20 is kept for what it does best: fleeing, demanding a surrender, and foe morale.
"""

from __future__ import annotations

import copy
import random
import sys
import time
import uuid
from typing import Any

from app.play import tactics as tac
from app.play.cards import abilities as cab
from app.play.cards import blocks as blk
from app.play.cards import catalog as cat
from app.play.cards import foes as foe_
from app.play.cards import gimmicks as gm
from app.play.cards import traits as tr
from app.play.cards import statuses as st
from app.rules import abilities as abl

ACTIONS = 3
HAND_SIZE = 5
MAX_HAND = 10
MAX_GAINED_ACTIONS = 2  # from cards, per turn
MAX_GAINED_DRAWS = 3
MAX_ROUNDS = 40


class CardError(ValueError):
    """A move the rules don't allow; the message says why, for the player."""


# ---- building a fight ---------------------------------------------------------------


# Hard caps, whatever a world's numbers say (free rein): Guard or Ward never above this many
# times the fighter's max HP, and no blow above this many times its target's max HP.
DEFENSE_CAP = 3
HIT_CAP = 3

def hero(
    name: str,
    hp: int,
    max_hp: int,
    deck: list[dict[str, Any]],
    *,
    uid: str = "pc",
    row: str = "front",
    controlled: str = "player",
    character_id: str | None = None,
    role: str = "martial",
    level: int = 1,
    resources: dict[str, Any] | None = None,
    belt: list[dict[str, Any]] | None = None,
    passives: list[dict[str, Any]] | None = None,
    gimmick: str | None = None,
    growth: dict[str, Any] | None = None,
    stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A party fighter: a player's hero or a companion (``controlled="ai"``). ``passives``
    come from their cape, ring, amulet and unique gear (see ``cards.gear``); ``gimmick``
    is their class's signature mechanic (``cards.gimmicks``), ``growth`` what it has built
    up between fights."""
    return {
        "gimmick": {"id": gimmick, "state": {}, "growth": copy.deepcopy(growth or {})} if gm.get(gimmick) else None,
        "id": uid,
        "name": name,
        "side": "party",
        "hp": hp,
        "max_hp": max_hp,
        "guard": 0,
        "ward": 0,
        "statuses": {},
        "row": row,
        "controlled": controlled,
        "auto": False,
        "character_id": character_id,
        "role": role,
        "level": level,
        "deck": _unique(deck),  # the hero's own cards, untouched by the fight
        "draw": [],
        "hand": [],
        "discard": [],
        "faded": [],
        "actions": 0,
        "gained": {"action": 0, "draw": 0},
        "resources": copy.deepcopy(resources or {}),
        "belt": copy.deepcopy(belt or []),
        "passives": [
            {"kind": p["kind"], "n": int(p["n"]), "source": p.get("source", ""), **({"def": p["def"]} if p.get("def") else {})}
            for p in passives or []
        ],
        "ready": False,
        "played_turn": 0,  # cards played this turn (conditions, scaling)
        "last_card": None,  # the last card played this turn (replay)
        "next": [],  # effects waiting for the start of next turn
        "next_hand": [],  # Echo copies waiting for next turn's hand
        "order": "free",  # companions: free / focus / hold
        "focus_id": None,
        "out": "",
        "stats": copy.deepcopy(stats or {}),  # armour, saves and ability stats (cards.abilities)
    }


def _unique(deck: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copies of the cards, each with its own uid (a deck may hold the same card twice)."""
    out, seen = [], set()
    for c in deck:
        c = copy.deepcopy(c)
        while not c.get("uid") or c["uid"] in seen:
            c["uid"] = uuid.uuid4().hex[:8]
        seen.add(c["uid"])
        out.append(c)
    return out


def start_battle(
    rng: random.Random,
    heroes: list[dict[str, Any]],
    enemy_specs: list[dict[str, Any]],
    difficulty: str = "normal",
    ambush: str | None = None,
    helpers: list[dict[str, Any]] | None = None,
    foe_level: int | None = None,
    foe_hp: float | None = None,
    status_defs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Size the foes for the party, shuffle every deck, and begin round 1.

    ``foe_level``: foes of this level whatever the party's (a grind spot), hitting as hard
    as they would against a hero of ``foe_hp`` HP.

    ``helpers`` (someone a friendly faction sent) join after the foes are sized, so they
    are real help rather than a reason for more foes.

    ``ambush``: "party" if the heroes were caught out (the foes act first), "foes" if the
    heroes caught the foes (the foes lose their first move).

    ``status_defs``: the world's invented statuses (statuses.py); they stand in for the
    game's own on every foe's moves and every hero's cards.
    """
    party = [h for h in heroes if h["hp"] > 0]
    if not party:
        raise CardError("Nobody is able to fight")
    level = max(1, round(sum(int(h.get("level", 1)) for h in party) / len(party)))
    health = sum(h["hp"] for h in party) / max(1, sum(h["max_hp"] for h in party))
    specs = foe_.fit(enemy_specs, party_size=len(party), health=health)
    extra = (
        foe_.room(specs, party_size=len(party), health=health)
        if len(party) > 1
        else 1.0
    )
    damage_scale = (sum(h["max_hp"] for h in party) / len(party)) / foe_.BASE_HERO_HP
    if foe_level:
        level = max(1, int(foe_level))
        if foe_hp:
            damage_scale = foe_hp / foe_.BASE_HERO_HP
    damage_scale *= cab.foe_match(party)  # foes come ready for the party's armour and footwork
    foes = [
        foe_.build(spec, f"e{i + 1}", level, damage_scale, difficulty, rng, extra)
        for i, spec in enumerate(specs)
    ]
    defs = st.as_defs(status_defs)
    feat_defs = {p["def"]["id"]: p["def"] for h in party for p in h.get("passives") or [] if p["kind"] == "feat" and p.get("def")}
    if feat_defs:  # the heroes' feats (accessories) ride along like the world's statuses
        defs = {**(defs or {}), **feat_defs}
    for f in foes:
        for move in f["pattern"]:
            st.localize_move(move, defs, f["name"])
    party = party + [h for h in helpers or [] if h["hp"] > 0]
    for h in party:
        h["draw"] = [copy.deepcopy(st.localize_card(c, defs)) for c in h["deck"]]
        rng.shuffle(h["draw"])
        # Opening cards go on top, so they're in the first hand.
        h["draw"].sort(key=lambda c: "opening" not in c.get("keywords", []))
    battle: dict[str, Any] = {
        # From the fight's own dice, so a seeded fight (the simulator, tests) plays the same
        # every time: the morale roll is seeded by it.
        "id": f"{rng.getrandbits(32):08x}",
        "kind": "cards",
        "round": 0,
        "status": "active",
        "fighters": party + foes,
        "log": [],
        "setups": [],
        "start_foes": len(foes),
        "leader_down": False,
        "morale_checked": False,
        "shaken": False,
        "level": level,
        "difficulty": difficulty,
    }
    if defs:
        battle["status_defs"] = defs
    _log(battle, "start", foes=[f["name"] for f in foes])
    for h in helpers or []:
        _log(battle, "reinforcement", actor=h["name"])
    for h in party:
        for p in h.get("passives") or []:
            if p["kind"] == "ward_start":
                h["ward"] += p["n"]
            elif p["kind"] == "might_start":
                st.add(h["statuses"], "might", p["n"])
            elif p["kind"] == "feat" and p.get("def"):
                st.add(h["statuses"], p["def"]["id"], p["n"], defs)
            else:
                continue
            _log(battle, "passive", actor=h["name"], source=p["source"], kind=p["kind"], n=p["n"])
    for h in list(party):
        g = gm.of_fighter(h)
        if g:
            g.setup(battle, h, h["gimmick"].get("growth") or {}, rng)
    if ambush == "party":
        _log(battle, "ambush", by="foes")
        _set_intents(battle, rng)
        _foe_phase(battle, rng)
    elif ambush == "foes":
        _log(battle, "ambush", by="party")
        for f in foes:
            st.add(f["statuses"], "stunned", 1, defs)
    if battle["status"] == "active":
        _start_round(battle, rng)
    advance(battle, rng)
    return battle


# ---- lookups ------------------------------------------------------------------------


def get(battle: dict[str, Any], fid: str) -> dict[str, Any]:
    for f in battle["fighters"]:
        if f["id"] == fid:
            return f
    raise CardError("Nobody by that name is in this fight")


def alive(f: dict[str, Any]) -> bool:
    return f["hp"] > 0 and not f.get("out")


def party(battle: dict[str, Any]) -> list[dict[str, Any]]:
    return [f for f in battle["fighters"] if f["side"] == "party" and alive(f)]


def foes(battle: dict[str, Any]) -> list[dict[str, Any]]:
    return [f for f in battle["fighters"] if f["side"] == "foe" and alive(f)]


def player_heroes(battle: dict[str, Any]) -> list[dict[str, Any]]:
    return [f for f in party(battle) if f["controlled"] == "player"]


def _log(battle: dict[str, Any], type_: str, **data: Any) -> dict[str, Any]:
    entry = {"type": type_, "round": battle["round"], **data}
    if battle.get("status_defs") and isinstance(data.get("status"), str):
        d = st.lookup(data["status"], battle["status_defs"])
        if d and data["status"] not in st.BASE:
            entry["word"] = d["word"]
    battle["log"].append(entry)
    return entry


def xp_total(battle: dict[str, Any]) -> int:
    """XP for foes beaten: full for the fallen and the surrendered, half for those who fled."""
    total = 0
    for f in battle["fighters"]:
        if f["side"] != "foe":
            continue
        if f["hp"] <= 0 or f.get("out") == "surrendered":
            total += f["xp"]
        elif f.get("out") == "fled":
            total += f["xp"] // 2
    return total


# ---- rounds -------------------------------------------------------------------------


def _start_round(battle: dict[str, Any], rng: random.Random) -> None:
    battle["round"] += 1
    battle["setups"] = []
    battle["phase_started"] = time.time()  # for the round timer when friends play together
    _set_intents(battle, rng)
    for h in party(battle):
        _start_turn(battle, h, rng)
    _check_end(battle)
    if battle["round"] > MAX_ROUNDS and battle["status"] == "active":
        # A stalemate: the foes give up the field (no XP for those still standing).
        for f in foes(battle):
            f["out"] = "withdrew"
        _log(battle, "stalemate")
        battle["status"] = "victory"
        _log(battle, "end", status="victory")


def advance(battle: dict[str, Any], rng: random.Random) -> None:
    """Play rounds by themselves while no player is there to act (only companions, or every
    player's hero is being played by the game), until a player must choose or the fight ends."""
    while battle["status"] == "active" and not [
        h for h in player_heroes(battle) if not h.get("auto")
    ]:
        finish_hero_phase(battle, rng)


def _start_turn(battle: dict[str, Any], h: dict[str, Any], rng: random.Random) -> None:
    kg = gm.of_fighter(h)
    h["guard"] = min(h["guard"], kg.keep_guard(battle, h)) if kg else 0
    h["ready"] = False
    h["gained"] = {"action": 0, "draw": 0}
    defs = _defs(battle)
    tick = st.start_of_turn(h["statuses"], defs)
    _tick(battle, h, tick)
    h["actions"] = int(h.get("max_actions") or ACTIONS)
    if tick["skip"]:
        h["actions"] -= 1
    size = (
        HAND_SIZE
        - st.part_total(h["statuses"], "fewer_cards", defs)
        + st.part_total(h["statuses"], "more_cards", defs)
    )
    if battle["round"] == 1:
        size += int((h.get("stats") or {}).get("insight", 0))
        brawn = round(float((h.get("stats") or {}).get("brawn", 0)) * h["max_hp"])
        if brawn:  # Strength: the first blows land on a braced hero
            h["guard"] += brawn
        for p in h.get("passives") or []:
            if p["kind"] == "guard_first":
                h["guard"] += p["n"]
            elif p["kind"] == "draw_first":
                size += p["n"]
    h["played_turn"] = 0
    h["last_card"] = None
    echoes, h["next_hand"] = h.get("next_hand") or [], []
    for c in echoes:
        if len(h["hand"]) < MAX_HAND:
            h["hand"].append(c)
    _draw(h, max(0, size - len(h["hand"])), rng, battle)
    waiting, h["next"] = h.get("next") or [], []
    for e in waiting:
        _trigger(battle, rng, h, {"name": "", "uid": ""}, [e])
    g = gm.of_fighter(h)
    if g and battle["status"] == "active":
        g.start_turn(battle, h, rng)


def _draw(h: dict[str, Any], n: int, rng: random.Random, battle: dict[str, Any] | None = None) -> int:
    drawn = 0
    for _ in range(n):
        if len(h["hand"]) >= MAX_HAND:
            break
        if not h["draw"]:
            if not h["discard"]:
                break
            h["draw"], h["discard"] = h["discard"], []
            rng.shuffle(h["draw"])
        c = h["draw"].pop(0)
        h["hand"].append(c)
        drawn += 1
        if battle is not None and (c.get("on") or {}).get("draw") and battle["status"] == "active":
            _trigger(battle, rng, h, c, c["on"]["draw"])
    return drawn


def _set_intents(battle: dict[str, Any], rng: random.Random) -> None:
    for f in foes(battle):
        if f.get("shaken"):
            f["intent"] = {"kind": "yield" if rng.random() < 0.5 else "flee"}
            continue
        move = copy.deepcopy(f["pattern"][f["step"] % len(f["pattern"])])
        if move["kind"] in ("attack", "afflict", "junk") and not move.get("area"):
            move["target"] = _pick_target(battle, f, rng)
        f["intent"] = move


def _pick_target(
    battle: dict[str, Any], foe: dict[str, Any], rng: random.Random
) -> str | None:
    """Taunting heroes first, then whoever holds the front row; the back row when it's open."""
    heroes = party(battle)
    if not heroes:
        return None
    defs = _defs(battle)
    taunting = [h for h in heroes if st.has_part(h["statuses"], "taunt", defs)]
    if taunting:
        return taunting[0]["id"]
    if tr.has(foe, "stalker"):
        prey = [h for h in heroes if not h.get("minion")] or heroes
        return min(prey, key=lambda h: (h["hp"], h["id"]))["id"]
    if any(not h.get("minion") for h in heroes):  # a minion is only picked out when it taunts
        heroes = [h for h in heroes if not h.get("minion")]
    seen = [h for h in heroes if not (gm.of_fighter(h) and gm.of_fighter(h).hidden(h))]
    if seen:  # a Hidden hero is passed over while anyone else stands
        heroes = seen
    front = [h for h in heroes if h["row"] == "front"]
    reach_back = foe["row"] == "back" and not st.has_part(foe["statuses"], "short_reach", defs)
    pool = heroes if (reach_back or not front) else front
    return rng.choice(pool)["id"]


def retarget_taunts(battle: dict[str, Any], h: dict[str, Any]) -> None:
    for f in foes(battle):
        i = f.get("intent") or {}
        if i.get("target"):
            i["target"] = h["id"]


ORDERS = ("free", "focus", "hold")


def set_order(
    battle: dict[str, Any], ally_id: str, order: str, focus_id: str | None = None
) -> dict[str, Any]:
    """Tell a companion how to play its hand: its own judgment, only hit one foe, or hold back
    (guard, ward and heal only)."""
    if order not in ORDERS:
        raise CardError("Orders are free, focus or hold")
    a = get(battle, ally_id)
    if a["side"] != "party" or a["controlled"] != "ai" or not alive(a):
        raise CardError("Only a companion still standing takes orders")
    if order == "focus":
        f = get(battle, focus_id or "")
        if f["side"] != "foe" or not alive(f):
            raise CardError("Pick a foe that's still fighting")
    a["order"] = order
    a["focus_id"] = focus_id if order == "focus" else None
    return a


def end_turn(battle: dict[str, Any], rng: random.Random, hero_id: str) -> None:
    """A hero is done for this round. Once every player's hero is, the foes act."""
    if battle["status"] != "active":
        raise CardError("The fight is over")
    h = get(battle, hero_id)
    if h["side"] != "party" or not alive(h):
        raise CardError("That hero can't act")
    if h["ready"]:
        raise CardError("You've ended your turn; waiting for the others")
    h["ready"] = True
    _log(battle, "ready", actor=h["name"])
    if all(p["ready"] for p in player_heroes(battle) if not p.get("auto")):
        finish_hero_phase(battle, rng)
        advance(battle, rng)


def time_out(battle: dict[str, Any], rng: random.Random) -> list[str]:
    """The round timer ran out: the game plays the hand of every hero still choosing, then
    the foes act. Returns the names of the heroes it played for."""
    if battle["status"] != "active":
        return []
    late = [h["name"] for h in player_heroes(battle) if not h["ready"] and not h.get("auto")]
    if not late:
        return []
    _log(battle, "timeout", heroes=late)
    finish_hero_phase(battle, rng)
    advance(battle, rng)
    return late


def finish_hero_phase(battle: dict[str, Any], rng: random.Random) -> None:
    """Companions and away players act, hands are discarded, then the foes take their turn."""
    from app.play.cards import policy

    for h in party(battle):
        if battle["status"] != "active":
            return
        if h["controlled"] == "ai" or h.get("auto") or not h["ready"]:
            if h["actions"] > 0 and not h["ready"]:
                policy.play_turn(battle, rng, h["id"])
            h["ready"] = True
    if battle["status"] != "active":
        return
    gm.hook("phase_end", battle, rng)
    _claim(battle)
    if battle["status"] != "active":
        return
    for h in party(battle):
        _end_turn(battle, h, rng)
    _foe_phase(battle, rng)
    if battle["status"] == "active":
        _start_round(battle, rng)


def _end_turn(battle: dict[str, Any], h: dict[str, Any], rng: random.Random | None = None) -> None:
    rng = rng or random.Random(battle["id"] + str(battle["round"]) + h["id"])
    for c in list(h["hand"]):  # what hurts (or helps) while it's held
        held = (c.get("on") or {}).get("held")
        if held and alive(h) and battle["status"] == "active":
            _trigger(battle, rng, h, c, held)
    keep_all = h.pop("_keep_all", False)
    kept, gone = [], []
    for c in h["hand"]:
        c.pop("_discount", None)
        kws = c.get("keywords", [])
        if "volatile" in kws:
            _fade(battle, rng, h, c)
        elif keep_all or "keep" in kws or "charge" in kws:
            if "charge" in kws:
                _grow_charge(c, battle)
            kept.append(c)
        else:
            gone.append(c)
    h["discard"].extend(gone)
    h["hand"] = kept
    g = gm.of_fighter(h)
    if g and battle["status"] == "active":
        g.end_turn(battle, h, rng)
    _tick(battle, h, st.end_of_turn(h["statuses"], _defs(battle)))


def _claim(battle: dict[str, Any]) -> None:
    """Reckoning: a foe whose Reckoning has reached its HP falls as the heroes' phase ends."""
    for f in foes(battle):
        n = int(f["statuses"].get("reckoning", 0))
        if n and n >= f["hp"]:
            _log(battle, "claimed", target=f["name"], stacks=n)
            f["hp"] = 0
            _down(battle, f)
            if battle["status"] != "active":
                return


def _grow_charge(c: dict[str, Any], battle: dict[str, Any]) -> None:
    step = max(1, round(blk.CHARGE_STEP * cat.power(int(battle.get("level", 1)))))
    for e in c["effects"]:
        if e["do"] == "damage" and "amount" in e:
            e["amount"] = int(e["amount"]) + step
            c["charged"] = int(c.get("charged", 0)) + step
            break


def _fade(battle: dict[str, Any], rng: random.Random, h: dict[str, Any], c: dict[str, Any]) -> None:
    """A card leaves the fight (Fade, Volatile): its 'when it Fades' effects happen."""
    if c.get("type") != "junk":
        h["faded"].append(c)
    _log(battle, "faded", actor=h["name"], card=c["name"])
    fx = (c.get("on") or {}).get("fade")
    if fx and battle["status"] == "active":
        _trigger(battle, rng, h, c, fx)


def _trigger(battle: dict[str, Any], rng: random.Random, h: dict[str, Any], c: dict[str, Any], effects: list[dict[str, Any]]) -> None:
    """Effects that happen by themselves (a trigger, or next turn's): harm goes to a random
    foe this hero can reach, everything else to the hero."""
    for e in effects:
        if battle["status"] != "active" or not alive(h):
            return
        if e["do"] == "action_loss":
            h["actions"] = max(0, h["actions"] - int(e.get("n", 1)))
            continue
        harmful = (e["do"] in ("damage", "status") or e["do"] in blk.ON_FOE) and not e.get("self")
        pseudo = {"name": c.get("name", ""), "uid": c.get("uid", ""), "keywords": [], "effects": [e],
                  "target": "foe" if harmful else "self", "type": "gambit", "cost": 0}  # fmt: skip
        tid = None
        if harmful:
            aims = targets_for(battle, h, {**pseudo, "keywords": ["reach"]})
            if not aims:
                continue
            tid = rng.choice(aims)
        if c.get("name"):
            _log(battle, "trigger", actor=h["name"], card=c["name"])
        _resolve(battle, rng, h, pseudo, [e], tid)


def _foe_phase(battle: dict[str, Any], rng: random.Random) -> None:
    for f in list(foes(battle)):
        if battle["status"] != "active":
            return
        if not alive(f):
            continue
        f["guard"] = 0
        tick = st.start_of_turn(f["statuses"], _defs(battle))
        _tick(battle, f, tick)
        if not alive(f):
            continue
        tr.turn_start(_this, battle, f, rng)
        if tick["skip"]:
            _log(battle, "stunned", actor=f["name"], status=tick["skip"])
        else:
            _act(
                battle,
                f,
                f.get("intent") or {"kind": "attack", "amount": f["hit"]},
                rng,
            )
            f["step"] += 1
        if alive(f):
            _tick(battle, f, st.end_of_turn(f["statuses"], _defs(battle)))
        _check_end(battle)


def _act(
    battle: dict[str, Any], f: dict[str, Any], move: dict[str, Any], rng: random.Random
) -> None:
    kind = move["kind"]
    if kind == "flee":
        f["out"] = "fled"
        _log(battle, "flee", actor=f["name"])
        return
    if kind == "yield":
        f["out"] = "surrendered"
        _log(battle, "yield", actor=f["name"])
        return
    if kind == "charge":
        _log(battle, "charge", actor=f["name"], label=move.get("label", ""))
        return
    if kind == "guard":
        f["guard"] += move["amount"]
        if move.get("might"):
            st.add(f["statuses"], "might", move["might"])
        if move.get("status_self"):
            st.add(f["statuses"], move["status_self"], int(move.get("stacks_self", 1)), _defs(battle))
        _log(battle, "foe_guard", actor=f["name"], amount=move["amount"])
        return
    if kind == "buff":
        if move.get("status_self"):
            st.add(f["statuses"], move["status_self"], int(move.get("stacks_self", 1)), _defs(battle))
        else:
            st.add(f["statuses"], "might", move.get("might", 1))
        _log(battle, "buff", actor=f["name"], might=move.get("might", 1))
        return
    targets = party(battle)
    if not targets:
        return
    if kind == "area":
        for h in targets:
            _hit(battle, f, h, move["amount"], attack=True, label=move.get("label"))
        return
    target = _living_target(battle, f, move, rng)
    if kind == "attack":
        for _ in range(int(move.get("hits", 1))):
            if not alive(target):
                break
            _hit(battle, f, target, move["amount"], attack=True, label=f["attack_name"])
        tr.attack_bonus(f)
        if move.get("status") and alive(target) and _afflict(battle, f, target, move["status"], int(move.get("stacks", 1))):
            _log(
                battle,
                "status",
                actor=f["name"],
                target=target["name"],
                status=move["status"],
            )
        return
    if kind == "afflict":
        for h in targets if move.get("area") else [target]:
            _afflict(battle, f, h, move["status"], int(move.get("stacks", 1)))
        _log(
            battle,
            "afflict",
            actor=f["name"],
            label=move.get("label", ""),
            status=move["status"],
            target=None if move.get("area") else target["name"],
        )
        return
    if kind == "junk":
        for _ in range(int(move.get("n", 1))):
            target["discard"].append(cat.junk(move["card"], int(battle.get("level", 1))))
        if move.get("status"):
            _afflict(battle, f, target, move["status"], int(move.get("stacks", 1)))
        _log(
            battle,
            "junk",
            actor=f["name"],
            target=target["name"],
            card=move["card"],
            n=move.get("n", 1),
        )


def _living_target(
    battle: dict[str, Any], f: dict[str, Any], move: dict[str, Any], rng: random.Random
) -> dict[str, Any]:
    tid = move.get("target")
    for h in party(battle):
        if h["id"] == tid:
            return h
    return get(battle, _pick_target(battle, f, rng) or party(battle)[0]["id"])


# ---- damage -------------------------------------------------------------------------


def _hit(
    battle: dict[str, Any],
    src: dict[str, Any],
    tgt: dict[str, Any],
    amount: int,
    attack: bool = True,
    label: str | None = None,
    card: str | None = None,
    pierce: bool = False,
) -> int:
    """Damage through Guard (unless it pierces), then Ward, then HP. Returns HP lost."""
    if attack:
        g = gm.of_fighter(src) if src["side"] == "party" else None
        if g:
            amount = g.boost(battle, src, "damage", amount, src.get("_playing"), tgt)
        amount = st.attack_damage(amount, src["statuses"], tgt["statuses"], _defs(battle))
        if src["side"] == "party" and src.get("controlled") == "ai":  # a leader's Presence
            amount = round(amount * (1 + _presence(battle)))
        if src["side"] == "foe" and tgt["side"] == "party":
            ts = tgt.get("stats") or {}
            if ts.get("evasion") and cab.luck(battle, "evade") < float(ts["evasion"]):
                _log(battle, "evade", actor=src["name"], target=tgt["name"])
                return 0
            if ts.get("armor"):
                amount = max(1, round(amount * (1 - float(ts["armor"]))))
    tg = gm.of_fighter(tgt) if tgt["side"] == "party" else None
    if tg and src["side"] == "foe":
        amount = tg.incoming(battle, tgt, src, amount)
    if attack and src["side"] == "party" and tgt["side"] == "foe":
        amount = tr.taken(_this, battle, tgt, amount)
    amount = min(amount, HIT_CAP * tgt["max_hp"])
    guard_before = tgt["guard"]
    if attack and src["side"] == "foe" and tgt["side"] == "party":
        tr.before_hit(src, tgt, amount)
    soaked = 0 if pierce else min(tgt["guard"], amount)
    tgt["guard"] -= soaked
    rest = amount - soaked
    warded = min(tgt["ward"], rest)
    tgt["ward"] -= warded
    rest -= warded
    tgt["hp"] = max(0, tgt["hp"] - rest)
    _log(
        battle,
        "hit",
        actor=src["name"],
        target=tgt["name"],
        amount=amount,
        guarded=soaked + warded,
        lost=rest,
        label=label,
        card=card,
        side=src["side"],
    )
    sg = gm.of_fighter(src) if src["side"] == "party" else None
    if sg and attack and tgt["side"] == "foe" and battle["status"] == "active":
        sg.dealt(battle, src, tgt, rest)
    if tg and battle["status"] == "active" and src["side"] == "foe":
        tg.hit_taken(battle, tgt, src, rest, bool(guard_before) and tgt["guard"] <= 0)
    if attack and src["side"] == "foe" and tgt["side"] == "party" and battle["status"] == "active":
        tr.landed(_this, battle, src, tgt, rest)
    if tgt["hp"] <= 0:
        _down(battle, tgt)
    elif (
        tgt["side"] == "foe"
        and tgt["threat"] == "boss"
        and tgt["phase"] == 1
        and tgt["hp"] <= tgt["max_hp"] // 2
    ):
        tgt["phase"] = 2
        tgt["pattern"] = foe_.phase_two("boss", tgt["hit"])
        tgt["step"] = 0
        st.add(tgt["statuses"], "might", 2)
        _log(battle, "phase", actor=tgt["name"])
    if attack and src["side"] == "party" and tgt["side"] == "foe" and battle["status"] == "active":
        tr.struck(_this, battle, src, tgt)
    return rest


def _presence(battle: dict[str, Any]) -> float:
    """The best Presence among the players' heroes: how much harder their allies hit."""
    return max((float((h.get("stats") or {}).get("presence", 0)) for h in player_heroes(battle) if alive(h)), default=0.0)


def _afflict(battle: dict[str, Any], src: dict[str, Any], tgt: dict[str, Any], status: str, stacks: int) -> bool:
    """A foe's status on a hero: their matching save may shake it off. True if it stuck."""
    defs = _defs(battle)
    chance = cab.resist_chance(tgt, status, defs) if tgt["side"] == "party" else 0.0
    if chance and cab.luck(battle, "resist") < chance:
        _log(battle, "resist", actor=src["name"], target=tgt["name"], status=status,
             save=cab.save_for(status, defs))  # fmt: skip
        return False
    return st.add(tgt["statuses"], status, stacks, defs)


def _defs(battle: dict[str, Any]) -> st.Defs:
    return battle.get("status_defs")


def _tick(battle: dict[str, Any], f: dict[str, Any], tick: dict[str, Any]) -> None:
    """A turn's harm, mending and Guard from statuses."""
    if tick.get("guard"):
        f["guard"] += tick["guard"]
    if tick.get("mended"):
        healed = min(tick["mended"], f["max_hp"] - f["hp"])
        if healed:
            f["hp"] += healed
            _log(battle, "heal", actor=f["name"], target=f["name"], amount=healed)
    for name, amount in tick["lost"]:
        if alive(f):
            _lose(battle, f, amount, name)


def _lose(battle: dict[str, Any], f: dict[str, Any], amount: int, why: str) -> None:
    """HP lost to a status (Guard doesn't help)."""
    f["hp"] = max(0, f["hp"] - amount)
    _log(battle, "tick", target=f["name"], amount=amount, status=why)
    if f["hp"] <= 0:
        _down(battle, f)


def _down(battle: dict[str, Any], f: dict[str, Any]) -> None:
    if f["side"] == "foe" and tr.falling(_this, battle, f):
        return
    _log(battle, "down", target=f["name"], side=f["side"])
    if f.get("minion"):
        try:
            owner = get(battle, f["minion"])
        except CardError:
            owner = None
        g = gm.of_fighter(owner) if owner else None
        if g:
            g.minion_down(battle, owner, f)
    if f["side"] == "party" and not f.get("minion"):
        for m in [x for x in battle["fighters"] if x.get("minion") == f["id"] and alive(x)]:
            m["out"] = "unbound"  # a bound servant falls with its master
            _log(battle, "unbound", target=m["name"])
    if f["side"] == "foe":
        gm.hook("foe_down", battle, f)
        tr.fell(_this, battle, f)
        if f["threat"] in ("boss", "elite") and battle["start_foes"] > 1:
            battle["leader_down"] = True
        _morale(battle)
    _check_end(battle)


def _morale(battle: dict[str, Any]) -> None:
    """Once half the foes are gone or their leader falls, the rest may lose their nerve."""
    left = foes(battle)
    gone = battle["start_foes"] - len(left)
    if battle["morale_checked"] or not left or battle["start_foes"] < 2:
        return
    if gone * 2 < battle["start_foes"] and not battle["leader_down"]:
        return
    battle["morale_checked"] = True
    dc = tac.morale_dc(battle["leader_down"])
    rng = random.Random(battle["id"] + str(battle["round"]))
    for f in left:
        if f["threat"] == "boss":
            continue
        if rng.randint(1, 20) + f["save_bonus"] < dc:
            f["shaken"] = True
            battle["shaken"] = True
            _log(battle, "shaken", actor=f["name"])


def _check_end(battle: dict[str, Any]) -> bool:
    if battle["status"] != "active":
        return True
    if not foes(battle):
        battle["status"] = "victory"
    elif not [p for p in party(battle) if not p.get("minion")]:
        battle["status"] = (
            "fled"
            if any(
                f.get("out") == "fled"
                for f in battle["fighters"]
                if f["side"] == "party"
            )
            else "defeat"
        )
    else:
        return False
    _log(battle, "end", status=battle["status"])
    return True


# ---- playing cards ------------------------------------------------------------------


def _reachable(
    battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any], f: dict[str, Any]
) -> bool:
    """Melee can't reach the back row while foes hold the front."""
    if f["row"] == "front":
        return True
    reach = "reach" in card.get("keywords", []) and not st.has_part(h["statuses"], "short_reach", _defs(battle))
    return reach or not any(x["row"] == "front" for x in foes(battle))


def can_pay(h: dict[str, Any], card: dict[str, Any]) -> bool:
    """Whether the hero can pay this card's slot, points, use or pool points right now."""
    sp = card.get("spend")
    if not sp:
        return True
    ok, _ = abl.can_use(
        {"tier": sp["tier"], "kind": sp["kind"], "id": sp["id"]}, h["resources"]
    )
    return ok


def cost_of(h: dict[str, Any], card: dict[str, Any]) -> int:
    """What this card costs right now: X cards take every Action left; discounts apply."""
    if card.get("x"):
        return max(1, h["actions"])
    return max(0, int(card["cost"]) - int(card.get("_discount", 0)))


def playable(
    battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any]
) -> tuple[bool, str]:
    if battle["status"] != "active":
        return False, "The fight is over"
    if h["ready"]:
        return False, "You've ended your turn"
    if "unplayable" in card.get("keywords", []):
        return False, "Can't be played"
    cost = cost_of(h, card)
    if cost > h["actions"]:
        return False, f"Needs {cost} Action{'s' if cost != 1 else ''}"
    if card.get("hp_cost") and h["hp"] <= int(card["hp_cost"]):
        return False, "Not enough HP to pay for it"
    if card.get("gimmick"):
        g = gm.of_fighter(h)
        if g and g.id == card["gimmick"]:
            ok, why = g.can_pay(h, card)
            if not ok:
                return False, why
    if card.get("spend") and not can_pay(h, card) and not card.get("fallback"):
        return False, "Nothing left to power it; rest to recover"
    return True, ""


def targets_for(
    battle: dict[str, Any], h: dict[str, Any], card: dict[str, Any]
) -> list[str]:
    """Who this card may be aimed at (empty when it needs no aim)."""
    t = card["target"]
    if t in ("foe", "row"):
        return [f["id"] for f in foes(battle) if _reachable(battle, h, card, f)]
    if t == "ally":
        return [p["id"] for p in party(battle)]
    return []


def play_card(
    battle: dict[str, Any],
    rng: random.Random,
    hero_id: str,
    uid: str,
    target_id: str | None = None,
) -> dict[str, Any]:
    """Play a card from a hero's hand. Returns the log entry for it."""
    h = get(battle, hero_id)
    if h["side"] != "party" or not alive(h):
        raise CardError("That hero can't act")
    card = next((c for c in h["hand"] if c["uid"] == uid), None)
    if not card:
        raise CardError("That card isn't in your hand")
    ok, why = playable(battle, h, card)
    if not ok:
        raise CardError(why)
    aims = targets_for(battle, h, card)
    if card["target"] in ("foe", "row", "ally"):
        if target_id is None:
            target_id = (
                h["id"]
                if card["target"] == "ally"
                else (aims[0] if len(aims) == 1 else None)
            )
        if target_id not in aims:
            raise CardError("Pick a target this card can reach")
    effects = card["effects"]
    spent = ""
    if card.get("spend"):
        sp = card["spend"]
        if can_pay(h, card):
            spent = abl.spend(
                {"tier": sp["tier"], "kind": sp["kind"], "id": sp["id"]}, h["resources"]
            )
        else:
            effects = card["fallback"] or []
            spent = "weakened: nothing left to power it"
    paid = cost_of(h, card)
    x = paid if card.get("x") else 1
    h["actions"] -= paid
    h["hand"] = [c for c in h["hand"] if c["uid"] != uid]
    card.pop("_discount", None)
    entry = _log(
        battle,
        "card",
        actor=h["name"],
        card=card["name"],
        cost=paid,
        spent=spent,
        target=get(battle, target_id)["name"] if target_id else None,
        target_id=target_id,
    )
    if card.get("hp_cost"):
        _lose(battle, h, int(card["hp_cost"]), "price")
    g = gm.of_fighter(h)
    if g and card.get("gimmick") == g.id:
        g.pay(battle, h, card)
    h["_playing"] = card
    try:
        for _ in range(1 + (g.extra_plays(battle, h, card) if g else 0)):
            if battle["status"] == "active" and alive(h):
                _resolve(battle, rng, h, card, _times(effects, x) if x != 1 else effects, target_id)
    finally:
        h.pop("_playing", None)
    h["played_turn"] = int(h.get("played_turn", 0)) + 1
    h["last_card"] = copy.deepcopy(card)
    _after_play(battle, rng, h, card)
    if g and battle["status"] == "active":
        g.card_played(battle, h, card, rng)
    return entry


def _times(effects: list[dict[str, Any]], x: int) -> list[dict[str, Any]]:
    """An X card's effects with every number multiplied by X."""
    out = []
    for e in effects:
        e = dict(e)
        for k in ("amount", "stacks", "n"):
            if k in e and e["do"] != "action":
                e[k] = int(e[k]) * x
        out.append(e)
    return out


def _after_play(battle: dict[str, Any], rng: random.Random, h: dict[str, Any], card: dict[str, Any]) -> None:
    """Where a played card goes: Faded, back on top of the deck (Recycle) or the discard
    pile; an Echo leaves a half-strength copy for next turn."""
    kws = card.get("keywords", [])
    if card.get("charged"):  # a Charge card starts over once it's played
        for e in card["effects"]:
            if e["do"] == "damage" and "amount" in e:
                e["amount"] = max(1, int(e["amount"]) - int(card["charged"]))
                break
        card["charged"] = 0
    if "fade" in kws or card["type"] == "junk":
        _fade(battle, rng, h, card)
    elif "recycle" in kws:
        h["draw"].insert(0, card)
    else:
        h["discard"].append(card)
    if "echo" in kws and card["type"] != "junk":
        h.setdefault("next_hand", []).append(_echo(card))


def _echo(card: dict[str, Any]) -> dict[str, Any]:
    c = cat.copy_card(card)
    for e in c["effects"]:
        for k in ("amount", "stacks"):
            if k in e:
                e[k] = max(1, int(e[k]) // 2)
    c["keywords"] = [k for k in c["keywords"] if k not in ("echo", "recycle", "keep")] + ["fade"]
    c["spend"], c["fallback"] = None, None
    c["name"] = f"{card['name']} (echo)"
    c["key"] = f"echo:{card.get('key', '')}"
    return c


def _aimed(
    battle: dict[str, Any],
    h: dict[str, Any],
    card: dict[str, Any],
    target_id: str | None,
) -> list[dict[str, Any]]:
    t = card["target"]
    if t == "foe":
        return [get(battle, target_id)] if target_id else []
    if t == "row":
        row = get(battle, target_id)["row"] if target_id else "front"
        return [f for f in foes(battle) if f["row"] == row]
    if t == "all_foes":
        return foes(battle)
    if t == "ally":
        return [get(battle, target_id or h["id"])]
    if t == "all_allies":
        return party(battle)
    if t == "self":
        return [h]
    return []


def _holds(battle: dict[str, Any], h: dict[str, Any], e: dict[str, Any], f: dict[str, Any] | None) -> bool:
    """Whether an effect's condition (``if``) holds, for this target."""
    c = e.get("if")
    if not c:
        return True
    if c == "first":
        return int(h.get("played_turn", 0)) == 0
    if c == "third":
        return int(h.get("played_turn", 0)) >= 2
    if c == "wounded":
        return h["hp"] * 2 < h["max_hp"]
    if c == "hand_empty":
        return not h["hand"]
    if c == "guarded":
        return h["guard"] > 0
    if f is None or f["side"] != "foe":
        return False
    if c == "foe_has":
        return f["statuses"].get(e.get("if_status", ""), 0) > 0
    if c == "foe_attacking":
        return (f.get("intent") or {}).get("kind") in ("attack", "area")
    if c == "foe_unguarded":
        return f["guard"] <= 0
    return False


def _scaled(battle: dict[str, Any], h: dict[str, Any], e: dict[str, Any], f: dict[str, Any] | None) -> int:
    """An effect's number with its ``scale`` added (+per for each of something)."""
    base = int(e.get("amount", 0))
    sc = e.get("scale")
    if not sc:
        return base
    of, per = sc.get("of"), int(sc.get("per", 1))
    if of == "guard":
        n = h["guard"]
    elif of == "foe_status":
        n = (f or {}).get("statuses", {}).get(sc.get("status", ""), 0)
    elif of == "played":
        n = int(h.get("played_turn", 0))
    elif of == "hand":
        n = len(h["hand"])
    elif of == "missing":
        n = (h["max_hp"] - h["hp"]) * 10 // max(1, h["max_hp"])
    elif of == "faded":
        n = len(h["faded"])
    elif of == "foes":
        n = len(foes(battle))
    else:
        g = gm.of_fighter(h)
        n = g.count(battle, h, of) if g else 0
    return base + per * n


def _resolve(
    battle: dict[str, Any],
    rng: random.Random,
    h: dict[str, Any],
    card: dict[str, Any],
    effects: list[dict[str, Any]],
    target_id: str | None,
) -> None:
    kws = card.get("keywords", [])
    aimed = _aimed(battle, h, card, target_id)
    main = next((x for x in aimed if x["side"] == "foe"), None)
    defs = _defs(battle)
    for e in effects:
        do = e["do"]
        if do == "damage":
            for f in [x for x in aimed if alive(x)]:
                if not _holds(battle, h, e, f):
                    continue
                lost = 0
                for _ in range(int(e.get("hits", 1))):
                    amount = _roll(rng, e["dice"]) if e.get("dice") else _scaled(battle, h, e, f)
                    if "followup" in kws and f["id"] in battle["setups"]:
                        amount = int(amount * 1.5)
                    if alive(f):
                        lost += _hit(battle, h, f, amount, attack=True, card=card["name"], pierce="pierce" in kws)
                if "drain" in kws and lost and alive(h):
                    healed = min(lost // 2, h["max_hp"] - h["hp"])
                    if healed:
                        h["hp"] += healed
                        _log(battle, "heal", actor=h["name"], target=h["name"], amount=healed)
            continue
        if do in gm.EFFECTS:
            if _holds(battle, h, e, main):
                gm.EFFECTS[do].apply(battle, rng, h, e, aimed, card)
            if battle["status"] != "active" or not alive(h):
                return
            continue
        if do in blk.ON_FOE:
            for f in [x for x in aimed if alive(x) and x["side"] == "foe"]:
                if _holds(battle, h, e, f):
                    _foe_block(battle, h, f, e)
            if battle["status"] != "active":
                return
            continue
        if not _holds(battle, h, e, main):
            continue
        if do == "guard":
            g = gm.of_fighter(h)
            for f in aimed if card["target"] in ("self", "ally", "all_allies") else [h]:
                amount = _scaled(battle, h, e, main)
                if g:
                    amount = g.boost(battle, h, "guard", amount, card)
                f["guard"] = min(f["guard"] + amount, DEFENSE_CAP * f["max_hp"])
                _log(battle, "guard", actor=h["name"], target=f["name"], amount=amount)
        elif do == "ward":
            for f in aimed if card["target"] in ("self", "ally", "all_allies") else [h]:
                amount = _scaled(battle, h, e, main)
                f["ward"] = min(f["ward"] + amount, DEFENSE_CAP * f["max_hp"])
                _log(battle, "ward", actor=h["name"], target=f["name"], amount=amount)
        elif do == "heal":
            for f in aimed if card["target"] in ("self", "ally", "all_allies") else [h]:
                more = 1 + float((f.get("stats") or {}).get("resolve", 0))
                healed = min(round(_scaled(battle, h, e, main) * more), f["max_hp"] - f["hp"])
                f["hp"] += healed
                _log(battle, "heal", actor=h["name"], target=f["name"], amount=healed)
        elif do == "status":
            for f in [x for x in aimed if alive(x)]:
                st.add(f["statuses"], e["status"], int(e.get("stacks", 1)), defs)
                _log(battle, "status", actor=h["name"], target=f["name"], status=e["status"])
        elif do == "might":
            st.add(h["statuses"], "might", int(e["amount"]))
        elif do == "cleanse":
            for f in aimed if card["target"] in ("self", "ally", "all_allies") else [h]:
                gone = st.cleanse(f["statuses"], e.get("tag", "debuff"), defs)
                if gone:
                    _log(battle, "cleanse", actor=h["name"], target=f["name"], gone=gone)
        elif do == "draw":
            n = min(int(e.get("n", 1)), MAX_GAINED_DRAWS - h["gained"]["draw"])
            h["gained"]["draw"] += max(0, n)
            _draw(h, max(0, n), rng, battle)
        elif do == "action":
            n = min(int(e.get("n", 1)), MAX_GAINED_ACTIONS - h["gained"]["action"])
            h["gained"]["action"] += max(0, n)
            h["actions"] += max(0, n)
        elif do == "action_loss":
            h["actions"] = max(0, h["actions"] - int(e.get("n", 1)))
        else:
            _self_block(battle, rng, h, e)
        if battle["status"] != "active" or not alive(h):
            return
    if "setup" in kws and target_id and card["target"] in ("foe", "row"):
        battle["setups"].append(target_id)
    if "taunt" in kws:
        st.add(h["statuses"], "taunting")
        retarget_taunts(battle, h)


def _foe_block(battle: dict[str, Any], h: dict[str, Any], f: dict[str, Any], e: dict[str, Any]) -> None:
    """detonate, multiply, spread, strip_guard, shove: things done to a foe."""
    do = e["do"]
    s = e.get("status", "")
    defs = _defs(battle)
    if do == "detonate":
        n = int(f["statuses"].pop(s, 0))
        if n:
            _log(battle, "detonate", actor=h["name"], target=f["name"], status=s, stacks=n)
            _hit(battle, h, f, n * int(e.get("per", 1)), attack=False, card="", pierce=True)
    elif do == "multiply":
        n = int(f["statuses"].get(s, 0))
        if n:
            st.add(f["statuses"], s, n * (int(e.get("times", 2)) - 1), defs)
            _log(battle, "status", actor=h["name"], target=f["name"], status=s)
    elif do == "spread":
        n = int(f["statuses"].get(s, 0))
        for other in foes(battle):
            if other is not f and n:
                st.add(other["statuses"], s, n, defs)
                _log(battle, "status", actor=h["name"], target=other["name"], status=s)
    elif do == "strip_guard":
        if f["guard"]:
            _log(battle, "strip", actor=h["name"], target=f["name"], amount=f["guard"])
        f["guard"] = 0
    elif do == "shove":
        f["row"] = "back" if f["row"] == "front" else "front"
        _log(battle, "shove", actor=h["name"], target=f["name"], row=f["row"])


def _self_block(battle: dict[str, Any], rng: random.Random, h: dict[str, Any], e: dict[str, Any]) -> None:
    """The library's effects that work on the hero's own cards, HP and next turn."""
    do = e["do"]
    n = int(e.get("n", 1))
    if do == "lose_hp":
        _lose(battle, h, _scaled(battle, h, e, None), "price")
    elif do == "discard":
        for _ in range(n):
            if not h["hand"]:
                break
            c = h["hand"].pop(rng.randrange(len(h["hand"])))
            c.pop("_discount", None)
            h["discard"].append(c)
            _log(battle, "discard", actor=h["name"], card=c["name"])
            on = (c.get("on") or {}).get("discard")
            if on:
                _trigger(battle, rng, h, c, on)
            if "sly" in c.get("keywords", []) and battle["status"] == "active":
                _sly(battle, rng, h, c)
    elif do == "create":
        for _ in range(n):
            t = blk.token(e.get("card", "spark"), int(h.get("level", 1)))
            to = e.get("to", "hand")
            if to == "hand" and len(h["hand"]) < MAX_HAND:
                h["hand"].append(t)
            elif to == "draw":
                h["draw"].insert(rng.randint(0, len(h["draw"])), t)
            else:
                h["discard"].append(t)
        _log(battle, "create", actor=h["name"], card=blk.TOKENS.get(e.get("card", "spark"), {}).get("name", ""), n=n)
    elif do == "retrieve":
        best = sorted((c for c in h["discard"] if c["type"] != "junk"), key=lambda c: (-int(c["cost"]), c["uid"]))
        for c in best[:n]:
            if len(h["hand"]) >= MAX_HAND:
                break
            h["discard"].remove(c)
            h["hand"].append(c)
    elif do == "scry":
        top, h["draw"] = h["draw"][:n], h["draw"][n:]
        junk = [c for c in top if c["type"] == "junk"]
        h["discard"].extend(junk)
        h["draw"] = [c for c in top if c["type"] != "junk"] + h["draw"]
        if junk:
            _log(battle, "scry", actor=h["name"], gone=[c["name"] for c in junk])
    elif do == "cost_down":
        options = [c for c in h["hand"] if not c.get("x") and cost_of(h, c) > 0]
        if options:
            c = rng.choice(options)
            c["_discount"] = int(c.get("_discount", 0)) + n
    elif do == "next_turn":
        h.setdefault("next", []).extend(copy.deepcopy(e.get("effects") or []))
    elif do == "replay":
        last = h.get("last_card")
        if last and last["type"] != "junk" and len(h["hand"]) < MAX_HAND:
            c = cat.copy_card(last)
            c["cost"], c["x"], c["hp_cost"] = 0, False, 0
            c["spend"], c["fallback"] = None, None
            c["keywords"] = [k for k in c["keywords"] if k not in ("echo", "recycle", "keep", "charge")] + ["fade"]
            h["hand"].append(c)
    elif do == "fade_junk":
        for c in [c for c in h["hand"] if c["type"] == "junk"]:
            h["hand"].remove(c)
            _fade(battle, rng, h, c)
    elif do == "add_junk":
        for _ in range(n):
            h["discard"].append(cat.junk(e.get("card", "wound"), int(h.get("level", 1))))
    elif do == "keep_hand":
        h["_keep_all"] = True


def _sly(battle: dict[str, Any], rng: random.Random, h: dict[str, Any], c: dict[str, Any]) -> None:
    """A Sly card discarded by another card plays itself, free, at a foe it can reach."""
    aims = targets_for(battle, h, c)
    tid = None
    if c["target"] in ("foe", "row"):
        if not aims:
            return
        tid = rng.choice(aims)
    elif c["target"] == "ally":
        tid = h["id"]
    _log(battle, "sly", actor=h["name"], card=c["name"])
    _resolve(battle, rng, h, c, c["effects"] if not c.get("spend") else (c.get("fallback") or []), tid)


def _roll(rng: random.Random, expr: str) -> int:
    from app.rules.dice import Dice

    return Dice(rng).roll(expr).total


# ---- other actions ------------------------------------------------------------------


def use_belt(
    battle: dict[str, Any], hero_id: str, index: int, target_id: str | None = None
) -> int:
    """Drink a potion or eat from the belt: free, any time in the hero phase. Returns HP healed."""
    h = get(battle, hero_id)
    if battle["status"] != "active" or h["ready"] or not alive(h):
        raise CardError("Not now")
    if not 0 <= index < len(h["belt"]):
        raise CardError("Nothing in that slot")
    item = h["belt"].pop(index)
    t = get(battle, target_id or h["id"])
    if t["side"] != "party" or not alive(t):
        raise CardError("Pick someone in your party")
    healed = min(int(item.get("heal", 0)), t["max_hp"] - t["hp"])
    t["hp"] += healed
    h.setdefault("belt_used", []).append(item.get("item_id"))
    _log(
        battle,
        "belt",
        actor=h["name"],
        target=t["name"],
        item=item.get("name", "a potion"),
        amount=healed,
    )
    return healed


def flee(
    battle: dict[str, Any], rng: random.Random, hero_id: str, bonus: int = 0
) -> bool:
    """Run for it: takes the hero's whole turn. d20 + bonus against 10 + the foes still standing
    (at most 18). On a success the party gets away; on a failure the foes act."""
    h = get(battle, hero_id)
    if battle["status"] != "active" or h["ready"] or not alive(h):
        raise CardError("Not now")
    dc = min(18, 10 + len(foes(battle)))
    roll = rng.randint(1, 20)
    ok = roll + bonus >= dc
    _log(battle, "flee_try", actor=h["name"], roll=roll, bonus=bonus, dc=dc, ok=ok)
    if ok:
        for p in party(battle):
            p["out"] = "fled"
        _check_end(battle)
        return True
    h["actions"] = 0
    end_turn(battle, rng, hero_id)
    return False


def demand_surrender(
    battle: dict[str, Any], rng: random.Random, hero_id: str, bonus: int = 0
) -> bool:
    """Once the foes are shaken, a hero may call on them to yield (free, once a round).
    d20 + bonus (Persuasion or Intimidation) against 10 + 2 per foe still standing. Success:
    they all surrender. Failure: anger steels them (Might 1 each)."""
    h = get(battle, hero_id)
    if battle["status"] != "active" or h["ready"] or not alive(h):
        raise CardError("Not now")
    if not battle["shaken"]:
        raise CardError("They aren't ready to give up")
    if battle.get("demanded") == battle["round"]:
        raise CardError("You already called on them this round")
    battle["demanded"] = battle["round"]
    left = foes(battle)
    if any(f["threat"] == "boss" for f in left):
        raise CardError("Their leader would never yield")
    dc = 10 + 2 * len(left)
    roll = rng.randint(1, 20)
    ok = roll + bonus >= dc
    _log(battle, "demand", actor=h["name"], roll=roll, bonus=bonus, dc=dc, ok=ok)
    if ok:
        for f in left:
            f["out"] = "surrendered"
        _check_end(battle)
    else:
        for f in left:
            st.add(f["statuses"], "might", 1)
    return ok


# ---- what the players see -------------------------------------------------------------


def describe_intent(f: dict[str, Any], battle: dict[str, Any]) -> str:
    """'Attack 7 on Mira', 'Guard 6', 'Draws breath...' in words."""
    i = f.get("intent") or {}
    names = {x["id"]: x["name"] for x in battle["fighters"]}
    k = i.get("kind")
    on = f" on {names.get(i.get('target'), 'someone')}" if i.get("target") else ""
    if k == "attack":
        hits = f" x{i['hits']}" if int(i.get("hits", 1)) > 1 else ""
        extra = f", {i['status']}" if i.get("status") else ""
        if i.get("status"):
            extra = f", {st.word(i['status'], _defs(battle))}"
        flat = sum(n for k, n in f["statuses"].items() if not k.startswith("_") and any(
            p["part"] == "stronger" for p in (st.lookup(k, _defs(battle)) or {}).get("parts", [])))
        return f"Attack {i['amount'] + flat}{hits}{on}{extra}"
    if k == "area":
        return (
            f"{(i.get('label') or 'A blast').capitalize()}: {i['amount']} to everyone"
        )
    if k == "charge":
        return (i.get("label") or "Gathers strength").capitalize()
    if k == "guard":
        return f"Guard {i['amount']}" + (" and grow stronger" if i.get("might") else "")
    if k == "buff":
        return f"Grows stronger (Might {i.get('might', 1)})"
    if k == "afflict":
        return f"{(i.get('label') or 'A curse').capitalize()}: {st.word(i['status'], _defs(battle))}" + (
            " on everyone" if i.get("area") else on
        )
    if k == "junk":
        return f"{(i.get('label') or 'Entangle').capitalize()}{on}"
    if k == "flee":
        return "Looking for a way out"
    if k == "yield":
        return "Wavering"
    return "?"


def view(battle: dict[str, Any], hero_id: str | None = None) -> dict[str, Any]:
    """The fight as one player may see it: their own hand, others' hand sizes, every intent."""
    out = {k: v for k, v in battle.items() if k not in ("fighters", "log", "status_defs")}
    out["fighters"] = []
    for f in battle["fighters"]:
        v = {
            k: f[k]
            for k in (
                "id",
                "name",
                "side",
                "hp",
                "max_hp",
                "guard",
                "ward",
                "row",
                "out",
            )
        }
        v["statuses"] = st.describe(f["statuses"], _defs(battle))
        if f["side"] == "foe":
            i = f.get("intent") or {}
            me = next((x for x in battle["fighters"] if x["id"] == hero_id), None)
            resist = None
            if me and i.get("status"):
                resist = {"status": i["status"], "save": cab.save_for(i["status"], _defs(battle)),
                          "chance": round(cab.resist_chance(me, i["status"], _defs(battle)) * 100)}  # fmt: skip
            v.update(
                threat=f["threat"],
                intent=f.get("intent"),
                intent_text=describe_intent(f, battle),
                resist=resist,
                shaken=bool(f.get("shaken")),
                traits=tr.describe(f),
            )
        else:
            if f["controlled"] == "ai":
                from app.play.cards import policy

                v.update(
                    order=f.get("order", "free"),
                    focus_id=f.get("focus_id"),
                    plan=policy.preview(battle, f["id"]) if alive(f) and battle["status"] == "active" else [],
                    helper=bool(f.get("helper")),
                )
            g = gm.of_fighter(f)
            if g:
                v["gimmick"] = {"id": g.id, "name": g.name, **g.view(battle, f)}
                word = f["gimmick"].get("word")
                if word and word != g.resource and v["gimmick"].get("label") == g.resource:
                    v["gimmick"]["label"] = f"{word} ({g.resource})"  # the class's word; cards say the rule's
            if f.get("minion"):
                v["minion"] = f["minion"]
            v.update(
                controlled=f["controlled"],
                character_id=f.get("character_id"),
                actions=f["actions"],
                ready=f["ready"],
                hand_size=len(f["hand"]),
                draw_size=len(f["draw"]),
                discard_size=len(f["discard"]),
                faded_size=len(f["faded"]),
                belt=f["belt"],
            )
            if f["id"] == hero_id:
                v["hand"] = []
                for c in f["hand"]:
                    ok, why = playable(battle, f, c)
                    v["hand"].append(
                        {
                            **c,
                            "text": cat.card_text(c),
                            "playable": ok,
                            "why": why,
                            "targets": targets_for(battle, f, c),
                            "powered": can_pay(f, c),
                            "cost_now": cost_of(f, c),
                        }
                    )
                v["resources"] = f["resources"]
        out["fighters"].append(v)
    out["log"] = battle["log"][-40:]
    out["xp"] = xp_total(battle)
    return out


_this = sys.modules[__name__]  # handed to traits.py, which calls back into the engine
