"""Card-native abilities: the D&D layer, played on cards.

Every card carries the ability it answers to (``card["ability"]``), and each point of that
ability's modifier makes its numbers 6% bigger (``PER_POINT``; no cap, and a negative
modifier makes them smaller); a blow is at least 1 bigger a point, so a level-1 card of 6
still feels a +3. Guard, healing and Ward grow a third as fast (they add up over a fight). A card that reaches many (a row, all allies) grows half as fast. Which ability a card answers to:

====  ===============================================  =================================
      Cards it strengthens                             Its fight stat
====  ===============================================  =================================
STR   blows with heavy and strength weapons            Brawn: starts each fight with Guard
DEX   blows with finesse and ranged weapons            Evasion: a chance to dodge a blow
      (a caster's or support's weapon: their key ability, if higher)
CON   Guard cards                                      Stamina: hit points (as ever)
INT   cards that weaken foes or draw cards             Insight: more cards in the opening hand
WIS   healing and Ward                                 Resolve: more healing received
CHA   cards that lift allies or command them           Presence: companions and allies hit harder
====  ===============================================  =================================

A class's own spells and blows answer to its key ability. **Armor** (armour class) is a
fight stat too: each point over 14 takes 1% off every blow (at most 20%; the Guard cards
armour gives already carry the rest). **Saving throws** become resistance: a foe's status
can fail to stick, 4% per point of the matching save (at most 40%), and the foe's intent
shows the chance.
"""

from __future__ import annotations

import zlib
from typing import Any

ABILITIES = ("STR", "DEX", "CON", "INT", "WIS", "CHA")
PER_POINT = 0.06
MIN_FACTOR = 0.4
ARMOR_FROM = 14  # armour cards already carry what light and medium armour give
ARMOR_PER_POINT = 0.01
ARMOR_CAP = 0.20
RESIST_PER_POINT = 0.04
RESIST_CAP = 0.40
BRAWN_PER_POINT = 0.01  # of max HP, as Guard at the start of a fight
EVASION_PER_POINT = 0.01
EVASION_CAP = 0.15
RESOLVE_PER_POINT = 0.02
PRESENCE_PER_POINT = 0.04
SCALED = ("damage", "guard", "heal", "ward")
# Which save resists which of the game's own statuses (invented ones go by what they stand in for).
SAVE_OF = {
    "poisoned": "CON",
    "blinded": "CON",
    "burning": "DEX",
    "prone": "STR",
    "restrained": "STR",
    "frightened": "WIS",
    "stunned": "INT",
}
SAVE_BY_TAG = {"poison": "CON", "fire": "DEX", "fear": "WIS", "mind": "WIS", "bind": "STR", "footing": "STR",
               "sight": "CON", "curse": "CHA", "charm": "CHA"}  # fmt: skip
LABELS = {"STR": "Strength", "DEX": "Dexterity", "CON": "Constitution", "INT": "Intelligence", "WIS": "Wisdom",
          "CHA": "Charisma"}  # fmt: skip


def mods(sheet: dict[str, Any]) -> dict[str, int]:
    abil = sheet.get("abilities") or {}
    return {a: int((abil.get(a) or {}).get("mod", 0)) for a in ABILITIES}


def factor(mod: int) -> float:
    return max(MIN_FACTOR, 1 + PER_POINT * int(mod))


def key_ability(sheet: dict[str, Any]) -> str:
    """The ability a class's own blows and spells answer to."""
    from app.rules import abilities as abl

    m = mods(sheet)
    if (sheet.get("class_role") or "martial") in ("martial", "skirmisher", "hybrid"):
        return max(("STR", "DEX"), key=lambda a: m[a])
    return abl.cast_ability(sheet) or "INT"


def weapon_ability(sheet: dict[str, Any], weapon: dict[str, Any] | None) -> str:
    props = (weapon or {}).get("props") or []
    m = mods(sheet)
    if "ranged" in props:
        return "DEX"
    if "finesse" in props or "light" in props:
        return "DEX" if m["DEX"] > m["STR"] else "STR"
    return "STR"


def _by_effect(card: dict[str, Any], key: str) -> str:
    dos = [e.get("do") for e in card.get("effects") or []]
    if "damage" in dos:
        return key
    if "heal" in dos or "ward" in dos:
        return "WIS"
    if "guard" in dos:
        return "CON"
    if "draw" in dos or any(d in ("status",) for d in dos) and card.get("target") in ("foe", "row", "all_foes"):
        return "INT"
    return "CHA"


def tag(card: dict[str, Any], sheet: dict[str, Any]) -> str:
    """The ability a card answers to (set on the card if it has none)."""
    if card.get("ability") in ABILITIES:
        return card["ability"]
    k = str(card.get("key", ""))
    if k.startswith(("weapon:", "offhand:", "punch")):
        inv = sheet.get("inventory") or []
        weapon = next((i for i in inv if i.get("id") and i.get("id") == card.get("source")), None)
        a = weapon_ability(sheet, weapon)
        if (sheet.get("class_role") or "martial") in ("caster", "support"):
            key = key_ability(sheet)  # a spellcaster's weapon carries their magic
            m = mods(sheet)
            a = key if m[key] > m[a] else a
    elif k.startswith("guard:"):
        a = "CON"
    else:
        a = _by_effect(card, key_ability(sheet))
    card["ability"] = a
    return a


