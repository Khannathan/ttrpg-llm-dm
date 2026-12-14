"""Export a world as one file, and import it again (on this machine or a friend's).

The file is a zip holding ``world.db`` and the world's save slots. The database is copied
with SQLite's backup API, so an export taken mid-game is consistent.
"""

from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from app.editor.fields import EditError
from app.storage import sqlite_files
from app.storage.world_store import WorldRegistry, WorldStore

FORMAT = "ttrpg-llm-dm world"
MAX_IMPORT_BYTES = 512 * 1024 * 1024
MAX_UNPACKED_BYTES = 2 * 1024 * 1024 * 1024


def _db_bytes(path: Path) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "world.db"
        src = sqlite3.connect(path)
        dst = sqlite3.connect(copy)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return copy.read_bytes()


def export_world(registry: WorldRegistry, world_id: str) -> tuple[str, bytes]:
    db_path = registry.path_for(world_id)
    folder = db_path.parent
    store = WorldStore(db_path)
    name = (store.get_meta("overview") or {}).get("name") or world_id
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps({"format": FORMAT, "version": 1, "name": name, "world_id": world_id}))
        z.writestr("world.db", _db_bytes(db_path))
        saves = folder / "saves"
        if saves.is_dir():
            for f in sorted(saves.iterdir()):
                if f.is_file():
                    z.write(f, f"saves/{f.name}")
    safe = "".join(ch if ch.isalnum() or ch in " -_" else "" for ch in name).strip() or "world"
    return f"{safe}.ttrpgworld.zip", buf.getvalue()


def bug_report(registry: WorldRegistry, world_id: str, settings: dict[str, Any]) -> tuple[str, bytes]:
    """Everything needed to look into a problem, in one file: the world as exported, the
    model reply logs, what the game learned about each model, and the settings (without
    the LM Studio password)."""
    from app.config import data_dir

    filename, world = export_world(registry, world_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        with zipfile.ZipFile(io.BytesIO(world)) as w:
            for info in w.infolist():
                z.writestr(f"world/{info.filename}", w.read(info))
        logs = data_dir() / "logs"
        for name in ("llm-replies.old.jsonl", "llm-replies.jsonl", "model-habits.json"):
            if (logs / name).is_file():
                z.write(logs / name, f"logs/{name}")
        llm = dict(settings.get("llm") or {})
        llm.pop("api_token", None)
        z.writestr("settings.json", json.dumps({**settings, "llm": llm}, indent=2))
    return filename.replace(".ttrpgworld.zip", ".bug-report.zip"), buf.getvalue()


def import_world(registry: WorldRegistry, blob: bytes) -> dict[str, Any]:
    if len(blob) > MAX_IMPORT_BYTES:
        raise EditError("That file is too big to be a world")
    try:
        z = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as exc:
        raise EditError("That isn't a world file (expected a .zip exported from this app)") from exc
    with z:
        names = z.namelist()
        if "world.db" not in names:
            raise EditError("That zip has no world in it")
        if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED_BYTES:
            raise EditError("That file is too big to be a world")
        manifest = json.loads(z.read("manifest.json")) if "manifest.json" in names else {}
        hint = str(manifest.get("name") or "imported world")
        world_id, _ = registry.create(hint)
        folder = registry.path_for(world_id).parent
        sqlite_files.release_under(folder)
        for side in ("world.db-wal", "world.db-shm", "world.db"):
            (folder / side).unlink(missing_ok=True)
        (folder / "world.db").write_bytes(z.read("world.db"))
        for n in names:
            # Only flat files in saves/; anything else (or any path trick) is ignored.
            parts = n.split("/")
            if len(parts) == 2 and parts[0] == "saves" and parts[1] and parts[1] not in (".", "..") and "\\" not in n:
                (folder / "saves").mkdir(exist_ok=True)
                (folder / "saves" / parts[1]).write_bytes(z.read(n))
    try:
        store = registry.open(world_id)
        status = store.get_meta("status")
    except sqlite3.DatabaseError as exc:
        registry.delete(world_id)
        raise EditError("The world inside that file is damaged") from exc
    if status is None:
        registry.delete(world_id)
        raise EditError("The world inside that file is damaged")
    store.log_event("imported", {"from": manifest.get("world_id"), "name": hint})
    return {"world_id": world_id, "name": (store.get_meta("overview") or {}).get("name") or hint}


SETTABLE = {
    "world_pace": ("still", "slow", "normal", "fast"),
    "offscreen_fall": (True, False),
    "skill_pace": (0.5, 1.0, 2.0, 5.0),
    "fog_sharing": ("party_guild", "everyone"),
}


def update_settings(store: WorldStore, changes: dict[str, Any]) -> dict[str, Any]:
    """The settings that can change after creation: how the living world behaves."""
    current = store.get_meta("settings") or {}
    clean = {}
    for k, v in changes.items():
        if k not in SETTABLE:
            raise EditError(f"{k} can only be chosen when a world is made")
        if v not in SETTABLE[k]:
            raise EditError(f"{k} must be one of {', '.join(map(str, SETTABLE[k]))}")
        clean[k] = v
    before = {k: current.get(k) for k in clean}
    if before != clean:
        store.set_meta("settings", {**current, **clean})
        store.log_edit("settings", "settings", "Changed how the world moves", before, clean)
        if clean.get("fog_sharing") == "everyone":
            from app.play import fog

            fog.gather(store)
    return store.get_meta("settings")
