"""SQLite storage for links and API tokens."""

import hashlib
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from .billing import SubscriptionEvent
from .brands import BRANDS, brand_key
from .plans import FREE, PRO, Plan

# No 0/O or 1/l/I, so slugs survive being read aloud or copied by hand.
ALPHABET = "23456789abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ"
SESSION_DAYS = 30
EMAIL_LINK_MINUTES = 15
MAX_EMAIL_LINKS = 3

# Applied in order. The database's user_version records how many have run,
# so never edit a released entry: add a new one.
MIGRATIONS: list[list[str]] = [
    [
        """CREATE TABLE IF NOT EXISTS links (
            slug TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            created_at TEXT NOT NULL,
            clicks INTEGER NOT NULL DEFAULT 0,
            last_clicked_at TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS tokens (
            name TEXT PRIMARY KEY,
            hash TEXT NOT NULL UNIQUE,
            scope TEXT NOT NULL CHECK (scope IN ('read', 'write')),
            created_at TEXT NOT NULL
        )""",
    ],
    # The links file that manages a link, if any.
    ["ALTER TABLE links ADD COLUMN source TEXT"],
    # Abuse protection.
    [
        "ALTER TABLE links ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0",
        """CREATE TABLE blocked_domains (
            domain TEXT NOT NULL,
            source TEXT NOT NULL,
            PRIMARY KEY (domain, source)
        )""",
    ],
    # Hosted accounts. A NULL account_id means the server's operator.
    [
        """CREATE TABLE accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            github_id INTEGER NOT NULL UNIQUE,
            login TEXT NOT NULL,
            created_at TEXT NOT NULL,
            suspended INTEGER NOT NULL DEFAULT 0
        )""",
        """CREATE TABLE sessions (
            hash TEXT PRIMARY KEY,
            account_id INTEGER NOT NULL,
            expires_at TEXT NOT NULL
        )""",
        """CREATE TABLE subscriptions (
            id TEXT PRIMARY KEY,
            account_id INTEGER NOT NULL,
            paid INTEGER NOT NULL,
            occurred_at TEXT NOT NULL
        )""",
        "CREATE INDEX subscriptions_account ON subscriptions (account_id)",
        "ALTER TABLE links ADD COLUMN account_id INTEGER",
        "CREATE INDEX links_account ON links (account_id, created_at)",
        # Rebuilt so that names only have to be unique within an account.
        "ALTER TABLE tokens RENAME TO old_tokens",
        """CREATE TABLE tokens (
            hash TEXT PRIMARY KEY,
            account_id INTEGER,
            name TEXT NOT NULL,
            scope TEXT NOT NULL CHECK (scope IN ('read', 'write')),
            created_at TEXT NOT NULL
        )""",
        "INSERT INTO tokens SELECT hash, NULL, name, scope, created_at FROM old_tokens",
        "DROP TABLE old_tokens",
        "CREATE UNIQUE INDEX tokens_name ON tokens (ifnull(account_id, 0), name)",
    ],
    # Exceptions to imported blocklists.
    ["CREATE TABLE allowed_domains (domain TEXT PRIMARY KEY)"],
    # GitHub usernames, in lower case, that may create an account.
    ["CREATE TABLE invites (login TEXT PRIMARY KEY, created_at TEXT NOT NULL)"],
    # Accounts that sign in by email have no GitHub ID, and their login is the address.
    # GitHub usernames can't contain an @, so the two never clash.
    [
        "ALTER TABLE accounts RENAME TO old_accounts",
        """CREATE TABLE accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            github_id INTEGER UNIQUE,
            email TEXT UNIQUE,
            login TEXT NOT NULL,
            created_at TEXT NOT NULL,
            suspended INTEGER NOT NULL DEFAULT 0,
            CHECK ((github_id IS NULL) <> (email IS NULL))
        )""",
        "INSERT INTO accounts (id, github_id, login, created_at, suspended) "
        "SELECT id, github_id, login, created_at, suspended FROM old_accounts",
        # Keep counting from where it was, so a deleted account's ID is never reused.
        "DELETE FROM sqlite_sequence WHERE name = 'accounts'",
        "INSERT INTO sqlite_sequence (name, seq) "
        "SELECT 'accounts', seq FROM sqlite_sequence WHERE name = 'old_accounts'",
        "DROP TABLE old_accounts",
        """CREATE TABLE email_links (
            hash TEXT PRIMARY KEY,
            email TEXT NOT NULL,
            url TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )""",
    ],
    # Changes to the built-in list of brand names. A name with an account belongs to its owner.
    [
        """CREATE TABLE brand_names (
            key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            reserved INTEGER NOT NULL,
            account_id INTEGER
        )"""
    ],
]


