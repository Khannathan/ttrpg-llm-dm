"""Story streaks and each region's chronicle track (rework stage 13).

Two small reasons to sit down and play the story, not just grind:

* **Story streak:** every DM scene played in a row adds to a streak (``play.story_streak``);
  every ``STREAK_EVERY`` scenes pays bonus XP. A grind fight breaks the streak.
* **Region track:** per hero and region (``sheet.region_track``): codex entries found,
  people met and delves cleared there. Points (lore 1, people 2, delves 5) reach milestones
  that pay gold and renown in that region, and a card offer at the top two.
"""

from __future__ import annotations

from typing import Any

STREAK_EVERY = 4
STREAK_XP = 100  # per level of streak reached (4 scenes: 100, 8: 200 ...), capped
STREAK_CAP = 4
POINTS = {"lore": 1, "people": 2, "delves": 5}
MILESTONES = (10, 25, 50, 100)
GOLD_PER_LEVEL = 10  # times the milestone's number (1-4)
RENOWN = (20, 40, 60, 100)


def region_here(store: Any) -> dict[str, Any] | None:
    from app.play import renown as ren

    return ren.region_here(store)


def points(entry: dict[str, Any]) -> int:
    return sum(POINTS[k] * int(entry.get(k, 0)) for k in POINTS)


def add(store: Any, sheet: dict[str, Any], kind: str, n: int, turn: int) -> list[str]:
    """Count ``n`` of ``kind`` (lore, people, delves) in the region the party stands in, and
    pay any milestone reached. Returns lines for the log."""
    if n <= 0 or kind not in POINTS:
        return []
    region = region_here(store)
    if not region:
        return []
    entry = sheet.setdefault("region_track", {}).setdefault(region["id"], {"name": region["name"], "claimed": []})
    entry[kind] = int(entry.get(kind, 0)) + int(n)
    lines = []
    for i, m in enumerate(MILESTONES):
        if points(entry) >= m and m not in entry["claimed"]:
            entry["claimed"].append(m)
            lines.append(_reward(store, sheet, region, i, turn))
    return lines


def _reward(store: Any, sheet: dict[str, Any], region: dict[str, Any], i: int, turn: int) -> str:
    from app.play import renown as ren
    from app.play.cards import rewards as crw

    gold = GOLD_PER_LEVEL * int(sheet.get("level", 1)) * (i + 1)
    sheet["gold"] = int(sheet.get("gold", 0)) + gold
    ren.award(store, sheet, RENOWN[i], f"knowing {region['name']} well", turn)
    line = f"Your chronicle of {region['name']} reaches {MILESTONES[i]} points: +{gold} gold"
    if i >= 2:
        crw.offer(sheet, "quest")
        line += " and a card offer on your deck screen"
    store.add_message("renown", line + ".", {"region_id": region["id"], "milestone": MILESTONES[i]}, turn)
    return line


def scene(play: dict[str, Any], sheet: dict[str, Any]) -> int:
    """A DM scene was played: grow the streak and pay its bonus XP. Returns the XP paid."""
    play["story_streak"] = int(play.get("story_streak", 0)) + 1
    n = play["story_streak"]
    if n % STREAK_EVERY:
        return 0
    xp = STREAK_XP * min(STREAK_CAP, n // STREAK_EVERY)
    sheet["xp"] = int(sheet.get("xp", 0)) + xp
    return xp


def break_streak(play: dict[str, Any]) -> None:
    play["story_streak"] = 0


def view(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """Each region's track for the hero sheet."""
    out = []
    for rid, e in (sheet.get("region_track") or {}).items():
        pts = points(e)
        nxt = next((m for m in MILESTONES if m > pts), None)
        out.append({"region_id": rid, "name": e.get("name", ""), "lore": int(e.get("lore", 0)),
                    "people": int(e.get("people", 0)), "delves": int(e.get("delves", 0)),
                    "points": pts, "next": nxt})  # fmt: skip
    return sorted(out, key=lambda r: -r["points"])
