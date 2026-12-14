"""Builds the hex map in code from the LLM's regions, settlements and points of interest.

The LLM says *what* exists and roughly *where* ("a swampy region in the southwest");
this module decides the geometry, so the map is always coherent and reproducible from a
seed. Grid: pointy-top hexes in "odd-r" offset coordinates (odd rows shifted right).

Steps: elevation noise with ocean around the edges -> regions grown from seeds placed by
compass hint -> terrain from each region's biome and elevation -> rivers running downhill
from the high ground to the sea, and lakes in the hollows -> settlements and points of
interest placed on suitable hexes -> roads routed between settlements with A*.
"""

from __future__ import annotations

import heapq
import math
import random
from dataclasses import dataclass, field
from typing import Any

# Map size presets: (columns, rows)
MAP_SIZES = {"small": (28, 20), "medium": (40, 28), "large": (54, 38), "huge": (80, 56), "epic": (110, 76)}

COMPASS_POINTS = {
    "north": (0.5, 0.2), "northeast": (0.78, 0.22), "east": (0.8, 0.5), "southeast": (0.78, 0.78),
    "south": (0.5, 0.8), "southwest": (0.22, 0.78), "west": (0.2, 0.5), "northwest": (0.22, 0.22),
    "center": (0.5, 0.5),
}  # fmt: skip

TERRAINS = [
    "ocean", "shallows", "lake", "river", "plains", "forest", "jungle", "hills", "mountains",
    "desert", "swamp", "tundra", "badlands",
]  # fmt: skip

# Movement cost for road routing and travel time. None = impassable on foot. A river is
# forded (slow) unless a road bridges it; a lake is walked around.
TERRAIN_COST: dict[str, float | None] = {
    "ocean": None, "shallows": None, "lake": None, "river": 3.0, "plains": 1.0, "forest": 2.0,
    "jungle": 3.0, "hills": 2.5, "mountains": 6.0, "desert": 2.0, "swamp": 3.5, "tundra": 2.0,
    "badlands": 2.5,
}  # fmt: skip

# Water nothing can be built on or walked across, and all water (rivers too), for fishing.
WATER = ("ocean", "shallows", "lake")
ANY_WATER = WATER + ("river",)

SEA_LEVEL = 0.32


@dataclass
class MapRegion:
    id: str
    biome: str
    location: str
    spot: tuple[float, float] | list[float] | None = None  # where the code placed it (layout.py)


@dataclass
class MapFeature:
    id: str
    region_id: str
    kind: str  # settlement kind or poi kind
    is_settlement: bool


