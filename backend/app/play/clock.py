"""The world's clock: it runs in real time, one game day per real hour.

The clock only moves while the server runs *and* someone is in the world (a browser open
on it, or a request in the last two minutes), so a world sleeps when its host's PC is off
and when nobody's visiting. Heroes no longer move the clock by resting or travelling; the
one exception is **Pass time** when you're alone in a world.

Each game day the clock crosses runs the living world's daily turn (``play/world.py``).

Stored in the world's ``clock`` meta as ``{"day": int, "seconds": float}``, seconds being
game seconds into the day. Worlds from before this have only ``day`` and start at 8 AM.
"""

from __future__ import annotations

import random
from typing import Any

from app.storage.world_store import WorldStore

REAL_SECONDS_PER_DAY = 3600.0
GAME_SECONDS_PER_DAY = 86400.0
SPEED = GAME_SECONDS_PER_DAY / REAL_SECONDS_PER_DAY  # 24 game seconds per real second
DAWN = 6 * 3600.0
MORNING = 8 * 3600.0  # when an older world's clock starts, and where a skipped day lands

_PARTS = [
    (5, "night"),
    (8, "dawn"),
    (12, "morning"),
    (14, "midday"),
    (18, "afternoon"),
    (21, "evening"),
    (24, "night"),
]


def part_of_day(seconds: float) -> str:
    hour = (seconds % GAME_SECONDS_PER_DAY) / 3600
    return next(name for end, name in _PARTS if hour < end)


def read(store: WorldStore) -> dict[str, Any]:
    raw = store.get_world_meta("clock") or {"day": 1}
    seconds = float(raw.get("seconds", MORNING))
    minute = int(seconds // 60)
    return {
        "day": int(raw.get("day", 1)),
        "seconds": seconds,
        "time": f"{minute // 60:02d}:{minute % 60:02d}",
        "part": part_of_day(seconds),
        "real_seconds_per_day": REAL_SECONDS_PER_DAY,
    }


def label(store: WorldStore) -> str:
    c = read(store)
    return f"Day {c['day']}, {c['part']} ({c['time']})"


def _write(store: WorldStore, day: int, seconds: float) -> None:
    raw = dict(store.get_world_meta("clock") or {})
    raw.update(day=day, seconds=round(seconds, 1))
    store.set_world_meta("clock", raw)


def advance(store: WorldStore, real_seconds: float) -> int:
    """Move the clock on by some real seconds. Returns how many new days began."""
    c = read(store)
    total = c["seconds"] + max(0.0, real_seconds) * SPEED
    days = int(total // GAME_SECONDS_PER_DAY)
    _write(store, c["day"] + days, total % GAME_SECONDS_PER_DAY)
    return days


def skip_days(store: WorldStore, days: int) -> int:
    """Pass time: jump to the morning ``days`` days on. Returns the new day."""
    c = read(store)
    day = c["day"] + max(1, int(days))
    _write(store, day, MORNING)
    return day


def new_days(
    store: WorldStore, days: int, rng: random.Random | None = None, add_news: bool = True
) -> list[dict[str, Any]]:
    """The world's daily turn for each day that began, for every hero in it at once.

    Towns where a hero stands are spared, as are the people who gave anyone a quest.
    The news goes into the story of every hero whose adventure is under way.
    """
    from app.play import adventures, world as wld
    from app.play import quests as qst

    if days <= 0:
        return []
    heroes = [c for c in store.list_characters(owner="player") if not c.get("dead")]
    here = {(c.get("location") or {}).get("settlement_id") for c in heroes} - {None}
    protected: set[str] = set()
    running = []
    for hero in heroes:
        with adventures.playing(hero["id"]):
            play = store.get_meta("play")
            if not play or play.get("over"):
                continue
            running.append((hero["id"], play))
            protected |= {q["giver_id"] for q in qst.active(store) if q.get("giver_id")}
    with adventures.playing(""):
        items = wld.tick(store, rng, days=days, here_ids=here, protected=protected)
    if items and add_news:
        text = " ".join(i["text"] for i in items[-4:])
        for hero_id, play in running:
            with adventures.playing(hero_id):
                store.add_message("news", f"News of the world: {text}", {"items": items[-6:]}, play.get("turn", 0))
    return items
