"""Reused connections behave like a fresh connection per store call."""
import sqlite3
import threading

import pytest

from app.storage import sqlite_files
from app.storage.world_store import WorldRegistry, WorldStore


def _count(path):
    with sqlite3.connect(path) as db:
        return db.execute("SELECT count(*) FROM t").fetchone()[0]


@pytest.fixture
def db_path(tmp_path):
    p = tmp_path / "x.db"
    sqlite_files.keep_open(p)
    with sqlite_files.session(p, 5) as db:
        db.execute("CREATE TABLE t(k TEXT)")
    return p


def test_a_call_inside_a_call_commits_only_when_the_outer_one_ends(db_path):
    with sqlite_files.session(db_path, 5) as outer:
        outer.execute("INSERT INTO t VALUES('a')")
        with sqlite_files.session(db_path, 5) as inner:
            assert inner is outer
            inner.execute("INSERT INTO t VALUES('b')")
        assert _count(db_path) == 0
    assert _count(db_path) == 2


def test_a_failed_call_leaves_nothing_behind(db_path):
    with pytest.raises(RuntimeError):
        with sqlite_files.session(db_path, 5) as db:
            db.execute("INSERT INTO t VALUES('a')")
            raise RuntimeError
    with sqlite_files.session(db_path, 5) as db:
        db.execute("INSERT INTO t VALUES('b')")
    assert _count(db_path) == 1


def test_each_thread_has_its_own_connection_and_sees_the_others_writes(db_path):
    seen = []

    def other():
        with sqlite_files.session(db_path, 5) as db:
            db.execute("INSERT INTO t VALUES('from thread')")
        with sqlite_files.session(db_path, 5) as db:
            seen.append(db)

    t = threading.Thread(target=other)
    t.start()
    t.join()
    with sqlite_files.session(db_path, 5) as db:
        assert db is not seen[0]
        assert db.execute("SELECT count(*) FROM t").fetchone()[0] == 1


def test_a_deleted_world_lets_go_of_its_files_and_can_be_made_again(tmp_path):
    reg = WorldRegistry(tmp_path / "worlds")
    world_id, store = reg.create("doomed")
    store.set_meta("x", 1)
    reg.delete(world_id)
    assert not reg.exists(world_id)
    again = WorldStore(reg.path_for(world_id))
    assert again.get_meta("x") is None
    assert again.get_meta("schema_version") is not None
