"""Temporary: time SQLite connection churn the way the game does it."""
import os, sqlite3, sys, tempfile, time
from pathlib import Path

base = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.gettempdir()) / "bench"
base.mkdir(parents=True, exist_ok=True)
N = 1500

def run(name, sync, anchor=False):
    p = base / f"{name}.db"
    for f in base.glob(f"{name}.db*"):
        f.unlink()
    a = sqlite3.connect(p)
    a.execute("PRAGMA journal_mode=WAL"); a.execute("CREATE TABLE t(k TEXT PRIMARY KEY, v TEXT)"); a.commit()
    if not anchor:
        a.close()
    t = time.perf_counter()
    for i in range(N):
        db = sqlite3.connect(p, timeout=15)
        if sync:
            db.execute(f"PRAGMA synchronous={sync}")
        db.execute("INSERT OR REPLACE INTO t VALUES(?, ?)", (str(i % 50), "x" * 200))
        db.commit()
        db.close()
    dt = time.perf_counter() - t
    print(f"{name:28s} {dt*1000/N:7.3f} ms/op  ({base})", flush=True)
    if anchor:
        a.close()

run("wal_full_default", None)
run("wal_normal", "NORMAL")
run("wal_off", "OFF")
run("wal_full_anchor", None, anchor=True)
run("wal_normal_anchor", "NORMAL", anchor=True)
