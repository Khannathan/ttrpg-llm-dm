"""Every picture a world has, and the ones still to draw.

World meta ``art``: design key -> {rows, by ("ai" or "library")}. World meta ``art_queue``:
designs waiting for the model, oldest first. A card design is its card key (every Longsword:
Strike shares one picture); a foe is its name; a boss gets a bigger frame.
"""

from __future__ import annotations

import re
from typing import Any

from app.art import library

ART = "art"
QUEUE = "art_queue"
MAX_QUEUE = 300


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-") or "x"


def card_subject(card: dict[str, Any]) -> dict[str, Any]:
    key = card.get("key") or _slug(card.get("name", ""))
    name = card.get("name", "")
    base = name.split(":")[-1].strip() if ":" in name else name
    return {
        "key": f"card:{key}",
        "name": base,
        "text": " ".join(filter(None, [name, card.get("type") or card.get("kind") or "", card.get("text") or ""])),
        "kind": "card",
    }


def foe_subject(foe: dict[str, Any]) -> dict[str, Any]:
    boss = foe.get("threat") == "boss"
    base = re.sub(r"\s+\d+$", "", foe.get("name", "")).strip()  # "Bandit 2" -> "Bandit"
    return {
        "key": f"{'boss' if boss else 'foe'}:{_slug(base)}",
        "name": base,
        "text": " ".join(filter(None, [foe.get("description", ""), foe.get("attack_name", "")])),
        "kind": "boss" if boss else "foe",
    }


def get(store: Any, key: str) -> dict[str, Any] | None:
    return (store.get_world_meta(ART) or {}).get(key)


def put(store: Any, key: str, rows: list[str], by: str) -> None:
    art = dict(store.get_world_meta(ART) or {})
    art[key] = {"rows": rows, "by": by}
    store.set_world_meta(ART, art)
    queue = [q for q in (store.get_world_meta(QUEUE) or []) if q["key"] != key]
    store.set_world_meta(QUEUE, queue)


def queued(store: Any) -> list[dict[str, Any]]:
    return list(store.get_world_meta(QUEUE) or [])


def want(store: Any, subjects: list[dict[str, Any]], drawing: bool = True) -> dict[str, list[str] | None]:
    """Each subject's picture, or None while it waits for the model. With drawing off,
    the library's picture is saved at once."""
    art = store.get_world_meta(ART) or {}
    queue = store.get_world_meta(QUEUE) or []
    waiting = {q["key"] for q in queue}
    out: dict[str, list[str] | None] = {}
    changed = False
    for s in subjects:
        have = art.get(s["key"])
        if have:
            out[s["key"]] = have["rows"]
            continue
        if not drawing:
            rows = library.draw(s["name"], s["text"], s["kind"])
            art = dict(art)
            art[s["key"]] = {"rows": rows, "by": "library"}
            store.set_world_meta(ART, art)
            out[s["key"]] = rows
            continue
        out[s["key"]] = None
        if s["key"] not in waiting and len(queue) < MAX_QUEUE:
            queue.append(s)
            waiting.add(s["key"])
            changed = True
    if changed:
        store.set_world_meta(QUEUE, queue)
    return out


def dress_cards(store: Any, cards: list[dict[str, Any]], drawing: bool = True) -> None:
    """Give each card dict its ``art`` (rows, or None while it's being drawn)."""
    subjects = [card_subject(c) for c in cards]
    found = want(store, subjects, drawing)
    for c, s in zip(cards, subjects):
        c["art"] = found.get(s["key"])


def dress_foes(store: Any, foes: list[dict[str, Any]], drawing: bool = True) -> None:
    subjects = [foe_subject(f) for f in foes]
    found = want(store, subjects, drawing)
    for f, s in zip(foes, subjects):
        f["art"] = found.get(s["key"])
