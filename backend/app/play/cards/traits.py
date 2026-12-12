"""Foe traits: rules from the same library that make foes play differently.

A trait is a small coded rule a foe carries for the whole fight: Thorns hurt whoever strikes
it, a Summoner calls help every third round, a Splitting foe breaks in two when it falls. As
with specials (tactics.py), the DM never picks one: the foe's name, attack and description
are read for words that fit ("thorny", "swarm", "ooze"), and elites and bosses that match
nothing get one by their name's hash, so the same foe always fights the same way.

How many: standard foes only when their words match (one), elites one, bosses two (one below
level 11), minions none. A free rein world's model may name a foe's traits itself
(fr_foes.py); a spec's own ``traits`` list wins.

Every trait has a ``weight``, the share of danger it adds; the foe's HP shrinks by the sum
(never below ``MIN_HP``), so a foe with traits is different rather than harder.
"""

from __future__ import annotations

import hashlib
import random
import re
from typing import Any

MIN_HP = 0.6
MAX_FOES = 6


def _t(name: str, text: str, weight: float, words: tuple[str, ...]) -> dict[str, Any]:
    return {"name": name, "text": text, "weight": weight, "words": words}


TRAITS: dict[str, dict[str, Any]] = {
    "thorns": _t("Thorns", "Each card that strikes it costs the striker HP (a twelfth of its blow).", 0.2,
                 ("thorn", "spike", "spine", "bramble", "barbed", "quill", "razor")),
    "enrage": _t("Enrage", "Below half HP it grows stronger (Might 3).", 0.03,
                 ("rage", "fury", "furious", "berserk", "wrath", "savage", "frenzied")),
    "regenerating": _t("Regenerating", "Recovers a sixtieth of its HP at the start of its turn, unless it is burning.", 0.12,
                       ("regenerat", "troll", "heal", "ooze", "slime", "hydra", "undying flesh")),
    "armored": _t("Armored", "Gains Guard (an eighth of its blow) at the start of each of its turns.", 0.22,
                  ("armor", "armour", "plate", "shell", "carapace", "scale", "iron", "stone", "golem")),
    "shieldbearer": _t("Shield bearer", "At the start of its turn every other foe gains Guard (half its blow).", 0.02,
                       ("shield", "phalanx", "bulwark", "warden", "guardian", "sentinel")),
    "summoner": _t("Summoner", "Every third round it calls a spawn to fight (two at most).", 0.22,
                   ("summon", "brood", "hive", "queen", "mother", "necromancer", "caller", "conjur")),
    "splitting": _t("Splitting", "When it falls it splits into two smaller halves.", 0.16,
                    ("split", "jelly", "amoeba", "swarm", "cube", "mass", "blob")),
    "bursting": _t("Bursting", "When it falls it bursts, hitting every hero for half its blow.", 0.02,
                   ("explod", "burst", "bloat", "volatile", "bomb", "gas", "fungal")),
    "vampiric": _t("Bloodthirsty", "Heals a fifth of the HP its attacks take.", 0.15,
                   ("vampir", "blood", "leech", "drain", "lamprey", "bat", "tick")),
    "sundering": _t("Sundering", "Each of its hits first knocks away Guard equal to a quarter of its damage.", 0.18,
                    ("sunder", "crush", "smash", "siege", "ram", "giant", "ogre", "axe")),
    "swift": _t("Swift", "Its plain attacks strike twice, each for 60%.", 0.1,
                ("swift", "quick", "fast", "agile", "wolf", "cat", "darting", "twin")),
    "spellwarded": _t("Spellwarded", "Starts the fight behind Ward (a sixth of its HP).", 0.1,
                      ("ward", "rune", "arcane", "mage", "sorcer", "warlock", "witch", "glyph")),
    "elusive": _t("Elusive", "The first hit it takes each round deals a third less.", 0.15,
                  ("elusive", "shadow", "ghost", "phantom", "wisp", "blink", "evasive", "sprite")),
    "frenzied": _t("Frenzied", "Each time it attacks it gains Might 1 (up to 4).", 0.05,
                   ("frenzy", "bloodlust", "maddened", "ravenous", "rabid", "starving")),
    "warlord": _t("Warlord", "When another foe falls, every foe gains Might 1.", 0.02,
                  ("warlord", "chief", "captain", "commander", "leader", "general", "king")),
    "wounding": _t("Wounding", "Its attacks leave a Wound in the target's discard pile (once a turn).", 0.06,
                   ("wound", "rend", "claw", "talon", "saw", "jagged", "hook")),
    "dread": _t("Dread", "Its attacks also frighten (1).", 0.15,
                ("dread", "horror", "nightmare", "wraith", "specter", "spectre", "fear")),
    "protector": _t("Protector", "While it stands, other foes take a quarter less damage.", 0.02,
                    ("protect", "priest", "shaman", "totem", "banner", "oracle")),
    "undying": _t("Undying", "The first time it falls it rises again with a quarter of its HP.", 0.25,
                  ("undying", "undead", "lich", "revenant", "phoenix", "skeleton", "zombie", "deathless")),
    "stalker": _t("Stalker", "Attacks the hero with the least HP, whatever their row.", 0.02,
                  ("stalk", "hunt", "assassin", "predator", "ambush", "lurker", "panther")),
}  # fmt: skip


