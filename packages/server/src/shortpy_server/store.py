"""SQLite storage for links and API tokens."""

import hashlib
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone

# No 0/O or 1/l/I, so slugs survive being read aloud or copied by hand.
ALPHABET = "23456789abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ"
SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
    slug TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    created_at TEXT NOT NULL,
    clicks INTEGER NOT NULL DEFAULT 0,
    last_clicked_at TEXT
);
CREATE TABLE IF NOT EXISTS tokens (
    name TEXT PRIMARY KEY,
    hash TEXT NOT NULL UNIQUE,
    scope TEXT NOT NULL CHECK (scope IN ('read', 'write')),
    created_at TEXT NOT NULL
);
"""


class Conflict(Exception):
    """The slug or token name is already in use."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash(token: str) -> str:
    # Tokens are long and random, so a plain SHA-256 is enough.
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, path: str) -> None:
        self.path = path
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def create_link(self, url: str, slug: str | None = None) -> dict:
        for _ in range(1 if slug else 10):
            candidate = slug or "".join(secrets.choice(ALPHABET) for _ in range(6))
            try:
                with self._connect() as db:
                    db.execute(
                        "INSERT INTO links (slug, url, created_at) VALUES (?, ?, ?)",
                        (candidate, url, _now()),
                    )
            except sqlite3.IntegrityError:
                continue
            link = self.get_link(candidate)
            assert link is not None
            return link
        raise Conflict(slug or "could not find a free slug")

    def put_link(self, slug: str, url: str) -> dict:
        """Create the link, or point an existing one at a new URL."""
        with self._connect() as db:
            row = db.execute(
                "INSERT INTO links (slug, url, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT (slug) DO UPDATE SET url = excluded.url RETURNING *",
                (slug, url, _now()),
            ).fetchone()
        return dict(row)

    def get_link(self, slug: str) -> dict | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM links WHERE slug = ?", (slug,)).fetchone()
        return dict(row) if row else None

    def list_links(self, limit: int, offset: int) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM links ORDER BY created_at DESC, slug LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_link(self, slug: str) -> bool:
        with self._connect() as db:
            return db.execute("DELETE FROM links WHERE slug = ?", (slug,)).rowcount > 0

    def record_click(self, slug: str) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE links SET clicks = clicks + 1, last_clicked_at = ? WHERE slug = ?",
                (_now(), slug),
            )

    def create_token(self, name: str, scope: str) -> str:
        """Return a new token. Only its hash is stored."""
        token = "sp_" + secrets.token_urlsafe(32)
        try:
            with self._connect() as db:
                db.execute(
                    "INSERT INTO tokens (name, hash, scope, created_at) VALUES (?, ?, ?, ?)",
                    (name, _hash(token), scope, _now()),
                )
        except sqlite3.IntegrityError as exc:
            raise Conflict(name) from exc
        return token

    def token_scope(self, token: str) -> str | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT scope FROM tokens WHERE hash = ?", (_hash(token),)
            ).fetchone()
        return row["scope"] if row else None

    def list_tokens(self) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT name, scope, created_at FROM tokens ORDER BY name"
            ).fetchall()
        return [dict(row) for row in rows]

    def revoke_token(self, name: str) -> bool:
        with self._connect() as db:
            return db.execute("DELETE FROM tokens WHERE name = ?", (name,)).rowcount > 0
