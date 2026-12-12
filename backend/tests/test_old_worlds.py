"""An older world's database still opens: tables get the columns added since, and a world
that can't be opened is skipped rather than stopping the server."""

import sqlite3

from app.storage.world_store import WorldStore


def test_old_events_table_gets_new_columns(tmp_path):
    path = tmp_path / "w" / "world.db"
    path.parent.mkdir()
    db = sqlite3.connect(path)
    db.executescript(
        "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
        "CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, turn INTEGER NOT NULL, kind TEXT NOT NULL,"
        " payload TEXT NOT NULL, created_at REAL NOT NULL);"
        "INSERT INTO events(turn, kind, payload, created_at) VALUES(1, 'old', '{}', 0);"
        "CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, turn INTEGER NOT NULL, kind TEXT NOT NULL,"
        " text TEXT NOT NULL, data TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL);"
    )
    db.commit()
    db.close()
    store = WorldStore(path)
    store.log_event("new", {"a": 1}, scope="world", text="Something happened")
    assert [e["kind"] for e in store.events()] == ["new", "old"]
    assert store.events(scope="world")[0]["text"] == "Something happened"
    store.add_message("dm", "Hello")
    assert store.list_messages()[-1]["text"] == "Hello"


def test_a_world_that_cant_open_is_skipped(tmp_path):
    from app.storage.world_store import WorldRegistry

    good = tmp_path / "good" / "world.db"
    WorldStore(good).set_meta("created_at", 1)
    bad = tmp_path / "bad" / "world.db"
    bad.parent.mkdir()
    bad.write_bytes(b"not a database at all" * 100)
    assert [w["id"] for w in WorldRegistry(tmp_path).list()] == ["good"]
