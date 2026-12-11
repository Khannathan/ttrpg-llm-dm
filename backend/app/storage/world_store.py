"""One SQLite file per world: ``data/worlds/<world_id>/world.db``.

Tables
- ``meta``      key/value JSON: settings, overview, generation status, step outputs
- ``entities``  every generated thing (race, class, faction, region, settlement, poi,
                npc, deity) as JSON, with an ``image_path`` slot for future image gen
- ``hexes``     the map grid; code-generated geometry, LLM-generated names
- ``roads``     road paths between settlements
- ``lore``      the codex: generated, player-written, or AI-expanded entries
- ``lore_revisions`` earlier versions of edited entries, so an edit can be undone
- ``characters`` player characters (owner "player"); companions later (owner "ai"),
                and other humans when multiplayer arrives
- ``messages``  the play log shown to the player: their actions, DM narration, rolls, combat
- ``events``    append-only game log; later stages use it for turns, saves and rewind
- ``edits``     the world editor's history: what each edit changed, so any edit can be undone

The folder per world leaves room for save slots and generated images next to the db.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from contextvars import ContextVar
from typing import Any, Iterator

SCHEMA_VERSION = 1

# Whose adventure a request is about: the id of the hero being played, or "" for the
# world itself. Several players share a world, and each hero has their own adventure:
# these meta keys and the message log are kept per hero. Set by the server per request.
ADVENTURE: ContextVar[str] = ContextVar("adventure", default="")
# The hero acting in this request. Usually the adventure's own hero; in a party of players
# the adventure is the party leader's, and HERO is whichever member is acting.
HERO: ContextVar[str] = ContextVar("hero", default="")
SCOPED_META = frozenset({"play", "party", "summary", "quests", "reputation", "revealed"})
# A new adventure starts from the world's own copy of these (the start hex, its fog).
INHERITED_META = frozenset({"party", "revealed"})


def scoped_key(key: str, adventure: str | None = None) -> str:
    adventure = ADVENTURE.get() if adventure is None else adventure
    return f"{key}@{adventure}" if adventure and key in SCOPED_META else key

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entities (
    id         TEXT PRIMARY KEY,
    kind       TEXT NOT NULL,
    name       TEXT NOT NULL,
    data       TEXT NOT NULL,
    image_path TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS entities_kind ON entities(kind);
CREATE TABLE IF NOT EXISTS hexes (
    col        INTEGER NOT NULL,
    row        INTEGER NOT NULL,
    terrain    TEXT NOT NULL,
    elevation  REAL NOT NULL,
    region_id  TEXT,
    feature_id TEXT,
    road       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (col, row)
);
CREATE TABLE IF NOT EXISTS roads (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    from_id TEXT NOT NULL,
    to_id   TEXT NOT NULL,
    path    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lore (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    category   TEXT NOT NULL,
    body       TEXT NOT NULL,
    entity_id  TEXT,
    source     TEXT NOT NULL,
    discovered INTEGER NOT NULL DEFAULT 1,
    tags       TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS lore_category ON lore(category);
CREATE TABLE IF NOT EXISTS lore_revisions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lore_id    TEXT NOT NULL,
    title      TEXT NOT NULL,
    category   TEXT NOT NULL,
    body       TEXT NOT NULL,
    source     TEXT NOT NULL,
    saved_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS lore_revisions_lore ON lore_revisions(lore_id);
CREATE TABLE IF NOT EXISTS characters (
    id         TEXT PRIMARY KEY,
    owner      TEXT NOT NULL,
    name       TEXT NOT NULL,
    data       TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    turn       INTEGER NOT NULL,
    kind       TEXT NOT NULL,
    text       TEXT NOT NULL,
    data       TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS edits (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    action   TEXT NOT NULL,
    target   TEXT NOT NULL,
    label    TEXT NOT NULL,
    before   TEXT NOT NULL,
    after    TEXT NOT NULL,
    saved_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS edits_target ON edits(target);
CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    turn       INTEGER NOT NULL,
    kind       TEXT NOT NULL,
    payload    TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:40] or "x"


class WorldStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as db:
            # WAL lets several players read while one writes.
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_SCHEMA)
            cols = {r["name"] for r in db.execute("PRAGMA table_info(messages)")}
            if "adventure" not in cols:  # worlds from before each hero had their own story
                db.execute("ALTER TABLE messages ADD COLUMN adventure TEXT NOT NULL DEFAULT ''")
            db.execute("CREATE INDEX IF NOT EXISTS messages_adventure ON messages(adventure, id)")
            if self.get_meta("schema_version") is None:
                self._set_meta(db, "schema_version", SCHEMA_VERSION)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        finally:
            db.close()

    # ---- meta ----------------------------------------------------------------

    @staticmethod
    def _set_meta(db: sqlite3.Connection, key: str, value: Any) -> None:
        db.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value)),
        )

    def set_meta(self, key: str, value: Any) -> None:
        with self._conn() as db:
            self._set_meta(db, scoped_key(key), value)

    def get_meta(self, key: str, default: Any = None) -> Any:
        own = scoped_key(key)
        with self._conn() as db:
            row = db.execute("SELECT value FROM meta WHERE key=?", (own,)).fetchone()
            if row is None and own != key and key in INHERITED_META:
                row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def get_world_meta(self, key: str, default: Any = None) -> Any:
        """The world's own value of a key, whoever's adventure this is."""
        with self._conn() as db:
            row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_world_meta(self, key: str, value: Any) -> None:
        with self._conn() as db:
            self._set_meta(db, key, value)

    def move_meta(self, old: str, new: str) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM meta WHERE key=?", (new,))
            db.execute("UPDATE meta SET key=? WHERE key=?", (new, old))

    def forget_adventure(self, adventure: str) -> None:
        """Remove a hero's adventure: their story log and their copy of every scoped key."""
        if not adventure:
            return
        with self._conn() as db:
            for key in SCOPED_META:
                db.execute("DELETE FROM meta WHERE key=?", (f"{key}@{adventure}",))
            db.execute("DELETE FROM messages WHERE adventure=?", (adventure,))

    def meta_keys(self, prefix: str) -> list[str]:
        """The meta keys that start with ``prefix``."""
        with self._conn() as db:
            rows = db.execute("SELECT key FROM meta WHERE substr(key, 1, ?) = ? ORDER BY key", (len(prefix), prefix)).fetchall()
        return [r["key"] for r in rows]

    def delete_meta_prefix(self, prefix: str) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM meta WHERE key LIKE ?", (prefix + "%",))

    # ---- entities ----------------------------------------------------------

    def new_entity_id(self, kind: str, name: str) -> str:
        base = f"{kind}:{slugify(name)}"
        with self._conn() as db:
            if not db.execute("SELECT 1 FROM entities WHERE id=?", (base,)).fetchone():
                return base
        return f"{base}-{uuid.uuid4().hex[:4]}"

    def put_entity(self, kind: str, name: str, data: dict[str, Any], entity_id: str | None = None) -> str:
        entity_id = entity_id or self.new_entity_id(kind, name)
        now = time.time()
        with self._conn() as db:
            db.execute(
                """INSERT INTO entities(id, kind, name, data, created_at, updated_at)
                   VALUES(?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name, data=excluded.data,
                   updated_at=excluded.updated_at""",
                (entity_id, kind, name, json.dumps(data), now, now),
            )
        return entity_id

    def get_entity(self, entity_id: str) -> dict[str, Any] | None:
        with self._conn() as db:
            row = db.execute("SELECT * FROM entities WHERE id=?", (entity_id,)).fetchone()
        return _entity(row) if row else None

    def list_entities(self, kind: str | None = None) -> list[dict[str, Any]]:
        with self._conn() as db:
            if kind:
                rows = db.execute("SELECT * FROM entities WHERE kind=? ORDER BY created_at, rowid", (kind,))
            else:
                rows = db.execute("SELECT * FROM entities ORDER BY kind, created_at, rowid")
            return [_entity(r) for r in rows.fetchall()]

    def delete_entity(self, entity_id: str) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM entities WHERE id=?", (entity_id,))

    def clear_entities(self, kind: str) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM entities WHERE kind=?", (kind,))

    # ---- map -----------------------------------------------------------------

    def save_map(self, hexes: list[dict[str, Any]], roads: list[dict[str, Any]]) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM hexes")
            db.execute("DELETE FROM roads")
            db.executemany(
                """INSERT INTO hexes(col, row, terrain, elevation, region_id, feature_id, road)
                   VALUES(:col, :row, :terrain, :elevation, :region_id, :feature_id, :road)""",
                hexes,
            )
            db.executemany(
                "INSERT INTO roads(from_id, to_id, path) VALUES(?, ?, ?)",
                [(r["from_id"], r["to_id"], json.dumps(r["path"])) for r in roads],
            )

    def get_hexes(self, cells: list[tuple[int, int]]) -> list[dict[str, Any]]:
        if not cells:
            return []
        with self._conn() as db:
            rows = []
            for c, r in cells:
                row = db.execute("SELECT * FROM hexes WHERE col=? AND row=?", (c, r)).fetchone()
                if row:
                    rows.append({**dict(row), "road": bool(row["road"])})
        return rows

    def all_hexes(self) -> list[dict[str, Any]]:
        with self._conn() as db:
            rows = db.execute("SELECT * FROM hexes ORDER BY col, row").fetchall()
        return [{**dict(r), "road": bool(r["road"])} for r in rows]

    def put_hexes(self, hexes: list[dict[str, Any]]) -> None:
        """Write some cells back (the editor's painting and its undo)."""
        with self._conn() as db:
            db.executemany(
                """UPDATE hexes SET terrain=:terrain, elevation=:elevation, region_id=:region_id,
                   feature_id=:feature_id, road=:road WHERE col=:col AND row=:row""",
                [{**h, "road": int(bool(h["road"]))} for h in hexes],
            )

    def set_roads(self, roads: list[dict[str, Any]]) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM roads")
            db.executemany(
                "INSERT INTO roads(from_id, to_id, path) VALUES(?, ?, ?)",
                [(r["from_id"], r["to_id"], json.dumps(r["path"])) for r in roads],
            )

    def load_map(self) -> dict[str, Any]:
        with self._conn() as db:
            hexes = [dict(r) for r in db.execute("SELECT * FROM hexes ORDER BY row, col")]
            roads = [
                {"from_id": r["from_id"], "to_id": r["to_id"], "path": json.loads(r["path"])}
                for r in db.execute("SELECT * FROM roads ORDER BY id")
            ]
        for h in hexes:
            h["road"] = bool(h["road"])
        return {"hexes": hexes, "roads": roads}

    # ---- lore ----------------------------------------------------------------

    def add_lore(
        self,
        title: str,
        category: str,
        body: str,
        *,
        source: str = "generated",
        entity_id: str | None = None,
        discovered: bool = True,
        tags: list[str] | None = None,
    ) -> str:
        lore_id = f"lore:{slugify(title)}-{uuid.uuid4().hex[:6]}"
        now = time.time()
        with self._conn() as db:
            db.execute(
                """INSERT INTO lore(id, title, category, body, entity_id, source, discovered, tags,
                   created_at, updated_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (lore_id, title, category, body, entity_id, source, int(discovered), json.dumps(tags or []), now, now),
            )
        return lore_id

    def list_lore(self, category: str | None = None, include_undiscovered: bool = False) -> list[dict[str, Any]]:
        sql = f"SELECT *, {_REVISION_COUNT} FROM lore WHERE 1=1"
        args: list[Any] = []
        if category:
            sql += " AND category=?"
            args.append(category)
        if not include_undiscovered:
            sql += " AND discovered=1"
        sql += " ORDER BY category, title"
        with self._conn() as db:
            return [_lore(r) for r in db.execute(sql, args).fetchall()]

    def get_lore(self, lore_id: str) -> dict[str, Any] | None:
        with self._conn() as db:
            row = db.execute(f"SELECT *, {_REVISION_COUNT} FROM lore WHERE id=?", (lore_id,)).fetchone()
        return _lore(row) if row else None

    def update_lore(
        self,
        lore_id: str,
        *,
        title: str | None = None,
        body: str | None = None,
        category: str | None = None,
        source: str | None = None,
    ) -> dict[str, Any] | None:
        """Change an entry, keeping the version it replaces in ``lore_revisions``."""
        current = self.get_lore(lore_id)
        if current is None:
            return None
        new = {
            "title": current["title"] if title is None else title,
            "body": current["body"] if body is None else body,
            "category": current["category"] if category is None else category,
            "source": current["source"] if source is None else source,
        }
        if all(new[k] == current[k] for k in new):
            return current
        now = time.time()
        with self._conn() as db:
            db.execute(
                """INSERT INTO lore_revisions(lore_id, title, category, body, source, saved_at)
                   VALUES(?, ?, ?, ?, ?, ?)""",
                (lore_id, current["title"], current["category"], current["body"], current["source"], now),
            )
            db.execute(
                "UPDATE lore SET title=?, body=?, category=?, source=?, updated_at=? WHERE id=?",
                (new["title"], new["body"], new["category"], new["source"], now, lore_id),
            )
        return self.get_lore(lore_id)

    def lore_revisions(self, lore_id: str) -> list[dict[str, Any]]:
        """Earlier versions of an entry, newest first."""
        with self._conn() as db:
            rows = db.execute(
                "SELECT * FROM lore_revisions WHERE lore_id=? ORDER BY id DESC", (lore_id,)
            ).fetchall()
        return [
            {
                "id": r["id"],
                "title": r["title"],
                "category": r["category"],
                "body": r["body"],
                "source": r["source"],
                "saved_at": r["saved_at"],
            }
            for r in rows
        ]

    def restore_lore(self, lore_id: str, revision_id: int) -> dict[str, Any] | None:
        """Bring back an earlier version (the current one goes into the history too)."""
        rev = next((r for r in self.lore_revisions(lore_id) if r["id"] == revision_id), None)
        if rev is None:
            return None
        return self.update_lore(
            lore_id, title=rev["title"], body=rev["body"], category=rev["category"], source=rev["source"]
        )

    def delete_lore(self, lore_id: str) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM lore WHERE id=?", (lore_id,))
            db.execute("DELETE FROM lore_revisions WHERE lore_id=?", (lore_id,))

    def clear_lore(self, source: str = "generated") -> None:
        with self._conn() as db:
            db.execute("DELETE FROM lore WHERE source=?", (source,))

    def put_lore_row(self, entry: dict[str, Any]) -> None:
        """Put back an entry exactly as it was (undoing a delete in the editor)."""
        with self._conn() as db:
            db.execute(
                """INSERT OR REPLACE INTO lore(id, title, category, body, entity_id, source, discovered, tags,
                   created_at, updated_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    entry["id"], entry["title"], entry["category"], entry["body"], entry.get("entity_id"),
                    entry["source"], int(entry.get("discovered", True)), json.dumps(entry.get("tags") or []),
                    entry.get("created_at") or time.time(), time.time(),
                ),
            )

    # ---- world editor history ------------------------------------------------

    def log_edit(self, action: str, target: str, label: str, before: Any, after: Any) -> int:
        with self._conn() as db:
            cur = db.execute(
                "INSERT INTO edits(action, target, label, before, after, saved_at) VALUES(?, ?, ?, ?, ?, ?)",
                (action, target, label, json.dumps(before), json.dumps(after), time.time()),
            )
            return int(cur.lastrowid)

    def list_edits(self, target: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        sql = "SELECT * FROM edits"
        args: list[Any] = []
        if target:
            sql += " WHERE target=?"
            args.append(target)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self._conn() as db:
            return [_edit(r) for r in db.execute(sql, args).fetchall()]

    def get_edit(self, edit_id: int) -> dict[str, Any] | None:
        with self._conn() as db:
            row = db.execute("SELECT * FROM edits WHERE id=?", (edit_id,)).fetchone()
        return _edit(row) if row else None

    # ---- characters ----------------------------------------------------------

    def put_character(self, name: str, data: dict[str, Any], owner: str = "player", character_id: str | None = None) -> str:
        character_id = character_id or f"pc:{slugify(name)}-{uuid.uuid4().hex[:6]}"
        now = time.time()
        with self._conn() as db:
            db.execute(
                """INSERT INTO characters(id, owner, name, data, created_at, updated_at) VALUES(?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name, data=excluded.data, updated_at=excluded.updated_at""",
                (character_id, owner, name, json.dumps(data), now, now),
            )
        return character_id

    def get_character(self, character_id: str) -> dict[str, Any] | None:
        with self._conn() as db:
            row = db.execute("SELECT * FROM characters WHERE id=?", (character_id,)).fetchone()
        return _character(row) if row else None

    def list_characters(self, owner: str | None = None) -> list[dict[str, Any]]:
        with self._conn() as db:
            if owner:
                rows = db.execute("SELECT * FROM characters WHERE owner=? ORDER BY created_at", (owner,))
            else:
                rows = db.execute("SELECT * FROM characters ORDER BY created_at")
            return [_character(r) for r in rows.fetchall()]

    def delete_character(self, character_id: str) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM characters WHERE id=?", (character_id,))

    # ---- play log --------------------------------------------------------------

    def add_message(self, kind: str, text: str, data: dict[str, Any] | None = None, turn: int = 0) -> dict[str, Any]:
        with self._conn() as db:
            cur = db.execute(
                "INSERT INTO messages(turn, kind, text, data, created_at, adventure) VALUES(?, ?, ?, ?, ?, ?)",
                (turn, kind, text, json.dumps(data or {}), time.time(), ADVENTURE.get()),
            )
            message_id = int(cur.lastrowid)
        return {"id": message_id, "turn": turn, "kind": kind, "text": text, "data": data or {}}

    def list_messages(self, after_id: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        """Messages after ``after_id``, oldest first (the last ``limit`` of them)."""
        with self._conn() as db:
            rows = db.execute(
                "SELECT * FROM (SELECT * FROM messages WHERE id > ? AND adventure = ? ORDER BY id DESC LIMIT ?)"
                " ORDER BY id",
                (after_id, ADVENTURE.get(), limit),
            ).fetchall()
        return [
            {"id": r["id"], "turn": r["turn"], "kind": r["kind"], "text": r["text"], "data": json.loads(r["data"])}
            for r in rows
        ]

    def clear_messages(self) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM messages WHERE adventure=?", (ADVENTURE.get(),))

    def adopt_messages(self, adventure: str) -> None:
        """Older worlds had one story log: it becomes this hero's."""
        with self._conn() as db:
            db.execute("UPDATE messages SET adventure=? WHERE adventure=''", (adventure,))

    def set_lore_discovered(self, entity_id: str) -> bool:
        """Reveal an entity's codex entry. Returns True if it was hidden before."""
        with self._conn() as db:
            cur = db.execute("UPDATE lore SET discovered=1 WHERE entity_id=? AND discovered=0", (entity_id,))
            return cur.rowcount > 0

    # ---- events --------------------------------------------------------------

    def log_event(self, kind: str, payload: dict[str, Any], turn: int = 0) -> int:
        with self._conn() as db:
            cur = db.execute(
                "INSERT INTO events(turn, kind, payload, created_at) VALUES(?, ?, ?, ?)",
                (turn, kind, json.dumps(payload), time.time()),
            )
            return int(cur.lastrowid)


def _entity(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "kind": row["kind"],
        "name": row["name"],
        "data": json.loads(row["data"]),
        "image_path": row["image_path"],
    }


def _character(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "owner": row["owner"],
        "name": row["name"],
        **json.loads(row["data"]),
        "created_at": row["created_at"],
    }


_REVISION_COUNT = "(SELECT COUNT(*) FROM lore_revisions r WHERE r.lore_id = lore.id) AS revisions"


def _lore(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "category": row["category"],
        "body": row["body"],
        "entity_id": row["entity_id"],
        "source": row["source"],
        "discovered": bool(row["discovered"]),
        "tags": json.loads(row["tags"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "revisions": row["revisions"] if "revisions" in row.keys() else 0,
    }


def _edit(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "action": row["action"],
        "target": row["target"],
        "label": row["label"],
        "before": json.loads(row["before"]),
        "after": json.loads(row["after"]),
        "saved_at": row["saved_at"],
    }


class WorldRegistry:
    """Finds the worlds on disk."""

    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def create(self, name_hint: str = "world") -> tuple[str, WorldStore]:
        world_id = f"{slugify(name_hint)[:24]}-{uuid.uuid4().hex[:8]}"
        return world_id, self.open(world_id)

    def path_for(self, world_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9-]{1,64}", world_id):
            raise KeyError(world_id)
        return self.root / world_id / "world.db"

    def exists(self, world_id: str) -> bool:
        try:
            return self.path_for(world_id).exists()
        except KeyError:
            return False

    def open(self, world_id: str) -> WorldStore:
        """The world's store. Its rulebook (free rein worlds) becomes the active one, so
        every number the game works out while serving this world follows its curves."""
        from app.rules import rulebook

        store = WorldStore(self.path_for(world_id))
        rulebook.activate(store.get_world_meta("rulebook"))
        return store

    def delete(self, world_id: str) -> None:
        shutil.rmtree(self.path_for(world_id).parent)

    def list(self) -> list[dict[str, Any]]:
        worlds = []
        for db_path in sorted(self.root.glob("*/world.db")):
            store = WorldStore(db_path)
            overview = store.get_meta("overview") or {}
            worlds.append(
                {
                    "id": db_path.parent.name,
                    "name": (overview.get("name") or store.get_meta("name_hint") or db_path.parent.name)
                    + (" (rebuilt)" if overview.get("name") and store.get_meta("rebuilt_from") else ""),
                    "tagline": overview.get("tagline", ""),
                    "status": store.get_meta("status", "generating"),
                    "created_at": store.get_meta("created_at"),
                }
            )
        worlds.sort(key=lambda w: w["created_at"] or 0, reverse=True)
        return worlds
