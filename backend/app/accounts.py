"""Accounts for playing with friends: names, passwords, sessions, invites and who is online.

Everything lives in ``data/accounts.db``, apart from the worlds. One account is the
**host** (the person whose PC runs the server); everyone else is a **player** who joined
with an invite code for a world. A request from this PC itself is the host without a
password, so solo play needs no login at all.

Passwords are hashed with scrypt from the standard library (no extra install on Windows).
Session tokens are random; only their SHA-256 is stored.
"""

from __future__ import annotations

import hashlib
import os
import hmac
import re
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

ONLINE_WINDOW_S = 120  # seen this recently = online
SESSION_DAYS = 30
TOUCH_EVERY_S = 20  # don't write last_seen on every request
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _'\-]{1,23}$")
MIN_PASSWORD = 6
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I
DEFAULT_HOST_NAME = "Host"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    pw_hash    TEXT,
    role       TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_seen  REAL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS invites (
    code       TEXT PRIMARY KEY,
    world_id   TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    used_by    TEXT,
    used_at    REAL
);
CREATE TABLE IF NOT EXISTS members (
    account_id TEXT NOT NULL,
    world_id   TEXT NOT NULL,
    joined_at  REAL NOT NULL,
    PRIMARY KEY (account_id, world_id)
);
"""


class AccountError(ValueError):
    """Something the person asked for can't be done; the message says why."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = 2**14, 8, 1
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        _, n, r, p, salt, digest = stored.split("$")
        got = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), digest)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def clean_name(name: str) -> str:
    name = " ".join(name.split())
    if not NAME_RE.match(name):
        raise AccountError("Names are 2 to 24 letters, numbers, spaces, - _ or '")
    return name


def _check_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"Use a password of at least {MIN_PASSWORD} characters")


def public(row: sqlite3.Row | dict[str, Any] | None, now: float | None = None) -> dict[str, Any] | None:
    if row is None:
        return None
    now = now or time.time()
    seen = row["last_seen"]
    return {
        "id": row["id"],
        "name": row["name"],
        "role": row["role"],
        "has_password": bool(row["pw_hash"]),
        "online": bool(seen and now - seen < ONLINE_WINDOW_S),
        "last_seen": seen,
    }


class AccountStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._touched: dict[str, float] = {}
        with self._conn() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        if os.environ.get("TTRPG_SQLITE_SYNC"):
            db.execute(f"PRAGMA synchronous={os.environ['TTRPG_SQLITE_SYNC']}")
        try:
            yield db
            db.commit()
        finally:
            db.close()

    # ---- accounts -------------------------------------------------------------

    def get(self, account_id: str) -> dict[str, Any] | None:
        with self._conn() as db:
            return public(db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone())

    def by_name(self, name: str) -> sqlite3.Row | None:
        with self._conn() as db:
            return db.execute("SELECT * FROM accounts WHERE name=?", (" ".join(name.split()),)).fetchone()

    def host(self) -> dict[str, Any]:
        """The host account, made the first time it's needed."""
        with self._lock, self._conn() as db:
            row = db.execute("SELECT * FROM accounts WHERE role='host' ORDER BY created_at LIMIT 1").fetchone()
            if row is None:
                name = DEFAULT_HOST_NAME
                while db.execute("SELECT 1 FROM accounts WHERE name=?", (name,)).fetchone():
                    name = f"{DEFAULT_HOST_NAME} {secrets.randbelow(900) + 100}"
                account_id = uuid.uuid4().hex[:12]
                db.execute(
                    "INSERT INTO accounts(id, name, pw_hash, role, created_at) VALUES(?, ?, NULL, 'host', ?)",
                    (account_id, name, time.time()),
                )
                row = db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
            return public(row)  # type: ignore[return-value]

    def create(self, name: str, password: str, role: str = "player") -> dict[str, Any]:
        name = clean_name(name)
        _check_new_password(password)
        with self._lock, self._conn() as db:
            if db.execute("SELECT 1 FROM accounts WHERE name=?", (name,)).fetchone():
                raise AccountError("That name is taken. Pick another, or log in if it's yours.")
            account_id = uuid.uuid4().hex[:12]
            db.execute(
                "INSERT INTO accounts(id, name, pw_hash, role, created_at) VALUES(?, ?, ?, ?, ?)",
                (account_id, name, hash_password(password), role, time.time()),
            )
        return self.get(account_id)  # type: ignore[return-value]

    def authenticate(self, name: str, password: str) -> dict[str, Any]:
        row = self.by_name(name)
        if row is None or not check_password(password, row["pw_hash"]):
            raise AccountError("Wrong name or password", 401)
        return public(row)  # type: ignore[return-value]

    def update(
        self, account_id: str, name: str | None = None, password: str | None = None,
        current_password: str | None = None,
    ) -> dict[str, Any]:
        with self._conn() as db:
            row = db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        if row is None:
            raise AccountError("No such account", 404)
        if password is not None:
            if row["pw_hash"] and not check_password(current_password or "", row["pw_hash"]):
                raise AccountError("Your current password is wrong", 403)
            _check_new_password(password)
        with self._lock, self._conn() as db:
            if name is not None:
                name = clean_name(name)
                clash = db.execute("SELECT id FROM accounts WHERE name=? AND id<>?", (name, account_id)).fetchone()
                if clash:
                    raise AccountError("That name is taken")
                db.execute("UPDATE accounts SET name=? WHERE id=?", (name, account_id))
            if password is not None:
                db.execute("UPDATE accounts SET pw_hash=? WHERE id=?", (hash_password(password), account_id))
                # A new password signs out every other device.
                db.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))
        return self.get(account_id)  # type: ignore[return-value]

    def names(self, ids: list[str]) -> dict[str, str]:
        ids = [i for i in set(ids) if i]
        if not ids:
            return {}
        with self._conn() as db:
            rows = db.execute(
                f"SELECT id, name FROM accounts WHERE id IN ({','.join('?' * len(ids))})", ids
            ).fetchall()
        return {r["id"]: r["name"] for r in rows}

    # ---- sessions ---------------------------------------------------------------

    def start_session(self, account_id: str) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._conn() as db:
            db.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            db.execute(
                "INSERT INTO sessions(token_hash, account_id, created_at, expires_at) VALUES(?, ?, ?, ?)",
                (_token_hash(token), account_id, now, now + SESSION_DAYS * 86400),
            )
        self.touch(account_id, force=True)
        return token

    def end_session(self, token: str) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))

    def from_token(self, token: str | None) -> dict[str, Any] | None:
        if not token:
            return None
        with self._conn() as db:
            row = db.execute(
                """SELECT a.* FROM sessions s JOIN accounts a ON a.id = s.account_id
                   WHERE s.token_hash=? AND s.expires_at > ?""",
                (_token_hash(token), time.time()),
            ).fetchone()
        return public(row)

    def touch(self, account_id: str, force: bool = False) -> None:
        now = time.time()
        if not force and now - self._touched.get(account_id, 0) < TOUCH_EVERY_S:
            return
        self._touched[account_id] = now
        with self._conn() as db:
            db.execute("UPDATE accounts SET last_seen=? WHERE id=?", (now, account_id))

    def sign_off(self, account_id: str) -> None:
        """Logging out shows you offline straight away and frees your place."""
        self._touched.pop(account_id, None)
        with self._conn() as db:
            db.execute("UPDATE accounts SET last_seen=NULL WHERE id=?", (account_id,))

    def send_home(self, account_id: str) -> None:
        """The host sends a player home: every session ends and they show offline. They
        can log in again (to keep them out, remove them from the world)."""
        with self._conn() as db:
            db.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))
        self.sign_off(account_id)

    def online(self, extra: set[str] | None = None) -> list[dict[str, Any]]:
        """Accounts seen in the last two minutes, plus any with a live connection open."""
        now = time.time()
        extra = extra or set()
        with self._conn() as db:
            rows = db.execute("SELECT * FROM accounts").fetchall()
        return [
            a for a in (public(r, now) for r in rows)
            if a and (a["online"] or a["id"] in extra)
        ]

    # ---- worlds: members and invites ---------------------------------------------

    def is_member(self, account_id: str, world_id: str) -> bool:
        with self._conn() as db:
            return bool(
                db.execute(
                    "SELECT 1 FROM members WHERE account_id=? AND world_id=?", (account_id, world_id)
                ).fetchone()
            )

    def worlds_of(self, account_id: str) -> set[str]:
        with self._conn() as db:
            rows = db.execute("SELECT world_id FROM members WHERE account_id=?", (account_id,)).fetchall()
        return {r["world_id"] for r in rows}

    def add_member(self, account_id: str, world_id: str) -> None:
        with self._conn() as db:
            db.execute(
                "INSERT OR IGNORE INTO members(account_id, world_id, joined_at) VALUES(?, ?, ?)",
                (account_id, world_id, time.time()),
            )

    def remove_member(self, account_id: str, world_id: str) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM members WHERE account_id=? AND world_id=?", (account_id, world_id))

    def members(self, world_id: str) -> list[dict[str, Any]]:
        now = time.time()
        with self._conn() as db:
            rows = db.execute(
                """SELECT a.*, m.joined_at FROM members m JOIN accounts a ON a.id = m.account_id
                   WHERE m.world_id=? ORDER BY m.joined_at""",
                (world_id,),
            ).fetchall()
        return [{**public(r, now), "joined_at": r["joined_at"]} for r in rows]  # type: ignore[dict-item]

    def forget_world(self, world_id: str) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM members WHERE world_id=?", (world_id,))
            db.execute("DELETE FROM invites WHERE world_id=?", (world_id,))

    def make_invite(self, world_id: str, created_by: str, days: int = 7) -> dict[str, Any]:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        now = time.time()
        with self._conn() as db:
            db.execute(
                "INSERT INTO invites(code, world_id, created_by, created_at, expires_at) VALUES(?, ?, ?, ?, ?)",
                (code, world_id, created_by, now, now + days * 86400),
            )
        return self._invite(code)  # type: ignore[return-value]

    def _invite(self, code: str) -> dict[str, Any] | None:
        with self._conn() as db:
            row = db.execute("SELECT * FROM invites WHERE code=?", (code,)).fetchone()
        return dict(row) if row else None

    def invites(self, world_id: str) -> list[dict[str, Any]]:
        with self._conn() as db:
            rows = db.execute(
                "SELECT * FROM invites WHERE world_id=? ORDER BY created_at DESC", (world_id,)
            ).fetchall()
        used = self.names([r["used_by"] for r in rows])
        now = time.time()
        return [
            {**dict(r), "used_by_name": used.get(r["used_by"] or ""), "expired": r["expires_at"] < now}
            for r in rows
        ]

    def revoke_invite(self, world_id: str, code: str) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM invites WHERE code=? AND world_id=? AND used_by IS NULL", (code, world_id))

    def peek_invite(self, code: str) -> dict[str, Any]:
        """A code that can still be used, or an error saying why not."""
        invite = self._invite(normalise_code(code))
        if invite is None:
            raise AccountError("That invite code doesn't exist. Check it with the host.", 404)
        if invite["used_by"]:
            raise AccountError("That invite code has already been used. Ask the host for a new one.", 410)
        if invite["expires_at"] < time.time():
            raise AccountError("That invite code has expired. Ask the host for a new one.", 410)
        return invite

    def redeem(self, code: str, account_id: str) -> str:
        """Use up an invite: the account becomes a member of its world. Returns the world id."""
        invite = self.peek_invite(code)
        with self._lock, self._conn() as db:
            done = db.execute(
                "UPDATE invites SET used_by=?, used_at=? WHERE code=? AND used_by IS NULL",
                (account_id, time.time(), invite["code"]),
            )
            if done.rowcount != 1:
                raise AccountError("That invite code has already been used.", 410)
        self.add_member(account_id, invite["world_id"])
        return invite["world_id"]


def normalise_code(code: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", code).upper()
