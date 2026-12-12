"""Host backups: full copies of a world, for when something goes wrong.

A backup is a full copy of the world's database (characters, the story, the codex,
standings, shops: everything), made with SQLite's online backup so it is consistent
even while the game runs. Copies live beside the world, in ``saves/``. There are no
player saves and no rewind: the world is shared, so going back in time would take
everyone's progress with it. Only the host can restore a backup, and a restore rolls
back every player in the world.

- daily: when the server starts and every 24 hours after, the last 14 kept;
- recent: every 10 minutes while the world is awake, the last 6 ("undo the last hour");
- before_restore: taken just before a restore, the last 3, so a restore can be undone.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from app.storage.world_store import WorldStore

KEEP = {"daily": 14, "recent": 6, "before_restore": 3}
NAMES = {"daily": "Daily backup", "recent": "Backup", "before_restore": "Before a restore"}
DAILY_EVERY_S = 24 * 3600
RECENT_EVERY_S = 600


class SaveError(Exception):
    pass


def _dir(store: WorldStore) -> Path:
    d = store.path.parent / "saves"
    d.mkdir(exist_ok=True)
    return d


def _index_path(store: WorldStore) -> Path:
    return _dir(store) / "index.json"


def _load_index(store: WorldStore) -> list[dict[str, Any]]:
    p = _index_path(store)
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _write_index(store: WorldStore, saves: list[dict[str, Any]]) -> None:
    p = _index_path(store)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(saves, indent=1), encoding="utf-8")
    tmp.replace(p)


def _copy(src: Path, dst: Path) -> None:
    """Copy one SQLite database over another, consistently, with both possibly in use."""
    a = sqlite3.connect(src)
    b = sqlite3.connect(dst)
    try:
        a.backup(b)
    finally:
        b.close()
        a.close()


def describe(store: WorldStore) -> dict[str, Any]:
    """What the world looked like, for the backup list."""
    heroes = [c for c in store.list_characters() if c.get("owner") == "player"]
    return {
        "day": int((store.get_meta("clock") or {}).get("day", 1)),
        "heroes": [{"name": c["name"], "level": c.get("level", 1)} for c in heroes][:8],
    }


def list_saves(store: WorldStore) -> list[dict[str, Any]]:
    saves = [s for s in _load_index(store) if s.get("kind") in KEEP and (_dir(store) / s["file"]).exists()]
    return sorted(saves, key=lambda s: s["created_at"], reverse=True)


def save(store: WorldStore, kind: str) -> dict[str, Any]:
    """Copy the world as it is now into a new backup of this kind."""
    if kind not in KEEP:
        raise SaveError("Unknown kind of backup")
    saves = list_saves(store)
    save_id = f"{kind[0]}{int(time.time() * 1000):x}{uuid.uuid4().hex[:4]}"
    entry = {
        "id": save_id,
        "kind": kind,
        "name": NAMES[kind],
        "file": f"{save_id}.db",
        "created_at": time.time(),
        **describe(store),
    }
    _copy(store.path, _dir(store) / entry["file"])
    saves.insert(0, entry)
    for old in [s for s in saves if s["kind"] == kind][KEEP[kind]:]:
        _remove_file(store, old)
        saves.remove(old)
    _write_index(store, saves)
    return entry


def backups(store: WorldStore, started: float, now: float | None = None) -> list[str]:
    """The host's safety nets, taken by the world's clock while the world is awake: a daily
    backup when the server starts and every 24 hours after, and a backup every 10 minutes
    ("undo the last hour"). Returns the kinds made."""
    now = now or time.time()
    saves = list_saves(store)
    made = []
    daily = next((s for s in saves if s["kind"] == "daily"), None)
    if not daily or daily["created_at"] < started or now - daily["created_at"] >= DAILY_EVERY_S:
        save(store, "daily")
        made.append("daily")
    recent = next((s for s in saves if s["kind"] == "recent"), None)
    if not recent or now - recent["created_at"] >= RECENT_EVERY_S:
        save(store, "recent")
        made.append("recent")
    return made


def _remove_file(store: WorldStore, entry: dict[str, Any]) -> None:
    try:
        (_dir(store) / entry["file"]).unlink()
    except FileNotFoundError:
        pass


def restore(store: WorldStore, save_id: str) -> dict[str, Any]:
    """Put the whole world back as it was in a backup. The present is backed up first."""
    entry = next((s for s in list_saves(store) if s["id"] == save_id), None)
    if not entry:
        raise SaveError("No such backup")
    source = _dir(store) / entry["file"]
    # Check the copy opens before touching the live world.
    try:
        with sqlite3.connect(source) as db:
            db.execute("SELECT count(*) FROM meta").fetchone()
    except sqlite3.DatabaseError as exc:
        raise SaveError("That backup can't be read") from exc
    save(store, "before_restore")
    _copy(source, store.path)
    return entry
