"""Continent levels: grind levels 1-100 shared out over the world's continents.

The normal continents split levels 1-100 evenly, the starting one lowest (three continents:
1-33, 34-66, 67-100). Up to two continents can be made "Endgame" at world creation (setting
``endgame_continents``): they come last and run past the hero cap, 101-150 for one, or
101-125 and 126-150 for two. Heroes stay at level 100 there; the foes keep growing, so
those lands need more card power, and the gear that drops there is above level 100 in
strength (``power``) while it still needs only level 100 to wear.

A region's own levels are its share of its continent's range by danger 1-5. Grind spots,
lairs and world bosses, mythic mounts, quest relics, and travel foes all follow it
(travel foes match the party's level, kept inside the continent's range).
"""

from __future__ import annotations

from typing import Any

from app.rules import levels as lv

ENDGAME_TIERS = ((lv.MAX_LEVEL + 1, 125), (126, lv.POWER_MAX))


def ranges(continents: int, endgame: int = 0) -> list[tuple[int, int]]:
    """Each continent's levels, the starting one first."""
    total = max(1, int(continents))
    end = max(0, min(2, int(endgame), total - 1))
    normal = total - end
    out = []
    for i in range(normal):
        lo = 1 + round(i * lv.MAX_LEVEL / normal)
        hi = round((i + 1) * lv.MAX_LEVEL / normal)
        out.append((lo, hi))
    if end == 1:
        out.append((ENDGAME_TIERS[0][0], ENDGAME_TIERS[1][1]))
    elif end == 2:
        out += list(ENDGAME_TIERS)
    return out


def _settings(store: Any) -> dict[str, Any]:
    return store.get_meta("settings") or {}


def of_world(store: Any) -> list[tuple[int, int]]:
    s = _settings(store)
    return ranges(int(s.get("continents") or 1), int(s.get("endgame_continents") or 0))


def continent_range(store: Any, k: int) -> tuple[int, int]:
    rows = of_world(store)
    return rows[k] if 0 <= k < len(rows) else (1, lv.MAX_LEVEL)


def is_endgame(store: Any, k: int) -> bool:
    return continent_range(store, k)[0] > lv.MAX_LEVEL


def continent_of(region: dict[str, Any] | None) -> int:
    return int(((region or {}).get("data") or {}).get("continent", 0) or 0)


def split(lo: int, hi: int, danger: int) -> tuple[int, int]:
    """Danger ``danger``'s fifth of the levels ``lo``-``hi``."""
    d = max(1, min(5, int(danger)))
    width = (hi - lo + 1) / 5
    a = lo + round(width * (d - 1))
    b = lo + round(width * d) - 1
    return a, max(a, b)


def band(store: Any, region: dict[str, Any]) -> tuple[int, int]:
    """A region's levels: its danger's share of its continent's range."""
    lo, hi = continent_range(store, continent_of(region))
    return split(lo, hi, int(((region or {}).get("data") or {}).get("danger_level", 2) or 2))


def region_at(store: Any, hex_: Any) -> dict[str, Any] | None:
    if not hex_:
        return None
    cells = store.get_hexes([(int(hex_[0]), int(hex_[1]))])
    rid = cells[0].get("region_id") if cells else None
    return store.get_entity(rid) if rid else None


def travel_level(store: Any, party_level: int, hex_: Any) -> int | None:
    """Travel foes' level where the party stands: the party's own, kept inside the
    continent's range. None when that changes nothing (the usual case, one continent)."""
    lo, hi = continent_range(store, continent_of(region_at(store, hex_)))
    level = max(lo, min(hi, int(party_level)))
    return None if level == int(party_level) else level


def view(store: Any) -> list[dict[str, Any]]:
    """Each continent's levels, for the world page."""
    return [{"index": k, "levels": [lo, hi], "endgame": lo > lv.MAX_LEVEL} for k, (lo, hi) in enumerate(of_world(store))]