def count(threat: str, level: int) -> int:
    if threat == "boss":
        return 2 if level >= 11 else 1
    return 1 if threat in ("elite", "standard") else 0


def pick(spec: dict[str, Any], threat: str, level: int) -> list[str]:
    """The foe's traits: its own (a spec's ``traits``), then ones its words fit, then (elites
    and bosses) by its name's hash."""
    n = count(threat, level)
    if spec.get("traits") is not None:
        return list(dict.fromkeys(t for t in spec["traits"] if t in TRAITS))[:2]
    if not n:
        return []
    words = f"{spec.get('name', '')} {spec.get('attack_name', '')} {spec.get('description', '')}".lower()
    out = [k for k, t in TRAITS.items() if any(re.search(rf"\b{w}", words) for w in t["words"])]
    out = out[:n]
    if threat == "standard":
        return out
    seed = int(hashlib.sha1(f"{spec.get('name', '')}|{threat}".encode()).hexdigest()[:8], 16)
    rest = [k for k in TRAITS if k not in out]
    random.Random(seed).shuffle(rest)
    return out + rest[: n - len(out)]


def has(f: dict[str, Any], trait: str) -> bool:
    return trait in (f.get("traits") or ())


def describe(f: dict[str, Any]) -> list[dict[str, str]]:
    return [{"id": t, "name": TRAITS[t]["name"], "text": TRAITS[t]["text"]} for t in f.get("traits") or () if t in TRAITS]


def menu() -> str:
    return "\n".join(f"- {k}: {t['text']}" for k, t in TRAITS.items())


# ---- at build ---------------------------------------------------------------------------------