class Conflict(Exception):
    """Something else already uses this name, or depends on it."""


class NotAllowed(Exception):
    """This account can't do that. The message says why."""


class QuotaExceeded(NotAllowed):
    """The account's plan doesn't allow any more of these."""


class BrandReserved(NotAllowed):
    """The slug is a brand name that this account doesn't own."""

    def __init__(self, slugs: list[str]) -> None:
        names = ", ".join(f"'{slug}'" for slug in slugs)
        verb = "is" if len(slugs) == 1 else "are"
        super().__init__(f"{names} {verb} reserved for the brand's owner")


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
        with self._connect(write=True) as db:
            done = db.execute("PRAGMA user_version").fetchone()[0]
            for number, statements in enumerate(MIGRATIONS[done:], done + 1):
                for statement in statements:
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {number}")

    @contextmanager
    def _connect(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        """Open a transaction. Use write=True to read and then write atomically."""
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    # Methods that take account_id only see and change that account's data.
    # None is the operator, who has no limits.

    @staticmethod
    def _plan(db: sqlite3.Connection, account_id: int) -> Plan:
        paid = db.execute(
            "SELECT 1 FROM subscriptions WHERE account_id = ? AND paid", (account_id,)
        ).fetchone()
        return PRO if paid else FREE

    def _check_link_quota(
        self, db: sqlite3.Connection, account_id: int | None, adding: int = 1, removing: int = 0
    ) -> None:
        if account_id is None or adding == 0:
            return
        limit = self._plan(db, account_id).max_links
        used = db.execute(
            "SELECT count(*) FROM links WHERE account_id = ?", (account_id,)
        ).fetchone()[0]
        if used - removing + adding > limit:
            raise QuotaExceeded(f"your plan allows {limit} links")

    @staticmethod
    def _check_brands(db: sqlite3.Connection, account_id: int | None, slugs: list[str]) -> None:
        """Check slugs that are about to be created. Links that already exist stay usable."""
        if account_id is None:
            return
        refused = []
        for slug in slugs:
            key = brand_key(slug)
            row = db.execute(
                "SELECT reserved, account_id FROM brand_names WHERE key = ?", (key,)
            ).fetchone()
            if row["reserved"] and row["account_id"] != account_id if row else key in BRANDS:
                refused.append(slug)
        if refused:
            raise BrandReserved(refused)

    def create_link(
        self, url: str, slug: str | None = None, account_id: int | None = None
    ) -> dict:
        for _ in range(1 if slug else 10):
            candidate = slug or "".join(secrets.choice(ALPHABET) for _ in range(6))
            try:
                with self._connect(write=True) as db:
                    self._check_link_quota(db, account_id)
                    self._check_brands(db, account_id, [candidate])
                    db.execute(
                        "INSERT INTO links (slug, url, created_at, account_id) "
                        "VALUES (?, ?, ?, ?)",
                        (candidate, url, _now(), account_id),
                    )
            except sqlite3.IntegrityError:
                continue
            except BrandReserved:
                if slug:
                    raise
                continue
            link = self.get_link(candidate)
            assert link is not None
            return link
        raise Conflict(slug or "could not find a free slug")

    def put_link(self, slug: str, url: str, account_id: int | None = None) -> dict:
        """Create the link, or point an existing one at a new URL."""
        with self._connect(write=True) as db:
            row = db.execute("SELECT account_id FROM links WHERE slug = ?", (slug,)).fetchone()
            if row is None:
                self._check_link_quota(db, account_id)
                self._check_brands(db, account_id, [slug])
            elif row["account_id"] != account_id:
                raise Conflict(slug)
            row = db.execute(
                "INSERT INTO links (slug, url, created_at, account_id) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (slug) DO UPDATE SET url = excluded.url RETURNING *",
                (slug, url, _now(), account_id),
            ).fetchone()
        return dict(row)

    def get_link(self, slug: str) -> dict | None:
        """Look up a link in any account."""
        with self._connect() as db:
            row = db.execute(
                "SELECT links.*, ifnull(accounts.suspended, 0) AS suspended FROM links "
                "LEFT JOIN accounts ON accounts.id = links.account_id WHERE slug = ?",
                (slug,),
            ).fetchone()
        return dict(row) if row else None

    def count_links(self, account_id: int | None) -> int:
        with self._connect() as db:
            return db.execute(
                "SELECT count(*) FROM links WHERE account_id IS ?", (account_id,)
            ).fetchone()[0]

    def list_links(self, limit: int, offset: int, account_id: int | None = None) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM links WHERE account_id IS ? "
                "ORDER BY created_at DESC, slug LIMIT ? OFFSET ?",
                (account_id, limit, offset),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_link(self, slug: str, account_id: int | None = None) -> bool:
        """Disabled links can't be deleted, or their slugs could be used again."""
        with self._connect(write=True) as db:
            row = db.execute(
                "SELECT disabled FROM links WHERE slug = ? AND account_id IS ?", (slug, account_id)
            ).fetchone()
            if row is None:
                return False
            if row["disabled"]:
                raise Conflict(slug)
            db.execute("DELETE FROM links WHERE slug = ?", (slug,))
            return True

    def set_disabled(self, slug: str, disabled: bool) -> bool:
        with self._connect() as db:
            return (
                db.execute(
                    "UPDATE links SET disabled = ? WHERE slug = ?", (disabled, slug)
                ).rowcount
                > 0
            )

    def is_blocked(self, host: str) -> bool:
        """Whether a host, or a domain above it, is blocked.

        The most specific entry wins. For the same domain, an allowed domain
        beats an imported list, and a domain blocked by hand beats both.
        """
        labels = host.split(".")
        names = [".".join(labels[i:]) for i in range(len(labels))]
        marks = ",".join("?" * len(names))
        with self._connect() as db:
            blocked = db.execute(
                f"SELECT domain, source FROM blocked_domains WHERE domain IN ({marks})", names
            ).fetchall()
            if not blocked:
                return False
            allowed = {
                row["domain"]
                for row in db.execute(
                    f"SELECT domain FROM allowed_domains WHERE domain IN ({marks})", names
                )
            }
        manual = {row["domain"] for row in blocked if row["source"] == "manual"}
        listed = {row["domain"] for row in blocked}
        for name in names:
            if name in manual:
                return True
            if name in allowed:
                return False
            if name in listed:
                return True
        return False

    def block_domain(self, domain: str) -> None:
        with self._connect(write=True) as db:
            db.execute("DELETE FROM allowed_domains WHERE domain = ?", (domain,))
            db.execute("INSERT OR IGNORE INTO blocked_domains VALUES (?, 'manual')", (domain,))

    def unblock_domain(self, domain: str) -> bool:
        """Undo block_domain. Imported entries stay, since the next import would restore them."""
        with self._connect() as db:
            return (
                db.execute(
                    "DELETE FROM blocked_domains WHERE domain = ? AND source = 'manual'", (domain,)
                ).rowcount
                > 0
            )

    def allow_domain(self, domain: str) -> None:
        with self._connect(write=True) as db:
            db.execute(
                "DELETE FROM blocked_domains WHERE domain = ? AND source = 'manual'", (domain,)
            )
            db.execute("INSERT OR IGNORE INTO allowed_domains VALUES (?)", (domain,))

    def disallow_domain(self, domain: str) -> bool:
        with self._connect() as db:
            return (
                db.execute("DELETE FROM allowed_domains WHERE domain = ?", (domain,)).rowcount > 0
            )

    def list_allowed(self) -> list[str]:
        with self._connect() as db:
            rows = db.execute("SELECT domain FROM allowed_domains ORDER BY domain").fetchall()
        return [row["domain"] for row in rows]

    def replace_blocklist(self, source: str, domains: set[str]) -> None:
        """Replace everything previously imported from `source`."""
        with self._connect(write=True) as db:
            db.execute("DELETE FROM blocked_domains WHERE source = ?", (source,))
            db.executemany(
                "INSERT INTO blocked_domains VALUES (?, ?)", [(name, source) for name in domains]
            )

    def blocklist_summary(self) -> tuple[list[str], dict[str, int]]:
        """Return domains blocked by hand, and the number from each imported list."""
        with self._connect() as db:
            manual = db.execute(
                "SELECT domain FROM blocked_domains WHERE source = 'manual' ORDER BY domain"
            ).fetchall()
            counts = db.execute(
                "SELECT source, count(*) AS total FROM blocked_domains "
                "WHERE source != 'manual' GROUP BY source ORDER BY source"
            ).fetchall()
        return [row["domain"] for row in manual], {r["source"]: r["total"] for r in counts}

    def sync_links(
        self,
        source: str,
        links: dict[str, str],
        prune: bool = False,
        dry_run: bool = False,
        account_id: int | None = None,
    ) -> dict[str, list[str]]:
        """Make the links managed by `source` match `links`, all or nothing.

        A link this source doesn't manage is a conflict, unless it was made by
        hand and already points at the same URL.
        """
        result: dict[str, list[str]] = {
            key: [] for key in ("created", "updated", "unchanged", "deleted", "orphaned")
        }
        conflicts = []
        with self._connect(write=True) as db:
            for slug, url in links.items():
                row = db.execute("SELECT * FROM links WHERE slug = ?", (slug,)).fetchone()
                if row is None:
                    result["created"].append(slug)
                elif row["account_id"] != account_id:
                    conflicts.append(slug)
                elif row["source"] != source and (row["source"] or row["url"] != url):
                    conflicts.append(slug)
                else:
                    result["unchanged" if row["url"] == url else "updated"].append(slug)
            if conflicts:
                raise Conflict(", ".join(sorted(conflicts)))
            self._check_brands(db, account_id, result["created"])
            managed = db.execute(
                "SELECT slug, disabled FROM links WHERE account_id IS ? AND source = ?",
                (account_id, source),
            ).fetchall()
            for row in managed:
                if row["slug"] not in links:
                    keep = not prune or row["disabled"]
                    result["orphaned" if keep else "deleted"].append(row["slug"])
            self._check_link_quota(
                db, account_id, len(result["created"]), len(result["deleted"])
            )
            if not dry_run:
                db.executemany(
                    "INSERT INTO links (slug, url, created_at, source, account_id) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT (slug) DO UPDATE SET url = excluded.url, source = excluded.source",
                    [(slug, url, _now(), source, account_id) for slug, url in links.items()],
                )
                db.executemany(
                    "DELETE FROM links WHERE slug = ?", [(slug,) for slug in result["deleted"]]
                )
        return {key: sorted(slugs) for key, slugs in result.items()}

    def record_click(self, slug: str) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE links SET clicks = clicks + 1, last_clicked_at = ? WHERE slug = ?",
                (_now(), slug),
            )

    def create_token(self, name: str, scope: str, account_id: int | None = None) -> str:
        """Return a new token. Only its hash is stored."""
        token = "sp_" + secrets.token_urlsafe(32)
        try:
            with self._connect(write=True) as db:
                if account_id is not None:
                    limit = self._plan(db, account_id).max_tokens
                    used = db.execute(
                        "SELECT count(*) FROM tokens WHERE account_id = ?", (account_id,)
                    ).fetchone()[0]
                    if used >= limit:
                        raise QuotaExceeded(f"your plan allows {limit} tokens")
                db.execute(
                    "INSERT INTO tokens (hash, account_id, name, scope, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (_hash(token), account_id, name, scope, _now()),
                )
        except sqlite3.IntegrityError as exc:
            raise Conflict(name) from exc
        return token

    def find_token(self, token: str) -> dict | None:
        """Return the token's scope and account."""
        with self._connect() as db:
            row = db.execute(
                "SELECT scope, account_id, ifnull(suspended, 0) AS suspended FROM tokens "
                "LEFT JOIN accounts ON accounts.id = account_id WHERE hash = ?",
                (_hash(token),),
            ).fetchone()
        return dict(row) if row else None

    def list_tokens(self, account_id: int | None = None) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT name, scope, created_at FROM tokens WHERE account_id IS ? ORDER BY name",
                (account_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def revoke_token(self, name: str, account_id: int | None = None) -> bool:
        with self._connect() as db:
            return (
                db.execute(
                    "DELETE FROM tokens WHERE name = ? AND account_id IS ?", (name, account_id)
                ).rowcount
                > 0
            )

    def sign_in(self, github_id: int, login: str, invite_only: bool = False) -> int | None:
        """Find or create an account. Returns None if it would need an invite."""
        with self._connect(write=True) as db:
            row = db.execute(
                "UPDATE accounts SET login = ? WHERE github_id = ? RETURNING id",
                (login, github_id),
            ).fetchone()
            if row:
                return row["id"]
            # An invite is used once. After that, the account is tied to the GitHub ID,
            # so nobody can get in by taking over an old username.
            invited = db.execute("DELETE FROM invites WHERE login = ?", (login.lower(),)).rowcount
            if invite_only and not invited:
                return None
            return db.execute(
                "INSERT INTO accounts (github_id, login, created_at) VALUES (?, ?, ?) RETURNING id",
                (github_id, login, _now()),
            ).fetchone()["id"]

    def create_email_link(self, email: str, url: str, invite_only: bool) -> str | None:
        """A token to email, or None if this address can't sign in or has enough already."""
        expires = datetime.now(timezone.utc) + timedelta(minutes=EMAIL_LINK_MINUTES)
        token = secrets.token_urlsafe(32)
        with self._connect(write=True) as db:
            db.execute("DELETE FROM email_links WHERE expires_at <= ?", (_now(),))
            known = db.execute(
                "SELECT 1 FROM accounts WHERE email = :email "
                "UNION SELECT 1 FROM invites WHERE login = :email",
                {"email": email},
            ).fetchone()
            if invite_only and not known:
                return None
            waiting = db.execute(
                "SELECT count(*) FROM email_links WHERE email = ?", (email,)
            ).fetchone()[0]
            if waiting >= MAX_EMAIL_LINKS:
                return None
            db.execute(
                "INSERT INTO email_links VALUES (?, ?, ?, ?)",
                (_hash(token), email, url, expires.isoformat(timespec="seconds")),
            )
        return token

    def email_of_link(self, token: str) -> str | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT email FROM email_links WHERE hash = ? AND expires_at > ?",
                (_hash(token), _now()),
            ).fetchone()
        return row["email"] if row else None

    def use_email_link(self, token: str, invite_only: bool) -> tuple[int, str] | None:
        """Sign in with an emailed token. Returns the account and the link to shorten."""
        with self._connect(write=True) as db:
            row = db.execute(
                "DELETE FROM email_links WHERE hash = ? AND expires_at > ? RETURNING email, url",
                (_hash(token), _now()),
            ).fetchone()
            if row is None:
                return None
            email = row["email"]
            account = db.execute("SELECT id FROM accounts WHERE email = ?", (email,)).fetchone()
            invited = db.execute("DELETE FROM invites WHERE login = ?", (email,)).rowcount
            if account is None:
                if invite_only and not invited:
                    return None
                account = db.execute(
                    "INSERT INTO accounts (email, login, created_at) VALUES (?, ?, ?) RETURNING id",
                    (email, email, _now()),
                ).fetchone()
        return account["id"], row["url"]

    def invite(self, login: str) -> None:
        with self._connect() as db:
            db.execute("INSERT OR IGNORE INTO invites VALUES (?, ?)", (login.lower(), _now()))

    def uninvite(self, login: str) -> bool:
        with self._connect() as db:
            return (
                db.execute("DELETE FROM invites WHERE login = ?", (login.lower(),)).rowcount > 0
            )

    def list_invites(self) -> list[str]:
        with self._connect() as db:
            rows = db.execute("SELECT login FROM invites ORDER BY login").fetchall()
        return [row["login"] for row in rows]

    def list_accounts(self) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT login, created_at, suspended, "
                "(SELECT count(*) FROM links WHERE account_id = accounts.id) AS links, "
                "EXISTS (SELECT 1 FROM subscriptions WHERE account_id = accounts.id AND paid) "
                "AS paid FROM accounts ORDER BY id"
            ).fetchall()
        return [dict(row) for row in rows]

    def set_suspended(self, login: str, suspended: bool) -> bool:
        with self._connect() as db:
            return (
                db.execute(
                    "UPDATE accounts SET suspended = ? WHERE lower(login) = lower(?)",
                    (suspended, login),
                ).rowcount
                > 0
            )

    def delete_account(self, account_id: int) -> None:
        with self._connect(write=True) as db:
            if self._plan(db, account_id) is PRO:
                raise Conflict("paid subscription")
            # Disabled links pass to the operator, so their slugs stay blocked.
            db.execute(
                "UPDATE links SET account_id = NULL, source = NULL "
                "WHERE account_id = ? AND disabled",
                (account_id,),
            )
            db.execute(
                "DELETE FROM email_links WHERE email = "
                "(SELECT email FROM accounts WHERE id = ?)",
                (account_id,),
            )
            # Brand names stay reserved, but for nobody in particular.
            db.execute(
                "UPDATE brand_names SET account_id = NULL WHERE account_id = ?", (account_id,)
            )
            for table in ("links", "tokens", "sessions", "subscriptions"):
                db.execute(f"DELETE FROM {table} WHERE account_id = ?", (account_id,))
            db.execute("DELETE FROM accounts WHERE id = ?", (account_id,))

    def set_brand(self, name: str, reserved: bool, login: str | None = None) -> bool:
        """Reserve a name, for one account if given, or let anyone use it.

        Returns False if there isn't exactly one account with that login.
        """
        with self._connect(write=True) as db:
            account_id = None
            if login is not None:
                rows = db.execute(
                    "SELECT id FROM accounts WHERE lower(login) = lower(?)", (login,)
                ).fetchall()
                if len(rows) != 1:
                    return False
                account_id = rows[0]["id"]
            key = brand_key(name)
            db.execute(
                "INSERT OR REPLACE INTO brand_names VALUES (?, ?, ?, ?)",
                (key, BRANDS.get(key, name.lower()), reserved, account_id),
            )
        return True

    def list_brand_changes(self) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT key, name, reserved, login FROM brand_names "
                "LEFT JOIN accounts ON accounts.id = account_id ORDER BY name"
            ).fetchall()
        return [dict(row) for row in rows]

    def list_brands(self) -> list[str]:
        """Every reserved name, whether or not its owner has it."""
        names = dict(BRANDS)
        for row in self.list_brand_changes():
            if row["reserved"]:
                names[row["key"]] = row["name"]
            else:
                names.pop(row["key"], None)
        return sorted(names.values())

    def create_session(self, account_id: int) -> str:
        session = secrets.token_urlsafe(32)
        expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
        with self._connect() as db:
            db.execute("DELETE FROM sessions WHERE expires_at < ?", (_now(),))
            db.execute(
                "INSERT INTO sessions VALUES (?, ?, ?)",
                (_hash(session), account_id, expires.isoformat(timespec="seconds")),
            )
        return session

    def session_account(self, session: str) -> dict | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT accounts.* FROM sessions JOIN accounts ON accounts.id = account_id "
                "WHERE hash = ? AND expires_at > ?",
                (_hash(session), _now()),
            ).fetchone()
        return dict(row) if row else None

    def delete_session(self, session: str) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM sessions WHERE hash = ?", (_hash(session),))

    def plan_of(self, account_id: int) -> Plan:
        with self._connect() as db:
            return self._plan(db, account_id)

    def has_paid_subscription(self, account_id: int) -> bool:
        return self.plan_of(account_id) is PRO

    def record_subscription(self, event: SubscriptionEvent) -> bool:
        """Save a subscription's state. Returns False if no account matches it."""
        with self._connect(write=True) as db:
            row = db.execute(
                "SELECT account_id FROM subscriptions WHERE id = ?", (event.subscription_id,)
            ).fetchone()
            account_id = row["account_id"] if row else event.account_id
            if not db.execute("SELECT 1 FROM accounts WHERE id = ?", (account_id,)).fetchone():
                return False
            # Webhooks can arrive late or twice, so older events never win.
            db.execute(
                "INSERT INTO subscriptions (id, account_id, paid, occurred_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
                "paid = excluded.paid, occurred_at = excluded.occurred_at "
                "WHERE excluded.occurred_at >= subscriptions.occurred_at",
                (event.subscription_id, account_id, event.paid, event.occurred_at),
            )
            return True
