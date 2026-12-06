"""Overland travel on the hex map: routes, days on the road, random encounters, fog.

All decided by code. The DM is told the result ("three days through the Ashen Vale; on
the second day, an encounter") and only writes the scene.
"""

from __future__ import annotations

import heapq
import math
import random
from dataclasses import dataclass, field
from typing import Any

from app.worldgen.hexmap import TERRAIN_COST, hex_distance, neighbors, reveal_around

ROAD_COST = 0.5
MOVE_PER_DAY = 6.0  # 12 road hexes, 6 plains hexes, 1 mountain hex a day
ENCOUNTER_PER_DANGER = 0.07  # chance per day of travel, per point of region danger
REVEAL_PATH = 2
REVEAL_DEST = 3


@dataclass
class Route:
    path: list[tuple[int, int]]
    cost: float
    days: int
    regions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": [list(p) for p in self.path],
            "cost": round(self.cost, 1),
            "days": self.days,
            "regions": self.regions,
        }


class Terrain:
    """The stored map, indexed for routing."""

    def __init__(self, map_data: dict[str, Any], size: dict[str, int]):
        self.cols, self.rows = size["cols"], size["rows"]
        self.cells = {(h["col"], h["row"]): h for h in map_data["hexes"]}

    def step_cost(self, h: tuple[int, int]) -> float | None:
        cell = self.cells.get(h)
        if cell is None:
            return None
        base = TERRAIN_COST.get(cell["terrain"])
        if base is None:
            return None
        return ROAD_COST if cell["road"] else base

    def route(self, start: tuple[int, int], goal: tuple[int, int]) -> Route | None:
        if start == goal or self.step_cost(goal) is None:
            return None
        frontier = [(0.0, start)]
        came: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
        cost = {start: 0.0}
        while frontier:
            _, cur = heapq.heappop(frontier)
            if cur == goal:
                break
            for n in neighbors(*cur, self.cols, self.rows):
                step = self.step_cost(n)
                if step is None:
                    continue
                new = cost[cur] + step
                if new < cost.get(n, math.inf):
                    cost[n] = new
                    came[n] = cur
                    heapq.heappush(
                        frontier, (new + ROAD_COST * hex_distance(n, goal), n)
                    )
        if goal not in came:
            return None
        path: list[tuple[int, int]] = []
        node: tuple[int, int] | None = goal
        while node is not None:
            path.append(node)
            node = came[node]
        path.reverse()
        regions = list(
            dict.fromkeys(r for r in (self.cells[p]["region_id"] for p in path) if r)
        )
        found = Route(path=path, cost=cost[goal], days=0, regions=regions)
        found.days = len(self.day_positions(found))
        return found

    def day_positions(self, route: Route) -> list[int]:
        """Index into the path where the party camps at the end of each day."""
        ends, spent = [], 0.0
        limit = MOVE_PER_DAY
        for i, p in enumerate(route.path[1:], start=1):
            spent += self.step_cost(p) or 0
            if spent >= limit and i < len(route.path) - 1:
                ends.append(i)
                limit += MOVE_PER_DAY
        ends.append(len(route.path) - 1)
        return ends


def roll_encounter(
    rng: random.Random, terrain: Terrain, route: Route, danger_of: dict[str, int]
) -> dict[str, Any] | None:
    """Maybe interrupt the journey. Returns where and on which day, or None."""
    for day, idx in enumerate(terrain.day_positions(route), start=1):
        hex_ = route.path[idx]
        region = terrain.cells[hex_]["region_id"]
        danger = danger_of.get(region or "", 2)
        if terrain.cells[hex_]["road"]:
            danger = max(1, danger - 1)  # roads are patrolled
        chance = ENCOUNTER_PER_DANGER * danger
        if rng.random() < chance:
            return {
                "day": day,
                "index": idx,
                "hex": list(hex_),
                "region_id": region,
                "danger": danger,
            }
    return None


def reveal_route(
    size: dict[str, int], path: list[tuple[int, int]], known: list[list[int]]
) -> list[list[int]]:
    seen = {tuple(h) for h in known}
    dims = (size["cols"], size["rows"])
    for p in path:
        seen.update(tuple(h) for h in reveal_around(dims, p, REVEAL_PATH))
    seen.update(tuple(h) for h in reveal_around(dims, path[-1], REVEAL_DEST))
    return sorted([list(h) for h in seen], key=lambda h: (h[1], h[0]))
