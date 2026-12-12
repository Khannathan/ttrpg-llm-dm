"""Companion approval from deeds the game records (rework stage 14).

A companion's likes and dislikes are free text the DM wrote ("protecting the weak",
"cowardice"). Code reads them once into deed kinds (``companion.deeds``), and from then on
approval moves only when the game records one of those deeds: a quest finished, a great foe
felled, a delve cleared, a bold or a careful way chosen, a good or a bad word earned, lore
found, gold won, an evening heard out at camp. The DM still gives them a voice, but its
numbers no longer move approval.

Each deed moves approval by its weight, at most ``DAILY_MOVE`` either way in a day, so a
long grind can't drive someone off by itself. Two companions who feel opposite ways about
the same weighty deed drift apart a little; two who agree grow closer.
"""

from __future__ import annotations

import re
from typing import Any

from app.play import companion as comp

WEIGHT = {
    "quest": 6,  # a quest finished
    "boss": 2,  # an elite or a boss felled
    "delve": 4,  # a delve cleared
    "bold": 2,  # the bold way in a delve
    "careful": 2,  # the careful way in a delve
    "kindness": 3,  # someone thinks better of you
    "cruelty": 4,  # someone thinks less of you
    "lore": 1,  # something new in the codex
    "wealth": 2,  # a fat purse (a quest or delve paying well)
    "camp": 1,  # heard out by the fire (everyone likes that)
}
WORDS = {
    "quest": r"help|aid|duty|promise|honou?r|oath|people|serv|just|loyal|keep(ing)? (their|your) word",
    "boss": r"glory|battle|fight|strength|challeng|slay|monster|war|combat|hunt|valou?r|prove",
    "delve": r"explor|ruin|discover|adventur|depth|wander|journey|unknown|dungeon|tomb",
    "bold": r"bold|daring|risk|reckless|courage|brave|thrill|danger",
    "careful": r"caution|careful|patien|plan|prudence|safe|wis(e|dom)|cowardice|coward",
    "kindness": r"kind|mercy|merciful|compassion|protect|weak|innocent|charit|heal|good|gentle|friend",
    "cruelty": r"cruel|ruthless|intimidat|fear|dominan|violen|bully|torment|threat|betray|lie|lying|decei",
    "lore": r"knowledge|lore|learn|histor|book|secret|magic|stud|scholar|truth|myster",
    "wealth": r"gold|wealth|profit|coin|trade|treasure|rich|greed|money|bargain",
}
# A dislike written as the opposite of a deed ("cowardice") counts against the bold deed's
# opposite: disliking cowardice means liking the bold way, not disliking care.
FLIPS = {"careful": "bold"}
COWARD = re.compile(r"coward", re.I)
DAILY_MOVE = 15
BOND_POINTS = 1  # how far a weighty shared or split view moves a bond (x companion.BOND_STEP)


def _kinds(texts: list[str]) -> list[str]:
    out: list[str] = []
    for t in texts:
        for kind, pat in WORDS.items():
            if re.search(pat, t, re.I) and kind not in out:
                out.append(kind)
    return out


def _by_alignment(alignment: str) -> tuple[list[str], list[str]]:
    a = alignment.lower()
    if "good" in a:
        return ["quest", "kindness"], ["cruelty"]
    if "evil" in a:
        return ["wealth", "boss"], ["kindness"]
    if "chaotic" in a:
        return ["bold", "delve"], ["careful"]
    if "lawful" in a:
        return ["quest", "careful"], ["bold"]
    return ["lore", "delve"], ["cruelty"]


def deeds(c: dict[str, Any]) -> dict[str, list[str]]:
    """The deed kinds this companion likes and dislikes, read once from their words."""
    info = c["companion"]
    if info.get("deeds"):
        return info["deeds"]
    likes = _kinds(info.get("likes") or [])
    dislikes = []
    for t in info.get("dislikes") or []:
        if COWARD.search(t):
            if "bold" not in likes:
                likes.append("bold")
            if "careful" not in dislikes:
                dislikes.append("careful")
            continue
        dislikes += [k for k in _kinds([t]) if k not in dislikes]
    dislikes = [k for k in dislikes if k not in likes]
    base_l, base_d = _by_alignment(c.get("alignment", ""))
    if not likes:
        likes = [k for k in base_l if k not in dislikes]
    if not dislikes:
        dislikes = [k for k in base_d if k not in likes]
    info["deeds"] = {"likes": likes[:4], "dislikes": dislikes[:3]}
    return info["deeds"]


def feeling(c: dict[str, Any], kind: str) -> int:
    """+weight if they like this deed, -weight if they can't stand it, else 0."""
    if kind == "camp":
        return WEIGHT["camp"]
    d = deeds(c)
    if kind in d["likes"]:
        return WEIGHT[kind]
    if kind in d["dislikes"]:
        return -WEIGHT[kind]
    return 0


def move(c: dict[str, Any], points: int, day: int) -> dict[str, Any]:
    """Move approval by ``points`` within today's limit. Returns delta, warn, leave."""
    info = c["companion"]
    if info.get("moved_day") != day:
        info["moved_day"], info["moved_up"], info["moved_down"] = day, 0, 0
    if points > 0:
        points = min(points, DAILY_MOVE - int(info.get("moved_up", 0)))
        info["moved_up"] = int(info.get("moved_up", 0)) + max(0, points)
    elif points < 0:
        points = -min(-points, DAILY_MOVE - int(info.get("moved_down", 0)))
        info["moved_down"] = int(info.get("moved_down", 0)) - min(0, points)
    before = info["approval"]
    info["approval"] = max(-100, min(100, before + points))
    out = {"delta": info["approval"] - before, "warn": False, "leave": False}
    if info["approval"] <= comp.LEAVE_AT:
        info["status"] = "left"
        out["leave"] = True
    elif info["approval"] <= comp.WARN_AT and not info.get("warned"):
        info["warned"] = True
        out["warn"] = True
    elif info["approval"] > comp.WARN_AT + 15:
        info["warned"] = False
    return out


def record(party: list[dict[str, Any]], kind: str, day: int) -> list[dict[str, Any]]:
    """A deed happened: move each companion's approval (and bonds between them). The sheets
    are changed in place; the caller saves them. Returns one entry per companion moved:
    {id, name, delta, warn, leave, bond: {other_id: clash/split flags}}."""
    out = []
    felt = {c["id"]: feeling(c, kind) for c in party}
    for c in party:
        if not felt[c["id"]]:
            continue
        change = move(c, felt[c["id"]], day)
        entry = {"id": c["id"], "name": c["name"], **change, "bond": {}}
        if WEIGHT[kind] >= 3:
            for o in party:
                if o["id"] == c["id"] or not felt[o["id"]]:
                    continue
                agree = (felt[o["id"]] > 0) == (felt[c["id"]] > 0)
                entry["bond"][o["id"]] = comp.apply_bond(c, o, BOND_POINTS if agree else -BOND_POINTS)
        if change["delta"] or change["leave"] or change["warn"] or any(f["clash"] or f["split"] for f in entry["bond"].values()):
            out.append(entry)
    return out


def line(changes: list[dict[str, Any]], why: str) -> str:
    """One log line for a deed: who approved, who didn't."""
    up = [c["name"] for c in changes if c["delta"] > 0]
    down = [c["name"] for c in changes if c["delta"] < 0]
    bits = []
    if up:
        bits.append(f"{' and '.join(up)} approve{'s' if len(up) == 1 else ''}")
    if down:
        bits.append(f"{' and '.join(down)} disapprove{'s' if len(down) == 1 else ''}")
    return (", ".join(bits) + f": {why}.") if bits else ""
