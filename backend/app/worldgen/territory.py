"""Faction territories: who holds which regions when the world begins. Code only.

Each faction starts from its home region and grows one connected territory over
neighbouring regions, a region at a time, the bigger powers (by ``reach``) more often, until
about three quarters of the continent is claimed (``SHARE``). The rest is wild or
independent land. Settlements are then told who rules their region, so the map's Lands view
shows broad territories with wild land between them, instead of a few home regions.

Neighbours come from the regions' spots (app/worldgen/layout.py): the map grows each region
around its spot, so regions whose spots are close share a border. That lets territories be
settled before the map is drawn, when the settlements step needs them.

Later, the living world's wars move towns and with them regions (app/play/lands.py).
"""

from __future__ import annotations

import math
import random
from typing import Any

SHARE = 0.75  # of a continent's regions held by factions at the start
REACH_WEIGHT = {"local": 1, "regional": 2, "great": 3, "empire": 4}
NEIGHBOURS = 4  # each region borders at least its nearest few


def neighbours(spots: list[tuple[float, float] | list[float]]) -> list[set[int]]:
    """Which regions border which, from their spots: each region's nearest NEIGHBOURS, and
    any other within 1.5 times its nearest one (both ways)."""
    n = len(spots)
    out: list[set[int]] = [set() for _ in range(n)]
    for i in range(n):
        others = sorted((math.dist(spots[i], spots[j]), j) for j in range(n) if j != i)
        if not others:
            continue
        near = others[0][0]
        for k, (d, j) in enumerate(others):
            if k < NEIGHBOURS or d <= near * 1.5:
                out[i].add(j)
                out[j].add(i)
    return out


def _reach(f: dict[str, Any]) -> str:
    r = f.get("reach") or "regional"
    r = getattr(r, "value", r)
    return r if r in REACH_WEIGHT else "regional"


def assign(
    regions: list[dict[str, Any]],
    factions: list[dict[str, Any]],
    home_of: list[int | None],
    seed: int | str,
    share: float = SHARE,
) -> list[int | None]:
    """The faction (index) holding each region (index), or None for wild land.

    ``regions`` carry ``spot``; ``home_of[f]`` is faction f's home region index (None if it
    has none). Two factions with the same home: the second starts in the nearest free region.
    """
    rng = random.Random(f"{seed}:territory")
    n = len(regions)
    owner: list[int | None] = [None] * n
    if not n or not factions:
        return owner
    spots = [r.get("spot") or (0.5, 0.5) for r in regions]
    near = neighbours(spots)
    goal = max(len(factions), round(n * share)) if len(factions) <= n else n
    goal = min(goal, n)
    held: list[list[int]] = [[] for _ in factions]
    # Homes first, biggest powers first so they keep theirs.
    order = sorted(range(len(factions)), key=lambda f: -REACH_WEIGHT[_reach(factions[f])])
    for f in order:
        home = home_of[f] if f < len(home_of) else None
        if home is None or owner[home] is not None:
            free = [i for i in range(n) if owner[i] is None]
            if not free:
                continue
            anchor = spots[home] if home is not None else spots[rng.randrange(n)]
            home = min(free, key=lambda i: (math.dist(spots[i], anchor), i))
        owner[home] = f
        held[f].append(home)
    claimed = sum(1 for o in owner if o is not None)
    # Then grow: each round every faction may take one bordering free region, by weight.
    while claimed < goal:
        grew = False
        tickets = [f for f in order for _ in range(REACH_WEIGHT[_reach(factions[f])])]
        rng.shuffle(tickets)
        for f in tickets:
            if claimed >= goal:
                break
            border = sorted({j for i in held[f] for j in near[i] if owner[j] is None})
            if not border:
                continue
            # The nearest free neighbour to the territory's heart, so territories stay round.
            heart = (sum(spots[i][0] for i in held[f]) / len(held[f]), sum(spots[i][1] for i in held[f]) / len(held[f]))
            pick = min(border, key=lambda j: (math.dist(spots[j], heart) + rng.random() * 0.05, j))
            owner[pick] = f
            held[f].append(pick)
            claimed += 1
            grew = True
        if not grew:
            break
    return owner


def by_name(regions: list[dict[str, Any]], factions: list[dict[str, Any]], seed: int | str) -> dict[str, str | None]:
    """Region name -> ruling faction name (None: wild), from drafts whose factions name their
    home region."""
    from app.worldgen.pipeline import NameMatcher

    match = NameMatcher({r["name"]: str(i) for i, r in enumerate(regions)})
    homes = [int(m) if (m := match.match(f.get("home_region"))) is not None else None for f in factions]
    owner = assign(regions, factions, homes, seed)
    return {r["name"]: (factions[o]["name"] if o is not None else None) for r, o in zip(regions, owner)}


def task_lines(rulers: dict[str, str | None]) -> str:
    """For the settlements step: who rules each region."""
    return "\nWHO HOLDS EACH REGION (a settlement's ruling_faction is its region's holder; leave it empty in wild lands):\n" + "\n".join(
        f"- {r}: {f or 'wild, no faction holds it'}" for r, f in rulers.items()
    )
