"""Save slots and rewind.

A save is a full copy of the world's database (lore edits, characters, the story,
standings, shops: everything), made with SQLite's online backup so it is consistent
even while the game runs. Copies live beside the world, in ``saves/``:

- manual saves, named by the player, kept until deleted (up to MAX_MANUAL);
- autosaves, taken just before each thing the player does that the DM answers (a line
  of dialogue, a roll, a journey, a rest), the last MAX_AUTO of them. Rewinding to one
  puts the world back to the moment before that action.

Loading or rewinding first autosaves the present, so it can be undone too.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from app.storage.world_store import WorldStore

MAX_AUTO = 30
MAX_MANUAL = 50
KEEP = {"auto": MAX_AUTO, "daily": 14, "recent": 6}  # the host's backups: see backups()
DAILY_EVERY_S = 24 * 3600
RECENT_EVERY_S = 600
NAME_LEN = 60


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


def _last_message_id(store: WorldStore) -> int:
    msgs = store.list_messages(limit=1)
    return msgs[-1]["id"] if msgs else 0


def describe(store: WorldStore) -> dict[str, Any]:
    """Where the story stands, for the save list."""
    play = store.get_meta("play") or {}
    character = (
        store.get_character(play["character_id"]) if play.get("character_id") else None
    )
    here = None
    hex_ = (store.get_meta("party") or {}).get("hex")
    if hex_:
        here = next(
            (
                e["name"]
                for e in store.list_entities("settlement")
                if e["data"].get("hex") == hex_
            ),
            None,
        )
    recent = store.list_messages(limit=12)
    last_dm = next((m["text"] for m in reversed(recent) if m["kind"] == "dm"), "")
    return {
        "day": int((store.get_meta("clock") or {}).get("day", 1)),
        "turn": int(play.get("turn", 0)),
        "character": character
        and {
            "name": character["name"],
            "level": character.get("level", 1),
            "hp": character.get("hp"),
            "max_hp": character.get("max_hp"),
        },
        "place": here,
        "in_combat": play.get("mode") == "combat",
        "scene": " ".join(last_dm.split())[:220],
        "message_id": _last_message_id(store),
    }


def list_saves(store: WorldStore) -> list[dict[str, Any]]:
    saves = [s for s in _load_index(store) if (_dir(store) / s["file"]).exists()]
    return sorted(saves, key=lambda s: s["created_at"], reverse=True)


def save(store: WorldStore, kind: str = "manual", name: str = "") -> dict[str, Any]:
    """Copy the world as it is now into a new save."""
    if kind not in ("manual", *KEEP):
        raise SaveError("Unknown kind of save")
    name = " ".join(name.split())[:NAME_LEN]
    saves = list_saves(store)
    if kind == "manual" and sum(s["kind"] == "manual" for s in saves) >= MAX_MANUAL:
        raise SaveError(
            f"You have {MAX_MANUAL} saves already. Delete one to make room."
        )
    info = describe(store)
    save_id = f"{kind[0]}{int(time.time() * 1000):x}{uuid.uuid4().hex[:4]}"
    entry = {
        "id": save_id,
        "kind": kind,
        "name": name or {"auto": "Autosave", "daily": "Daily backup", "recent": "Backup"}.get(kind, f"Day {info['day']}"),
        "file": f"{save_id}.db",
        "created_at": time.time(),
        **info,
    }
    _copy(store.path, _dir(store) / entry["file"])
    saves.insert(0, entry)
    if kind in KEEP:
        limit = MAX_AUTO if kind == "auto" else KEEP[kind]
        for old in [s for s in saves if s["kind"] == kind][limit:]:
            _remove_file(store, old)
            saves.remove(old)
    _write_index(store, saves)
    return entry


def autosave(store: WorldStore, before: str) -> dict[str, Any] | None:
    """Snapshot the moment before an action, unless nothing has happened since the last one."""
    if not store.get_meta("play"):
        return None
    last = next((s for s in list_saves(store) if s["kind"] == "auto"), None)
    if last and last["message_id"] == _last_message_id(store):
        return None
    return save(store, "auto", before)


def backups(store: WorldStore, started: float, now: float | None = None) -> list[str]:
    """The host's safety nets, taken by the world's clock while the world is awake: a daily
    backup when the server starts and every 24 hours after (the last 14 kept), and a
    backup every 10 minutes (the last 6: "undo the last hour"). Returns the kinds made."""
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


def _find(
    store: WorldStore, save_id: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    saves = list_saves(store)
    entry = next((s for s in saves if s["id"] == save_id), None)
    if not entry:
        raise SaveError("No such save")
    return saves, entry


def load(store: WorldStore, save_id: str) -> dict[str, Any]:
    """Put the world back as it was in a save. The present is autosaved first."""
    _, entry = _find(store, save_id)
    source = _dir(store) / entry["file"]
    # Check the copy opens before touching the live world.
    try:
        with sqlite3.connect(source) as db:
            db.execute("SELECT count(*) FROM meta").fetchone()
    except sqlite3.DatabaseError as exc:
        raise SaveError("That save can't be read") from exc
    if store.get_meta("play"):
        label = f"Before loading “{entry['name']}”"
        save(store, "auto", label)
    _copy(source, store.path)
    WorldStore(store.path)  # bring an older save's tables up to date
    return entry


def rename(store: WorldStore, save_id: str, name: str) -> dict[str, Any]:
    saves, entry = _find(store, save_id)
    name = " ".join(name.split())[:NAME_LEN]
    if not name:
        raise SaveError("A save needs a name")
    entry["name"] = name
    entry["kind"] = "manual"  # naming an autosave keeps it
    _write_index(store, saves)
    return entry


def delete(store: WorldStore, save_id: str) -> None:
    saves, entry = _find(store, save_id)
    _remove_file(store, entry)
    saves.remove(entry)
    _write_index(store, saves)
