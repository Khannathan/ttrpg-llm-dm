"""Hand-made pictures: what a card or foe shows when the model's drawing fails, or when art
drawing is off. Each is picked by words in the subject's name and text, and fits the frame
through ``frame.clean`` like any other drawing."""

from __future__ import annotations

import hashlib
import re

from app.art import frame

PICTURES: dict[str, str] = {
    "sword": r"""
         /\
         ||
         ||
         ||
       __||__
      `--..--'
         ||
         ()
""",
    "axe": r"""
      ___
     /   \__
    |  .-'  |
     \_/ |__|
         |
         |
         |
        _|_
""",
    "bow": r"""
      (\
       \\
        \\  ----->
        ||
        //
       //
      (/
""",
    "dagger": r"""
          /|
         / |
        /  /
       /  /
    __/  /__
    \__  __/
      |__|
""",
    "staff": r"""
        .-*-.
       ( (o) )
        '-|-'
          |
          |
          |
          |
         _|_
""",
    "shield": r"""
     _________
    |    |    |
    |----+----|
    |    |    |
     \   |   /
      \  |  /
       \ | /
        \_/
""",
    "armor": r"""
     __     __
    /  \___/  \
   |   |   |   |
    \__|   |__/
       |===|
       |   |
       |___|
""",
    "flame": r"""
        (
       ) )
      ( ( (
     ) ) ) )
    ( ( ( ( (
     \ \ \ / /
      '-----'
""",
    "spark": r"""
       \  |  /
     -- \ | / --
    ---- (*) ----
     -- / | \ --
       /  |  \
""",
    "heal": r"""
        _____
       |     |
    ___|  +  |___
   |   +  +  +   |
   |___   +   ___|
       |  +  |
       |_____|
""",
    "swirl": r"""
      .-~~~-.
     /  .-.  \
    |  ( @ )  |
     \  '-'  /
      '-...-'
        ~ ~
""",
    "fist": r"""
       _______
     _| | | | |
    | | | | | |
    |  ~~~~~~ |
    |         |
     \_______/
""",
    "beast": r"""
       /\_/\
      ( o.o )
       > ^ <
      /     \
     (       )
      \_/ \_/
""",
    "wolf": r"""
     /\    /\
    /  \__/  \
   |  o    o  |
    \   /\   /
     \ (__) /
      \_vv_/
""",
    "spider": r"""
    \  \ __ /  /
     \ (oo) /
   ---(    )---
     / (__) \
    /  /  \  \
""",
    "skull": r"""
      _______
     /       \
    |  O   O  |
    |    ^    |
     \ \___/ /
      '-----'
       |||||
""",
    "figure": r"""
        ___
       (o o)
     __|_-_|__
    /  |   |  \
       |___|
       /   \
      /     \
""",
    "slime": r"""
        _____
      .'     '.
     /  o   o  \
    |    ___    |
     \         /
      '-.___.-'
""",
    "bird": r"""
      __      __
      \ \_/\_/ /
       \  oo  /
        \ \/ /
         |  |
         /\/\
""",
    "dragon": r"""
                 __
       /\     _/o \
      /  \___/  _/\_>
     / /\     /  |
    /_/  \   /   |__
          \_/  /   \
     ~~~~ /   / ~~~~
         /___/
        //  \\
       ^^    ^^
""",
    "giant": r"""
         _____
        / o o \
       |   ^   |
       |  ===  |
    ___\_______/___
   /   |       |   \
  |  | |  [ ]  | |  |
  |  | |       | |  |
     |_|_______|_|
      |   | |   |
      |___| |___|
""",
}

KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("bow", ("bow", "arrow", "shot", "volley", "crossbow")),
    ("axe", ("axe", "cleave", "hatchet")),
    ("dagger", ("dagger", "knife", "stab", "shiv", "fang")),
    ("staff", ("staff", "wand", "rod")),
    ("shield", ("shield", "bash", "block", "brace", "guard", "parry")),
    ("armor", ("armor", "armour", "mail", "plate", "leather", "ward", "dodge")),
    ("flame", ("fire", "flame", "burn", "ember", "scorch", "searing", "blaze", "ash")),
    ("spark", ("spark", "lightning", "bolt", "shock", "thunder", "flash")),
    ("heal", ("heal", "mend", "cure", "breath", "rest", "potion", "bless")),
    ("swirl", ("cape", "cloak", "mantle", "wrap", "swirl", "veil", "ring", "amulet", "charm", "hex", "curse")),
    ("fist", ("fist", "punch", "strike", "blow", "slam", "smash")),
    ("sword", ("sword", "blade", "slash", "cut", "longsword", "sabre", "attack")),
    ("spider", ("spider", "crawler", "web")),
    ("wolf", ("wolf", "hound", "dog", "jackal", "fox")),
    ("bird", ("bird", "crow", "raven", "hawk", "harpy", "bat", "wing")),
    ("slime", ("slime", "ooze", "jelly", "blob")),
    ("skull", ("skeleton", "bone", "undead", "ghoul", "wight", "lich", "dead", "ghost", "wraith")),
    ("figure", ("bandit", "thug", "guard", "hunter", "captain", "cultist", "soldier", "raider", "man", "woman")),
    ("beast", ("beast", "cat", "bear", "boar", "rat", "lizard", "troll")),
]


def pick(name: str, text: str = "", kind: str = "card") -> str:
    """The best picture for this subject, by the words it uses."""
    words = set(re.findall(r"[a-z]+", f"{name} {text}".lower()))
    if kind == "boss":
        return "dragon" if words & {"dragon", "wyrm", "drake", "serpent"} else "giant"
    creatures = {"spider", "wolf", "bird", "slime", "skull", "figure", "beast"}
    order = sorted(KEYWORDS, key=lambda kv: kv[0] not in creatures) if kind == "foe" else KEYWORDS
    for picture, keys in order:
        if words & set(keys):
            return picture
    # Nothing matched: a stable choice by name, from the right half of the library.
    pool = ["beast", "figure", "wolf", "skull"] if kind == "foe" else ["sword", "spark", "swirl", "shield"]
    return pool[int(hashlib.sha1(name.encode()).hexdigest()[:6], 16) % len(pool)]


def draw(name: str, text: str = "", kind: str = "card") -> list[str]:
    """A library picture, fitted to the frame."""
    width, height = frame.size_for(kind)
    key = pick(name, text, kind)
    rows = frame.clean(PICTURES[key], width, height)
    if rows is None:  # a picture that doesn't fit: shouldn't happen (tests check them all)
        rows = frame.clean(PICTURES["swirl"], width, height) or [" " * width] * height
    return rows
