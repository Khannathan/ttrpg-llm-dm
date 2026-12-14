"""Lines the game writes itself, so routine moments don't wait on the DM.

Two kinds live here:

* **Return trips.** A journey to a place the hero has already been is told in one code line
  ("Three days through the Saltmarsh, and you're back in Greywater."). The DM only writes
  a first arrival, in the short scene format, and the player's next action gets the full DM.
* **Ordinary fight aftermaths.** XP, gold and loot are settled by code already; for a fight
  against minions and standard foes a stock line closes the scene. The DM still writes the
  aftermath of elite and boss fights, surrenders, deaths and fights tied to an active quest
  (see :func:`aftermath_needs_dm`).
"""

from __future__ import annotations

import random
import re
from typing import Any, Iterable

# ---- places the hero has been ------------------------------------------------------


def hex_key(h: Iterable[int]) -> str:
    c, r = list(h)[:2]
    return f"{int(c)},{int(r)}"


def visited(store: Any, play: dict[str, Any], character: dict[str, Any]) -> set[str]:
    """Hexes this adventure has arrived at. Older saves rebuild it from the travel log."""
    if "visited" not in play:
        seen: set[str] = set()
        start = (character.get("location") or {}).get("hex")
        if start:
            seen.add(hex_key(start))
        for m in store.list_messages(limit=100000):
            if m["kind"] == "travel" and not (m.get("data") or {}).get("encounter"):
                path = (m.get("data") or {}).get("path") or []
                if path:
                    seen.add(hex_key(path[-1]))
        play["visited"] = sorted(seen)
    return set(play["visited"])


def mark_visited(play: dict[str, Any], h: Iterable[int]) -> None:
    seen = set(play.get("visited") or [])
    seen.add(hex_key(h))
    play["visited"] = sorted(seen)


def _days(n: int) -> str:
    words = {1: "A day", 2: "Two days", 3: "Three days", 4: "Four days", 5: "Five days", 6: "Six days"}
    return words.get(n, f"{n} days")


RETURN_LINES = [
    "{days} on the road{through}, and you're back in {place}.",
    "{days}{through} bring you back to {place}.",
    "The way to {place} is familiar now. {days}{through}, and you arrive.",
    "{days}{through}, and {place} comes into view again.",
]
OPEN_LINES = [
    "{days}{through}, and you stop {place}.",
    "You travel for {days_l}{through} and make camp {place}.",
]


def journey_line(rng: random.Random, days: int, through: str, place: str | None) -> str:
    """One line for a trip that needs no scene: a return, or a stop in open country."""
    via = f" through {through}" if through else ""
    if place:
        return rng.choice(RETURN_LINES).format(days=_days(days), through=via, place=place)
    words = _days(days)
    return rng.choice(OPEN_LINES).format(
        days=words, days_l=words[0].lower() + words[1:], through=via, place="in the open country"
    )


def shut_line(days: int, origin: str, town: str) -> str:
    return (
        f"{_days(days)} from {origin} to {town}, but its gates are shut to you. Guards on the wall "
        "shout you away."
    )


# ---- fight aftermaths --------------------------------------------------------------

BIG_THREATS = {"elite", "boss"}

KINDS: dict[str, tuple[str, ...]] = {
    "undead": (
        "skeleton", "zombie", "ghoul", "ghost", "wight", "wraith", "lich", "revenant", "spectre",
        "specter", "shade", "corpse", "bone", "undead", "mummy", "banshee", "barrow",
    ),
    "beast": (
        "wolf", "rat", "spider", "bear", "boar", "bat", "snake", "serpent", "hound", "jackal", "crab",
        "beetle", "hawk", "eagle", "crow", "raven", "cat", "lion", "tiger", "panther", "shark", "eel",
        "lizard", "croc", "scorpion", "wasp", "ant", "leech", "worm", "toad", "frog", "stag", "elk",
        "ape", "baboon", "hyena", "vulture", "owl", "beast", "swarm", "warg", "mole", "badger",
    ),
    "construct": ("golem", "construct", "automaton", "clockwork", "animated", "sentinel", "statue"),
    "people": (
        "bandit", "brigand", "thug", "cultist", "guard", "soldier", "raider", "pirate", "smuggler",
        "mercenary", "sellsword", "knight", "acolyte", "priest", "mage", "witch", "hunter", "poacher",
        "deserter", "outlaw", "thief", "assassin", "scout", "captain", "warrior", "marauder", "zealot",
        "highwayman", "cutthroat", "rogue", "archer", "duelist", "enforcer", "agent", "spy",
    ),
}