@dataclass
class HexMap:
    cols: int
    rows: int
    terrain: dict[tuple[int, int], str] = field(default_factory=dict)
    elevation: dict[tuple[int, int], float] = field(default_factory=dict)
    region: dict[tuple[int, int], str | None] = field(default_factory=dict)
    feature: dict[tuple[int, int], str] = field(default_factory=dict)
    road: set[tuple[int, int]] = field(default_factory=set)
    roads: list[dict[str, Any]] = field(default_factory=list)
    positions: dict[str, tuple[int, int]] = field(default_factory=dict)

    def to_rows(self) -> list[dict[str, Any]]:
        rows = []
        for (c, r), t in sorted(self.terrain.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            rows.append(
                {
                    "col": c,
                    "row": r,
                    "terrain": t,
                    "elevation": round(self.elevation[(c, r)], 3),
                    "region_id": self.region.get((c, r)),
                    "feature_id": self.feature.get((c, r)),
                    "road": int((c, r) in self.road),
                }
            )
        return rows


# ---- hex geometry ------------------------------------------------------------


def neighbors(c: int, r: int, cols: int, rows: int) -> list[tuple[int, int]]:
    if r % 2 == 0:
        deltas = [(1, 0), (-1, 0), (0, -1), (-1, -1), (0, 1), (-1, 1)]
    else:
        deltas = [(1, 0), (-1, 0), (1, -1), (0, -1), (1, 1), (0, 1)]
    return [(c + dc, r + dr) for dc, dr in deltas if 0 <= c + dc < cols and 0 <= r + dr < rows]


def to_cube(c: int, r: int) -> tuple[int, int, int]:
    q = c - (r - (r & 1)) // 2
    return q, r, -q - r


def hex_distance(a: tuple[int, int], b: tuple[int, int]) -> int:
    ax, ay, az = to_cube(*a)
    bx, by, bz = to_cube(*b)
    return max(abs(ax - bx), abs(ay - by), abs(az - bz))


def _xy(c: int, r: int) -> tuple[float, float]:
    """Hex center in a plane where neighbouring centers are 1 apart."""
    return c + 0.5 * (r & 1), r * math.sqrt(3) / 2


# ---- noise -------------------------------------------------------------------


class ValueNoise:
    """Small fractal value noise; good enough for continents without extra deps."""

    def __init__(self, rng: random.Random, size: int = 64):
        self.size = size
        self.grid = [[rng.random() for _ in range(size)] for _ in range(size)]

    def _sample(self, x: float, y: float) -> float:
        x0, y0 = math.floor(x), math.floor(y)
        tx, ty = x - x0, y - y0
        sx, sy = tx * tx * (3 - 2 * tx), ty * ty * (3 - 2 * ty)
        g = self.grid
        n = self.size

        def at(i: int, j: int) -> float:
            return g[j % n][i % n]

        top = at(x0, y0) * (1 - sx) + at(x0 + 1, y0) * sx
        bot = at(x0, y0 + 1) * (1 - sx) + at(x0 + 1, y0 + 1) * sx
        return top * (1 - sy) + bot * sy

    def fractal(self, x: float, y: float, octaves: int = 4) -> float:
        total, amp, freq, norm = 0.0, 1.0, 1.0, 0.0
        for _ in range(octaves):
            total += self._sample(x * freq, y * freq) * amp
            norm += amp
            amp *= 0.5
            freq *= 2.0
        return total / norm


# ---- generation ----------------------------------------------------------------


def generate_map(
    regions: list[MapRegion],
    features: list[MapFeature],
    *,
    size: str = "medium",
    seed: int = 0,
) -> HexMap:
    if not regions:
        raise ValueError("A map needs at least one region")
    rng = random.Random(seed)
    cols, rows = MAP_SIZES.get(size, MAP_SIZES["medium"])
    m = HexMap(cols=cols, rows=rows)
    noise = ValueNoise(rng)
    warp = ValueNoise(rng)
    width, height = _xy(cols - 1, rows - 1)
    scale = 6.0 / max(width, height)

    # 1. Elevation: noise, pushed down toward the edges so the land is a continent.
    for r in range(rows):
        for c in range(cols):
            x, y = _xy(c, r)
            nx, ny = x / width, y / height
            edge = min(nx, 1 - nx, ny, 1 - ny) * 2  # 0 at edge, 1 at center
            falloff = min(1.0, edge * 2.2) ** 0.8
            e = noise.fractal(x * scale, y * scale) * 0.75 + 0.35 * falloff - 0.08
            m.elevation[(c, r)] = max(0.0, min(1.0, e * (0.35 + 0.65 * falloff)))

    land = [h for h, e in m.elevation.items() if e >= SEA_LEVEL]
    if len(land) < len(regions) * 6:  # unlucky seed: raise the land
        for h in m.elevation:
            m.elevation[h] = min(1.0, m.elevation[h] + 0.12)
        land = [h for h, e in m.elevation.items() if e >= SEA_LEVEL]
    land_set = set(land)

    # 2. Region seeds from compass hints (spread out if several share a direction).
    seeds: dict[str, tuple[int, int]] = {}
    taken: set[tuple[int, int]] = set()
    for reg in regions:
        if reg.spot:
            fx, fy = float(reg.spot[0]), float(reg.spot[1])
        else:  # placed by compass word only
            fx, fy = COMPASS_POINTS.get(reg.location, (0.5, 0.5))
            fx += rng.uniform(-0.08, 0.08)
            fy += rng.uniform(-0.08, 0.08)
        target = (int(fx * (cols - 1)), int(fy * (rows - 1)))
        best = min(
            (h for h in land if h not in taken),
            key=lambda h: hex_distance(h, target) + 4 * sum(1 for t in taken if hex_distance(h, t) < 4),
            default=target,
        )
        seeds[reg.id] = best
        taken.add(best)

    # 3. Assign each land hex to its nearest seed, with warped distance for organic borders.
    order = list(seeds)
    for h in land:
        x, y = _xy(*h)

        def warped(i: int) -> float:
            w = warp.fractal(x * scale * 1.5 + i * 7.3, y * scale * 1.5 + i * 3.1) - 0.5
            return hex_distance(h, seeds[order[i]]) + w * 6

        m.region[h] = order[min(range(len(order)), key=warped)]

    # 4. Terrain.
    biome_of = {reg.id: reg.biome for reg in regions}
    for h, e in m.elevation.items():
        if h not in land_set:
            coastal = any(n in land_set for n in neighbors(*h, cols, rows))
            m.terrain[h] = "shallows" if coastal else "ocean"
            m.region[h] = None
            continue
        x, y = _xy(*h)
        detail = noise.fractal(x * scale * 3 + 17, y * scale * 3 + 17)
        m.terrain[h] = _terrain_for(biome_of[m.region[h]], e, detail)

    # 4b. Coasts that look like coasts, then rivers and lakes, each from its own random
    # stream so the rest of the map keeps its layout for a given seed.
    isles = _shape_coasts(m, regions, random.Random(f"{seed}:coasts"))
    _carve_water(m, len(regions), random.Random(f"{seed}:water"))
    land = [h for h in land if m.terrain[h] not in ANY_WATER and m.region.get(h) and h not in isles]

    # 5. Settlements first (they want good land), then points of interest.
    occupied: list[tuple[int, int]] = []
    for feat in sorted(features, key=lambda f: not f.is_settlement):
        spot = _place_feature(m, feat, seeds, occupied, land, rng)
        m.feature[spot] = feat.id
        m.positions[feat.id] = spot
        occupied.append(spot)
        if feat.is_settlement and m.terrain[spot] in ("mountains", "swamp", "jungle"):
            m.terrain[spot] = "hills" if m.terrain[spot] == "mountains" else "plains"

    # 6. Roads: minimum spanning tree over settlements, each edge routed with A*.
    towns = [f.id for f in features if f.is_settlement]
    for a, b in _spanning_tree([m.positions[t] for t in towns]):
        path = _route(m, m.positions[towns[a]], m.positions[towns[b]])
        if path:
            m.roads.append({"from_id": towns[a], "to_id": towns[b], "path": [list(p) for p in path]})
            m.road.update(path)
    return m


MIN_RIVER = 4  # hexes; a shorter trickle isn't worth drawing


def _carve_water(m: HexMap, n_regions: int, rng: random.Random) -> None:
    """Rivers run downhill from high ground until they reach the sea, a lake or another
    river; one that gets stuck in a hollow fills it as a lake. A few more lakes sit in
    low, wet ground. Feature placement and roads come after, so they work around it."""
    land = [h for h, t in m.terrain.items() if t not in WATER]
    if not land:
        return
    cols, rows = m.cols, m.rows

    def lake_at(h: tuple[int, int], size: int) -> None:
        cells = [h]
        for _ in range(size - 1):
            options = [
                n for c in cells for n in neighbors(*c, cols, rows)
                if n not in cells and m.terrain[n] not in ("ocean", "shallows")
            ]
            if not options:
                break
            cells.append(min(options, key=lambda n: m.elevation[n] + rng.random() * 0.05))
        for c in cells:
            m.terrain[c] = "lake"

    # Rivers: about one per region, from the highest ground, spread apart.
    highs = sorted((h for h in land if m.elevation[h] > 0.55), key=lambda h: -m.elevation[h])
    sources: list[tuple[int, int]] = []
    for h in highs:
        if len(sources) >= max(2, n_regions):
            break
        if all(hex_distance(h, s) >= 6 for s in sources) and rng.random() < 0.6:
            sources.append(h)
    for src in sources:
        path = [src]
        seen = {src}
        end = None
        for _ in range(cols + rows):
            cur = path[-1]
            # Never run alongside itself: a step may only touch the river where it came from.
            earlier = set(path[:-1])
            near = [
                n for n in neighbors(*cur, cols, rows)
                if n not in seen and not earlier.intersection(neighbors(*n, cols, rows))
            ]
            if not near:
                break
            wet = [n for n in near if m.terrain[n] in ANY_WATER]
            if wet:
                end = wet[0]
                break
            nxt = min(near, key=lambda n: m.elevation[n] + rng.random() * 0.03)
            if m.elevation[nxt] > m.elevation[cur] + 0.04:
                end = "lake"  # a hollow: the water pools
                break
            path.append(nxt)
            seen.add(nxt)
        if len(path) < MIN_RIVER or end is None:
            continue
        # Skip the spring itself on a peak: rivers start just below it.
        for h in path[1:]:
            m.terrain[h] = "river"
        if end == "lake":
            lake_at(path[-1], rng.randint(2, 4))

    # A few lakes in low ground away from the coast.
    low = [
        h for h in land
        if m.terrain[h] not in ANY_WATER and m.elevation[h] < 0.45
        and all(m.terrain[n] not in ("ocean", "shallows") for n in neighbors(*h, cols, rows))
    ]
    rng.shuffle(low)
    made: list[tuple[int, int]] = []
    for h in low:
        if len(made) >= max(1, n_regions // 2):
            break
        if all(hex_distance(h, o) >= 8 for o in made):
            lake_at(h, rng.randint(2, 5))
            made.append(h)


# How high ground must be to rise into mountains in each kind of land. A plain or a forest
# only peaks on its very highest ground and a swamp never does (it stays low and wet): in a
# real world a swamp region came out 28% mountains and two plains regions 25%.
PEAK_AT = {"plains": 0.82, "coast": 0.85, "forest": 0.8, "jungle": 0.8, "desert": 0.8}


def _terrain_for(biome: str, e: float, detail: float) -> str:
    upland = e > 0.6
    if biome == "mountains":  # mostly peaks, with hills between
        return "mountains" if e > 0.5 or detail > 0.5 else "hills"
    if biome == "swamp":
        if e > 0.72:
            return "hills"
        return "swamp" if e < 0.55 or detail > 0.45 else "forest"
    if e > PEAK_AT.get(biome, 0.72):
        return "mountains"
    if biome == "hills":
        return "hills" if detail > 0.4 or upland else "plains"
    if upland and detail > 0.55:
        return "hills"
    if biome == "coast":
        return "forest" if detail > 0.68 else "plains"
    if biome == "plains":
        return "forest" if detail > 0.7 else "plains"
    if biome in ("forest", "jungle"):
        return biome if detail > 0.3 else "plains"
    if biome in ("desert", "badlands", "tundra"):
        return biome if detail > 0.18 else ("hills" if upland else biome)
    return "plains"


def _shape_coasts(m: HexMap, regions: list[MapRegion], rng: random.Random) -> set[tuple[int, int]]:
    """Make coast regions look like coasts: on the sea, lagoons along the shore and islets
    offshore (reefs, atolls); inland, an inner sea with islets of its own. In a real world
    five coast regions ("The Shattered Reefs", "The Saffron Atolls") were drawn as 63-93%
    grassland, some far from the sea."""
    cols, rows = m.cols, m.rows
    isles: set[tuple[int, int]] = set()  # cut off by water: nothing is built there
    for reg in regions:
        if reg.biome != "coast":
            continue
        cells = [h for h, rid in m.region.items() if rid == reg.id and m.terrain.get(h) not in WATER]
        if len(cells) < 6:
            continue
        shore = [h for h in cells if any(m.terrain[n] in ("ocean", "shallows") for n in neighbors(*h, cols, rows))]
        if len(shore) >= 3:
            # Lagoons: a few of the lowest shore hexes go under water.
            for h in sorted(shore, key=lambda h: m.elevation[h])[: max(1, len(shore) // 8)]:
                m.terrain[h] = "shallows"
                m.region[h] = None
            # Islets: small isles a hex or two off the shore, ringed by shallows.
            sea = {n for h in shore for n in neighbors(*h, cols, rows) if m.terrain[n] in ("ocean", "shallows")}
            far = {n for h in sea for n in neighbors(*h, cols, rows) if m.terrain[n] == "ocean" and n not in sea}
            spots = sorted(far, key=lambda h: (h[1], h[0]))
            rng.shuffle(spots)
            made: list[tuple[int, int]] = []
            for h in spots:
                if len(made) >= max(3, len(cells) // 12):
                    break
                if any(hex_distance(h, o) < 3 for o in made):
                    continue
                isle = [h] + [n for n in neighbors(*h, cols, rows) if m.terrain[n] == "ocean" and rng.random() < 0.3][:2]
                isles.update(isle)
                for c in isle:
                    m.terrain[c] = "forest" if rng.random() < 0.3 else "plains"
                    m.elevation[c] = max(m.elevation[c], 0.34)
                    m.region[c] = reg.id
                for c in isle:
                    for n in neighbors(*c, cols, rows):
                        if m.terrain[n] == "ocean":
                            m.terrain[n] = "shallows"
                made.append(h)
            if len(shore) >= len(cells) // 6:
                continue
        # Inland, or a coast region that barely touches the sea: an inner sea in the region's low middle, with an islet or two.
        heart = [h for h in cells if all(m.region.get(n) == reg.id for n in neighbors(*h, cols, rows))]
        if not heart:
            continue
        start = min(heart, key=lambda h: m.elevation[h] + rng.random() * 0.05)
        sea = [start]
        size = max(4, len(cells) // 6)
        while len(sea) < size:
            options = [n for c in sea for n in neighbors(*c, cols, rows) if n not in sea and n in heart]
            if not options:
                break
            sea.append(min(options, key=lambda n: m.elevation[n] + rng.random() * 0.08))
        for c in sea:
            m.terrain[c] = "lake"
        inner = [c for c in sea if all(m.terrain[n] == "lake" for n in neighbors(*c, cols, rows))]
        for c in inner[: max(0, len(inner) // 6)]:
            m.terrain[c] = "plains"
            isles.add(c)
    return isles


def _place_feature(
    m: HexMap,
    feat: MapFeature,
    seeds: dict[str, tuple[int, int]],
    occupied: list[tuple[int, int]],
    land: list[tuple[int, int]],
    rng: random.Random,
) -> tuple[int, int]:
    in_region = [h for h in land if m.region.get(h) == feat.region_id and h not in m.feature]
    pool = in_region or [h for h in land if h not in m.feature]
    min_gap = 3 if feat.is_settlement else 2
    taken = set(occupied)

    def nearest(h: tuple[int, int]) -> int:
        """Distance to the nearest occupied hex, looked for only out to ``min_gap``."""
        if h in taken:
            return 0
        ring, seen = [h], {h}
        for d in range(1, min_gap):
            nxt = []
            for c in ring:
                for n in neighbors(*c, m.cols, m.rows):
                    if n not in seen:
                        if n in taken:
                            return d
                        seen.add(n)
                        nxt.append(n)
            ring = nxt
        return 99

    def score(h: tuple[int, int]) -> float:
        s = rng.random() * 2
        gap = nearest(h)
        if gap < min_gap:
            s -= 20 * (min_gap - gap)
        t = m.terrain[h]
        if feat.is_settlement:
            s += {"plains": 3, "forest": 1, "hills": 1, "desert": 0.5, "tundra": 0.5}.get(t, -2)
            near = neighbors(*h, m.cols, m.rows)
            if any(m.terrain[n] == "shallows" for n in near):
                s += 2 if feat.kind in ("city", "town") else 1
            elif any(m.terrain[n] in ("river", "lake") for n in near):
                s += 1.5 if feat.kind in ("city", "town") else 1
            if feat.kind == "fortress" and t == "hills":
                s += 3
        else:
            if feat.kind in ("cave", "lair", "tower") and t in ("hills", "mountains"):
                s += 2
            if feat.kind == "ruin":
                s += 1
            # Adventure sites like a little distance from the region's heart.
            seed = seeds.get(feat.region_id)
            if seed:
                s += min(hex_distance(h, seed), 6) * 0.3
        return s

    return max(pool, key=score)


def _spanning_tree(points: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Prim's MST over hex distance; returns index pairs."""
    if len(points) < 2:
        return []
    in_tree = {0}
    edges: list[tuple[int, int]] = []
    while len(in_tree) < len(points):
        best = min(
            ((i, j) for i in in_tree for j in range(len(points)) if j not in in_tree),
            key=lambda ij: hex_distance(points[ij[0]], points[ij[1]]),
        )
        edges.append(best)
        in_tree.add(best[1])
    return edges


def _route(m: HexMap, start: tuple[int, int], goal: tuple[int, int]) -> list[tuple[int, int]] | None:
    """A* over passable land; existing roads are cheap so roads merge."""
    frontier = [(0.0, start)]
    came: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
    cost = {start: 0.0}
    while frontier:
        _, cur = heapq.heappop(frontier)
        if cur == goal:
            break
        for n in neighbors(*cur, m.cols, m.rows):
            step = TERRAIN_COST.get(m.terrain[n])
            if step is None:
                continue
            if n in m.road:
                step = 0.5
            new = cost[cur] + step
            if new < cost.get(n, math.inf):
                cost[n] = new
                came[n] = cur
                heapq.heappush(frontier, (new + hex_distance(n, goal), n))
    if goal not in came:
        return None  # e.g. settlement on an island
    path = []
    node: tuple[int, int] | None = goal
    while node is not None:
        path.append(node)
        node = came[node]
    return path[::-1]


REVEAL_RADIUS = 4


def initial_reveal(m: HexMap, start: tuple[int, int], radius: int = REVEAL_RADIUS) -> list[list[int]]:
    """Hexes the party knows at the start: everything within ``radius`` of the start.

    Fog of war covers the rest until the party travels (stage 5 moves the party).
    """
    return reveal_around((m.cols, m.rows), start, radius)


def reveal_around(size: tuple[int, int], center: tuple[int, int], radius: int) -> list[list[int]]:
    cols, rows = size
    return [
        [c, r]
        for r in range(max(0, center[1] - radius), min(rows, center[1] + radius + 1))
        for c in range(max(0, center[0] - radius - 1), min(cols, center[0] + radius + 2))
        if hex_distance((c, r), center) <= radius
    ]
