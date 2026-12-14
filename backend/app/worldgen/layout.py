"""Where each region sits on its continent: decided by code, before the model writes them.

The model used to pick one of nine compass points for each region, so a world of 16 regions
always put several on the same point and the map squeezed them into one corner. Now the
code spreads one spot per region over the continent first (best-candidate sampling: each
new spot is the candidate farthest from those already placed), tells the model where each
region lies ("far northwest, near the coast"), and the map grows each region from its spot.

Spots are fractions of the continent's width and height. The sequence is stable: the first
k spots are the same however many follow, so a region added at a review takes the next spot
without moving the others.
"""

from __future__ import annotations

import math
import random
from typing import Any

EDGE = 0.16  # spots stay this far in from the map's edge (the coast is mostly sea)
CANDIDATES = 40


def spots(n: int, seed: int | str) -> list[tuple[float, float]]:
    """``n`` well spread spots, the same first ones whatever ``n`` is."""
    rng = random.Random(f"{seed}:region-spots")
    out: list[tuple[float, float]] = []

    def inside() -> tuple[float, float]:
        while True:
            x, y = rng.uniform(EDGE, 1 - EDGE), rng.uniform(EDGE, 1 - EDGE)
            # Round the corners off: land thins out towards them.
            if ((x - 0.5) / (0.5 - EDGE * 0.6)) ** 2 + ((y - 0.5) / (0.5 - EDGE * 0.6)) ** 2 <= 1.0:
                return x, y

    for _ in range(max(0, n)):
        if not out:
            out.append(inside())
            continue
        best, best_d = None, -1.0
        for _ in range(CANDIDATES):
            c = inside()
            d = min(math.dist(c, p) for p in out)
            if d > best_d:
                best, best_d = c, d
        out.append(best)  # type: ignore[arg-type]
    return [(round(x, 3), round(y, 3)) for x, y in out]


_POINTS = ("east", "southeast", "south", "southwest", "west", "northwest", "north", "northeast")


def compass(spot: tuple[float, float] | list[float]) -> str:
    """The compass word for a spot (the schema's Compass values)."""
    dx, dy = spot[0] - 0.5, spot[1] - 0.5
    if math.hypot(dx, dy) < 0.12:
        return "center"
    angle = math.degrees(math.atan2(dy, dx)) % 360  # y grows southwards
    return _POINTS[int(((angle + 22.5) % 360) // 45)]


def describe(spot: tuple[float, float] | list[float]) -> str:
    """How a spot reads to the model: 'far northwest, near the coast', 'the heart of the land'."""
    dx, dy = spot[0] - 0.5, spot[1] - 0.5
    r = math.hypot(dx, dy)
    if r < 0.12:
        return "the heart of the land"
    word = compass(spot)
    if r > 0.3:
        return f"far {word}, near the coast"
    if r > 0.2:
        return f"the {word}"
    return f"inland {word}, near the middle"


def places_task(chunk: list[tuple[float, float]]) -> str:
    """The lines a regions batch adds: one place per region, in order."""
    return (
        "\nOne region for each of these places on the continent, in this order. Only a place near the coast "
        "may be a coast region (shores, reefs, atolls); an inland one is anything else:\n"
        + "\n".join(f"{i + 1}. {describe(s)}" for i, s in enumerate(chunk))
    )


def place_regions(regions: list[dict[str, Any]], seed: int | str) -> list[dict[str, Any]]:
    """Each region (in list order) with its spot and the compass word for it."""
    where = spots(len(regions), seed)
    return [{**r, "spot": list(s), "location": compass(s)} for r, s in zip(regions, where)]
