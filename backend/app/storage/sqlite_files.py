"""Opening SQLite files cheaply.

A single fight makes thousands of store calls. Opening a connection for each one means
reading the schema again every time, and when the last connection to a WAL database
closes SQLite also folds the log back into the file, flushes it to disk and deletes the
side files. On Windows that costs milliseconds per call (tens on a slow or virus-scanned
drive), which is most of why the tests took an hour there.

So each thread keeps one connection per file and reuses it (``session``), committing at
the end of each outermost store call as before, and the first open of a file also leaves
an idle "keeper" connection, so the file's tables are made once per process.

Open connections hold the file, and Windows won't delete an open file, so anything that
deletes or replaces a database file calls ``release`` (or ``release_under``) first.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

_lock = threading.Lock()
_keepers: dict[str, sqlite3.Connection] = {}
# (thread id, file) -> [connection, how many store calls on that thread are using it]
_open: dict[tuple[int, str], list] = {}


def _key(path: Path) -> str:
    return str(Path(path).resolve())


def _setup(db: sqlite3.Connection) -> None:
    # In WAL mode NORMAL is still safe from corruption; a power cut may lose the last
    # moments of play, but a crash of the game itself loses nothing.
    db.execute("PRAGMA synchronous=NORMAL")


def keep_open(path: Path) -> bool:
    """Make sure the file has its keeper, in WAL mode. True when this call opened it, so
    the caller knows the file is new to this process (and should set up its tables)."""
    key = _key(path)
    with _lock:
        if key in _keepers:
            return False
        db = sqlite3.connect(key, timeout=15, check_same_thread=False)
        db.execute("PRAGMA journal_mode=WAL")
        _setup(db)
        _keepers[key] = db
        return True


@contextmanager
def session(path: Path, timeout: float) -> Iterator[sqlite3.Connection]:
    """This thread's connection to the file, for one store call. Changes are committed
    when the outermost call on this thread ends, or rolled back if it fails, exactly as
    a fresh connection per call would behave."""
    slot = (threading.get_ident(), _key(path))
    with _lock:
        entry = _open.get(slot)
        if entry is None:
            db = sqlite3.connect(slot[1], timeout=timeout, check_same_thread=False)
            db.row_factory = sqlite3.Row
            _setup(db)
            entry = _open[slot] = [db, 0]
        entry[1] += 1
    db = entry[0]
    try:
        yield db
        if entry[1] == 1:
            db.commit()
    except BaseException:
        if entry[1] == 1:
            db.rollback()
        raise
    finally:
        entry[1] -= 1


def _release(match) -> None:
    with _lock:
        dbs = [_keepers.pop(k) for k in [k for k in _keepers if match(k)]]
        dbs += [_open.pop(s)[0] for s in [s for s in _open if match(s[1])]]
    for db in dbs:
        db.close()


def release(path: Path) -> None:
    """Close every connection to the file, before deleting or replacing it."""
    key = _key(path)
    _release(lambda k: k == key)


def release_under(folder: Path) -> None:
    """Close every connection to files in a folder (and below it)."""
    root = Path(_key(folder))
    _release(lambda k: Path(k).is_relative_to(root))


def release_all() -> None:
    _release(lambda k: True)