def _scale(effects: list[dict[str, Any]], f: float, floor: int = 0) -> None:
    for e in effects:
        if e.get("do") in SCALED and isinstance(e.get("amount"), (int, float)):
            least = int(e["amount"]) + floor if e["do"] == "damage" and floor > 0 else 0
            g = 1 + (f - 1) / 3 if e["do"] in ("heal", "ward", "guard") else f  # defence grows a third as fast
            e["amount"] = max(1, round(e["amount"] * g), least)
        if isinstance(e.get("effects"), list):  # a rite, a trigger: what it does later grows too
            _scale(e["effects"], f, floor)


def apply(card: dict[str, Any], sheet: dict[str, Any]) -> dict[str, Any]:
    """Tag a card with its ability and scale its numbers by that ability's modifier."""
    if card.get("scaled_by"):
        return card
    a = tag(card, sheet)
    f = factor(mods(sheet)[a])
    if card.get("target") in ("row", "all_foes", "all_allies"):
        f = 1 + (f - 1) / 2  # a card that reaches many grows half as fast
    # Small numbers (low levels) still feel the ability: at least +1 a point.
    _scale(card.get("effects") or [], f, max(0, mods(sheet)[a]))
    card["scaled_by"] = a
    return card


# ---- fight stats -------------------------------------------------------------------------


def stats(sheet: dict[str, Any]) -> dict[str, Any]:
    """The fight stats a hero brings from their abilities, armour and saves."""
    m = mods(sheet)
    saves = sheet.get("saving_throws") or {}
    ac = int(sheet.get("armor_class") or 10)
    from app.rules import growth

    return growth.add_knacks({
        "armor": round(min(ARMOR_CAP, max(0, ac - ARMOR_FROM) * ARMOR_PER_POINT), 3),
        "brawn": round(max(0, m["STR"]) * BRAWN_PER_POINT, 3),
        "evasion": round(min(EVASION_CAP, max(0, m["DEX"]) * EVASION_PER_POINT), 3),
        "insight": max(0, (m["INT"] - 3) // 3),  # +1 at +6, +2 at +9
        "resolve": round(max(0, m["WIS"]) * RESOLVE_PER_POINT, 3),
        "presence": round(max(0, m["CHA"]) * PRESENCE_PER_POINT, 3),
        "saves": {a: int(saves.get(a, m[a])) for a in ABILITIES},
    }, sheet)  # knacks picked on level-up add on top


def save_for(status: str, defs: dict[str, Any] | None = None) -> str:
    """The save that resists a status (an invented one by what it stands in for, or its tags)."""
    if status in SAVE_OF:
        return SAVE_OF[status]
    d = (defs or {}).get(status) or {}
    if d.get("like") in SAVE_OF:
        return SAVE_OF[d["like"]]
    for t in d.get("tags") or []:
        if t in SAVE_BY_TAG:
            return SAVE_BY_TAG[t]
    return "CON"


def resist_chance(fighter: dict[str, Any], status: str, defs: dict[str, Any] | None = None) -> float:
    s = (fighter.get("stats") or {}).get("saves") or {}
    if not s:
        return 0.0
    return round(min(RESIST_CAP, max(0, int(s.get(save_for(status, defs), 0))) * RESIST_PER_POINT), 3)


def luck(battle: dict[str, Any], what: str) -> float:
    """A repeatable roll in [0, 1) from the fight's own id and a counter."""
    n = int(battle.get("_luck", 0)) + 1
    battle["_luck"] = n
    return (zlib.crc32(f"{battle.get('id', '')}:{what}:{n}".encode()) % 10000) / 10000


def describe(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """For the hero sheet: what each ability does in a fight."""
    m = mods(sheet)
    s = stats(sheet)
    cards = {"STR": "Strength-weapon blows", "DEX": "Finesse and ranged blows", "CON": "Guard cards",
             "INT": "Cards that weaken foes or draw", "WIS": "Healing and Ward", "CHA": "Cards that lift or command allies"}  # fmt: skip
    stat = {
        "STR": f"Brawn: start fights with Guard worth {round(s['brawn'] * 100)}% of your HP",
        "DEX": f"Evasion: {round(s['evasion'] * 100)}% to dodge a blow",
        "CON": "Stamina: your hit points",
        "INT": f"Insight: +{s['insight']} card{'s' if s['insight'] != 1 else ''} in your opening hand",
        "WIS": f"Resolve: +{round(s['resolve'] * 100)}% healing received",
        "CHA": f"Presence: companions and allies hit {round(s['presence'] * 100)}% harder",
    }
    out = []
    for a in ABILITIES:
        pct = round((factor(m[a]) - 1) * 100)
        out.append({"ability": a, "label": LABELS[a], "mod": m[a], "cards": cards[a],
                    "card_bonus": pct, "stat": stat[a],
                    "resist": round(min(RESIST_CAP, max(0, s["saves"][a]) * RESIST_PER_POINT) * 100)})  # fmt: skip
    return out


FOE_MATCH = 0.75  # how much of a party's toughness from these stats foes answer with


def foe_match(party: list[dict[str, Any]]) -> float:
    """Foes hit harder against a party made tough by armour and Evasion, though never
    by all of it: the stats still pay, but a fight stays a fight (balance: stage 10 of the
    rework tunes this)."""
    tough = []
    for h in party:
        s = h.get("stats") or {}
        if not s:
            continue
        cut = (1 - float(s.get("armor", 0))) * (1 - float(s.get("evasion", 0)))
        tough.append(1 / max(0.3, cut))  # Brawn is one opening Guard: foes don't answer it
    if not tough:
        return 1.0
    return 1 + FOE_MATCH * (sum(tough) / len(tough) - 1)