def apply(f: dict[str, Any], traits: list[str]) -> None:
    """Put the traits on a freshly built foe: lighter HP for the danger they add, and the ones
    that change its moves or starting Ward."""
    f["traits"] = list(traits)
    if not traits:
        return
    weight = sum(TRAITS[t]["weight"] for t in traits)
    f["hp"] = f["max_hp"] = max(1, round(f["max_hp"] * max(MIN_HP, 1 - weight)))
    if "swift" in traits:
        for m in f["pattern"]:
            if m["kind"] == "attack" and int(m.get("hits", 1)) == 1:
                m["hits"] = 2
                m["amount"] = max(1, round(m["amount"] * 0.6))
    if "spellwarded" in traits:
        f["ward"] = max(1, f["max_hp"] // 6)


# ---- in the fight -----------------------------------------------------------------------------
# The engine calls these; ``eng`` is passed in to keep the import one way.


def turn_start(eng: Any, battle: dict[str, Any], f: dict[str, Any], rng: random.Random) -> None:
    """At the start of the foe's own turn (after its Guard clears)."""
    tr = f.get("traits") or ()
    if not tr:
        return
    if "armored" in tr:
        f["guard"] += max(1, round(f["hit"] / 8))
    if "regenerating" in tr and f["hp"] < f["max_hp"] and not f["statuses"].get("burning"):
        healed = min(max(1, f["max_hp"] // 60), f["max_hp"] - f["hp"])
        f["hp"] += healed
        eng._log(battle, "heal", actor=f["name"], target=f["name"], amount=healed)
    if "shieldbearer" in tr:
        for o in eng.foes(battle):
            if o is not f:
                o["guard"] += max(1, round(f["hit"] * 0.5))
        eng._log(battle, "trait", actor=f["name"], trait="shieldbearer")
    if "summoner" in tr and battle["round"] % 3 == 0:
        spawns = [o for o in eng.foes(battle) if o.get("spawn_of") == f["id"]]
        if len(spawns) < 2 and len(eng.foes(battle)) < MAX_FOES:
            spawn(eng, battle, f, f"{f['name']}'s spawn", f["max_hp"] // 8, round(f["hit"] * 0.25))


def spawn(eng: Any, battle: dict[str, Any], f: dict[str, Any], name: str, hp: int, hit: int) -> dict[str, Any]:
    n = 1 + sum(1 for x in battle["fighters"] if x["side"] == "foe")
    uid = f"e{n}"
    while any(x["id"] == uid for x in battle["fighters"]):
        n += 1
        uid = f"e{n}"
    s = {"id": uid, "name": name, "side": "foe", "hp": max(1, hp), "max_hp": max(1, hp), "guard": 0, "ward": 0,
         "statuses": {}, "row": f["row"], "threat": "minion", "xp": 0, "hit": max(1, hit),
         "attack_name": f.get("attack_name") or "an attack", "description": "", "special": None,
         "pattern": [{"kind": "attack", "amount": max(1, hit)}], "step": 0,
         "intent": {"kind": "attack", "amount": max(1, hit)}, "phase": 1, "out": "",
         "save_bonus": f.get("save_bonus", 0), "traits": [], "spawn_of": f["id"]}  # fmt: skip
    battle["fighters"].append(s)
    eng._log(battle, "spawn", actor=f["name"], target=name)
    return s


def attack_bonus(f: dict[str, Any]) -> None:
    """After the foe attacks."""
    if "frenzied" in (f.get("traits") or ()) and f.get("_frenzy", 0) < 4:
        f["_frenzy"] = f.get("_frenzy", 0) + 1
        f["statuses"]["might"] = f["statuses"].get("might", 0) + 1


def before_hit(src: dict[str, Any], tgt: dict[str, Any], amount: int) -> None:
    """A foe's blow about to land on a hero (Sundering knocks Guard away first)."""
    if "sundering" in (src.get("traits") or ()) and tgt["guard"]:
        tgt["guard"] = max(0, tgt["guard"] - amount // 4)


def landed(eng: Any, battle: dict[str, Any], src: dict[str, Any], tgt: dict[str, Any], lost: int) -> None:
    """A foe's attack has hit a hero for ``lost`` HP."""
    tr = src.get("traits") or ()
    if "vampiric" in tr and lost > 0 and src["hp"] > 0:
        healed = min(lost // 5, src["max_hp"] - src["hp"])
        if healed:
            src["hp"] += healed
            eng._log(battle, "heal", actor=src["name"], target=src["name"], amount=healed)
    if "wounding" in tr and lost > 0 and not tgt.get("minion") and src.get("_wounded") != battle["round"] and "discard" in tgt:
        src["_wounded"] = battle["round"]
        tgt["discard"].append(eng.cat.junk("wound", int(battle.get("level", 1))))
        eng._log(battle, "junk", actor=src["name"], target=tgt["name"], card="wound", n=1)
    if "dread" in tr and tgt["hp"] > 0:
        eng.st.add(tgt["statuses"], "frightened", 1, eng._defs(battle))


def taken(eng: Any, battle: dict[str, Any], tgt: dict[str, Any], amount: int) -> int:
    """A hero's attack about to hit a foe: Elusive and Protector soften it."""
    if amount <= 0:
        return amount
    if "elusive" in (tgt.get("traits") or ()) and tgt.get("_evaded") != battle["round"]:
        tgt["_evaded"] = battle["round"]
        amount = max(1, round(amount * 2 / 3))
    if any(has(o, "protector") for o in eng.foes(battle) if o is not tgt):
        amount = max(1, round(amount * 0.75))
    return amount


def struck(eng: Any, battle: dict[str, Any], src: dict[str, Any], tgt: dict[str, Any]) -> None:
    """A hero's attack has hit a foe (Thorns, Enrage)."""
    tr = tgt.get("traits") or ()
    playing = (src.get("_playing") or {}).get("uid") or battle["round"]
    if "thorns" in tr and src["hp"] > 0 and battle["status"] == "active" and tgt.get("_thorned") != f"{src['id']}:{playing}":
        tgt["_thorned"] = f"{src['id']}:{playing}"  # once per card, however many times it hits
        eng._lose(battle, src, max(1, round(tgt["hit"] / 12)), "thorns")
    if "enrage" in tr and 0 < tgt["hp"] <= tgt["max_hp"] // 2 and not tgt.get("_enraged"):
        tgt["_enraged"] = True
        tgt["statuses"]["might"] = tgt["statuses"].get("might", 0) + 3
        eng._log(battle, "trait", actor=tgt["name"], trait="enrage")


def falling(eng: Any, battle: dict[str, Any], f: dict[str, Any]) -> bool:
    """A foe has hit 0 HP. True if it doesn't fall after all (Undying)."""
    tr = f.get("traits") or ()
    if "undying" in tr and not f.get("_risen"):
        f["_risen"] = True
        f["hp"] = max(1, f["max_hp"] // 4)
        f["statuses"] = {k: v for k, v in f["statuses"].items() if k == "might"}
        eng._log(battle, "trait", actor=f["name"], trait="undying")
        return True
    return False


def fell(eng: Any, battle: dict[str, Any], f: dict[str, Any]) -> None:
    """A foe is down (after its down is logged)."""
    tr = f.get("traits") or ()
    if "bursting" in tr:
        for h in eng.party(battle):
            if battle["status"] == "active":
                eng._hit(battle, f, h, max(1, round(f["hit"] * 0.5)), attack=False, label="a burst")
    if "splitting" in tr and not f.get("spawn_of"):
        for half in (1, 2):
            if len(eng.foes(battle)) < MAX_FOES:
                spawn(eng, battle, f, f"{f['name']} (half {half})", f["max_hp"] // 5, round(f["hit"] * 0.5))
    for o in eng.foes(battle):
        if has(o, "warlord") and o is not f:
            o["statuses"]["might"] = o["statuses"].get("might", 0) + 1
            eng._log(battle, "trait", actor=o["name"], trait="warlord")
