"""How much a world is made of: one table for every world-building step.

Every count the world model is asked for comes from here, by world size, and every count is
per continent: a world of four continents has four times the regions, towns and places, and
each new continent brings its own (app/worldgen/continents.py). The census
(app/worldgen/census.py) checks what came back against the same table.

The sizes:

=======  =======  =======  ========  ===========  ======  =====  ================
size     regions  peoples  factions  settlements  places  sites  plants/animals/foes
=======  =======  =======  ========  ===========  ======  =====  ================
small    6        6        5         12           12      15     20 each
medium   9        8        6         20           20      30     35 each
large    12       10       8         30           30      50     55 each
huge     16       12       10        45           45      80     75 each
epic     20       14       12        60           60      120    100 each
=======  =======  =======  ========  ===========  ======  =====  ================

"Places" are ruins, dungeons, lairs and the like; "sites" are the small places that fill the
land between them (farms, camps, shrines, waystones). Plants, animals and foes are pools for
the whole continent; each region draws its own share from them.
"""

from __future__ import annotations

from typing import Any

SIZES = ("small", "medium", "large", "huge", "epic")

SCALE: dict[str, dict[str, int]] = {
    "small": {"regions": 6, "races": 6, "factions": 5, "settlements": 12, "points": 12, "sites": 15,
              "plants": 20, "animals": 20, "foes": 20, "statuses": 8},
    "medium": {"regions": 9, "races": 8, "factions": 6, "settlements": 20, "points": 20, "sites": 30,
               "plants": 35, "animals": 35, "foes": 35, "statuses": 10},
    "large": {"regions": 12, "races": 10, "factions": 8, "settlements": 30, "points": 30, "sites": 50,
              "plants": 55, "animals": 55, "foes": 55, "statuses": 12},
    "huge": {"regions": 16, "races": 12, "factions": 10, "settlements": 45, "points": 45, "sites": 80,
             "plants": 75, "animals": 75, "foes": 75, "statuses": 14},
    "epic": {"regions": 20, "races": 14, "factions": 12, "settlements": 60, "points": 60, "sites": 120,
             "plants": 100, "animals": 100, "foes": 100, "statuses": 15},
}  # fmt: skip

# Each region draws this many of the continent's plants, animals and foes (fewer when the
# pool is small): enough that two neighbouring regions share some and differ in most.
PER_REGION = (8, 10)

# Peoples and classes native to each continent after the first.
NATIVE_PEOPLES = (3, 5)
NATIVE_CLASSES = (1, 2)

# Townsfolk written on the first visit, by the kind of settlement. A capital is a city in the
# home region of the faction that rules it.
TOWNSFOLK = {"hamlet": 2, "village": 2, "outpost": 2, "fortress": 4, "town": 4, "city": 6, "capital": 8}


def townsfolk(kind: str, capital: bool = False, fixed: int | None = None) -> int:
    """How many named people a settlement gets: the player's fixed number if they set one,
    else by its size."""
    if fixed:
        return int(fixed)
    if capital:
        return TOWNSFOLK["capital"]
    return TOWNSFOLK.get(str(kind or "town"), 4)

# How many of a list the model is asked for in one reply. Small enough that the reply stays
# around 1,500 tokens, so a model that thinks first still has room to finish.
PER_CALL = {"races": 3, "classes": 3, "regions": 4, "factions": 4, "settlements": 8, "points": 8,
            "sites": 20, "plants": 12, "animals": 10, "foes": 10, "statuses": 5,
            "nature": 3, "grind": 20, "bosses": 10}  # fmt: skip

# Extra calls a list may take, past what its batches need, to make up for short replies.
TOP_UPS = 3

# Hand-set peoples and factions go up to this.
MAX_PICK = 20


def counts(size: str, races: int | None = None, factions: int | None = None) -> dict[str, int]:
    """Everything one continent of this size is made of. ``races`` and ``factions`` are the
    player's own numbers, if they set them; None means by world size."""
    row = dict(SCALE.get(size, SCALE["medium"]))
    if races:
        row["races"] = max(1, min(MAX_PICK, int(races)))
    if factions:
        row["factions"] = max(1, min(MAX_PICK, int(factions)))
    return row


def calls_for(key: str, total: int) -> int:
    """The most calls a list of ``total`` may take: its batches plus a few top-ups."""
    per = PER_CALL.get(key, 6)
    return -(-max(0, total) // per) + TOP_UPS


def table() -> dict[str, Any]:
    """The table as the Create a world page shows it."""
    return {size: dict(SCALE[size]) for size in SIZES}