VICTORY: dict[str, list[str]] = {
    "people": [
        "The fight with {foes} is over. You catch your breath and check the fallen.",
        "Silence returns. You stand over {foes}; their gear is cheap, and their pockets are lighter now.",
        "It's done. Whoever sent {foes}, nobody will be reporting back.",
        "You wipe your weapon clean. There's no more trouble to be had from {foes}.",
    ],
    "beast": [
        "The struggle with {foes} ends with you standing. The wild goes quiet, then the birds start up again.",
        "You step back from {foes}, panting, and check yourself for bites before you move on.",
        "The hunt is over, and you weren't the prey. Something else will feed well on {foes} tonight.",
        "Nothing more stirs. You leave {foes} where they fell.",
    ],
    "undead": [
        "Whatever held {foes} together lets go. The air feels a little warmer.",
        "Dust and old bone are all that's left of {foes}. Nothing stirs.",
        "You've put {foes} down for the second and final time. The stillness that follows is a natural one.",
    ],
    "construct": [
        "With a last shudder of stone and metal, {foes} grind to a halt.",
        "The light goes out of {foes}; nothing is left but scrap and rubble.",
    ],
    "other": [
        "The fight with {foes} is over. You stand in the wreck of it and catch your breath.",
        "It's over. You've beaten {foes}, and the ground around you is churned and bloody.",
        "You've seen off {foes}. You take a moment to let your heart slow before moving on.",
        "The fight with {foes} ends as quickly as it began.",
    ],
}
FLED_FOES = [
    " {ran} got away, and may be back with friends.",
    " {ran} fled; word of you may travel.",
]
ESCAPE = [
    "You break away from {foes} and don't stop running until the sounds of pursuit fade.",
    "You slip free of {foes} and lose them in the land around you. Bruised, but alive.",
    "You disengage and fall back, and {foes} don't follow far.",
]
BEATEN = [
    "Everything goes dark. When you come to, {foes} are gone, and so is a good part of your purse.",
    "You wake hurting, alone, on cold ground. {foes} took what they wanted and left you for dead.",
    "Pain drags you back awake. {foes} are long gone; you're alive, which is more than they intended.",
]


def foe_kind(names: Iterable[str]) -> str:
    """Rough sort of a fight's foes, for picking a fitting line."""
    words = " ".join(names).lower()
    counts = {
        kind: sum(1 for k in keys if re.search(rf"\b{k}", words)) for kind, keys in KINDS.items()
    }
    kind, hits = max(counts.items(), key=lambda kv: kv[1])
    return kind if hits else "other"


def _base(name: str) -> str:
    return re.sub(r"\s+\d+$", "", name).strip()


def plural(word: str) -> str:
    """Rough English plural of a foe's name ('Wolf' -> 'Wolves', 'Bandit' -> 'Bandits')."""
    head, _, last = word.rpartition(" ")
    low = last.lower()
    if low.endswith(("s", "x", "z", "ch", "sh")):
        last += "es"
    elif low.endswith("y") and low[-2:-1] not in "aeiou":
        last = last[:-1] + "ies"
    elif low.endswith("f") and low not in ("chief", "dwarf"):
        last = last[:-1] + "ves"
    elif low.endswith("fe"):
        last = last[:-2] + "ves"
    elif low.endswith("man"):
        last = last[:-3] + "men"
    else:
        last += "s"
    return f"{head} {last}" if head else last


def _foe_names(fight: Any) -> list[str]:
    """Distinct foe names, numbering stripped ('Bandit 2' -> 'Bandit')."""
    out: list[str] = []
    for c in fight.combatants:
        if c.side == "enemy" and _base(c.name) not in out:
            out.append(_base(c.name))
    return out


def foe_phrase(fight: Any, who: Iterable[Any] | None = None) -> str:
    """'the bandits and the hunt captain': the foes as a noun phrase for a stock line."""
    people = [c for c in (who if who is not None else fight.combatants) if c.side == "enemy"]
    counts: dict[str, int] = {}
    for c in people:
        counts[_base(c.name)] = counts.get(_base(c.name), 0) + 1
    parts = []
    for name, n in counts.items():
        word = plural(name) if n > 1 else name
        word = word[0].lower() + word[1:] if word[:1].isupper() and " " not in word else word
        parts.append(word if word.lower().startswith("the ") else f"the {word}")
    return _list(parts)


def _list(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names) or "your foes"
    return ", ".join(names[:-1]) + " and " + names[-1]


def aftermath_needs_dm(
    fight: Any, permadeath: bool, quests: list[dict[str, Any]], here: list[int] | None
) -> bool:
    """Whether a fight ending is worth a DM call rather than a stock line."""
    enemies = [c for c in fight.combatants if c.side == "enemy"]
    if any((c.threat or "") in BIG_THREATS for c in enemies):
        return True
    if fight.status == "victory" and any(c.out == "surrendered" for c in enemies):
        return True  # captives: the player has to decide what to do with them
    if fight.status == "defeat" and permadeath:
        return True  # the end of the story gets an epilogue
    return any(_quest_fight(q, enemies, here) for q in quests)


def _quest_fight(q: dict[str, Any], enemies: list[Any], here: list[int] | None) -> bool:
    if here and (q.get("marker") or {}).get("hex") == list(here):
        return True
    text = " ".join(
        [q.get("title", ""), q.get("summary", "")] + [o.get("text", "") for o in q.get("objectives", [])]
    ).lower()
    for c in enemies:
        base = _base(c.name).lower()
        if base and (base in text or plural(base) in text):
            return True
    return False


def aftermath_line(rng: random.Random, fight: Any) -> str:
    """A stock closing line for an ordinary fight (results are already in the log)."""
    foes = foe_phrase(fight)
    if fight.status == "victory":
        line = rng.choice(VICTORY[foe_kind(_foe_names(fight))]).format(foes=foes)
        ran = [c for c in fight.combatants if c.side == "enemy" and c.out == "fled"]
        if ran:
            line += rng.choice(FLED_FOES).format(ran=_cap(foe_phrase(fight, ran)))
        return line
    if fight.status == "defeat":
        return _cap(rng.choice(BEATEN).format(foes=foes))
    return rng.choice(ESCAPE).format(foes=foes)


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]
