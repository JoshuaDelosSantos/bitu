import html
import logging
import re
import sqlite3
from contextlib import closing

import config

log = logging.getLogger("bitu")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    chat_id    INTEGER PRIMARY KEY,
    username   TEXT,
    tz         TEXT,
    active     INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER NOT NULL REFERENCES users(chat_id),
    role       TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content    TEXT NOT NULL,
    tokens     INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);
CREATE TABLE IF NOT EXISTS subscriptions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER NOT NULL REFERENCES users(chat_id),
    topic      TEXT NOT NULL,
    schedule   TEXT NOT NULL,
    max_items  INTEGER,
    enabled    INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS deliveries (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    subscription_id INTEGER REFERENCES subscriptions(id),
    chat_id         INTEGER NOT NULL REFERENCES users(chat_id),
    topic           TEXT NOT NULL,
    text            TEXT,
    tokens_in       INTEGER,
    tokens_out      INTEGER,
    searches        INTEGER,
    cost_usd        REAL,
    error           TEXT,
    sent_at         TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_deliveries_chat ON deliveries(chat_id, sent_at);
CREATE TABLE IF NOT EXISTS logs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    chat_id    INTEGER NOT NULL,
    username   TEXT,
    event      TEXT NOT NULL,
    query      TEXT,
    topic      TEXT,
    output     TEXT,
    tokens_in  INTEGER,
    tokens_out INTEGER,
    searches   INTEGER,
    cost_usd   REAL,
    error      TEXT,
    duration_s REAL
);
CREATE INDEX IF NOT EXISTS idx_logs_created ON logs(created_at);
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init() -> None:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect()) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        # Databases created before cost tracking lack this column
        columns = [row[1] for row in conn.execute("PRAGMA table_info(deliveries)")]
        if "cost_usd" not in columns:
            conn.execute("ALTER TABLE deliveries ADD COLUMN cost_usd REAL")


def upsert_user(chat_id: int, username: str | None) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO users (chat_id, username) VALUES (?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET username = excluded.username",
            (chat_id, username),
        )


def save_message(chat_id: int, role: str, content: str, tokens: int | None) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO messages (chat_id, role, content, tokens) VALUES (?, ?, ?, ?)",
            (chat_id, role, content, tokens),
        )


LOG_EVENTS = ("ok", "error", "other", "rate_limited", "blocked", "command")


def log_event(
    chat_id: int,
    username: str | None,
    event: str,
    query: str | None,
    *,
    topic: str | None = None,
    output: str | None = None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    searches: int | None = None,
    cost_usd: float | None = None,
    error: str | None = None,
    duration_s: float | None = None,
) -> None:
    """One row per request, whatever the outcome. Never raises: logging must not break replies."""
    assert event in LOG_EVENTS, event
    try:
        with closing(_connect()) as conn, conn:
            conn.execute(
                "INSERT INTO logs (chat_id, username, event, query, topic, output, tokens_in, "
                "tokens_out, searches, cost_usd, error, duration_s) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    chat_id, username, event,
                    query[: config.LOG_QUERY_MAX_CHARS] if query else query,
                    topic, output, tokens_in, tokens_out, searches, cost_usd, error, duration_s,
                ),
            )
    except Exception:
        log.exception("failed to write log row")


def purge_logs(days: int) -> int:
    """Delete log rows older than `days`. Returns the number deleted."""
    with closing(_connect()) as conn, conn:
        cursor = conn.execute(
            "DELETE FROM logs WHERE created_at < datetime('now', ?)", (f"-{days} days",)
        )
        return cursor.rowcount


def query_logs(since_utc: str) -> list[dict]:
    """Rows at or after since_utc ('YYYY-MM-DD HH:MM:SS', UTC), oldest first."""
    with closing(_connect()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM logs WHERE created_at >= ? ORDER BY id", (since_utc,)
        ).fetchall()
    return [dict(row) for row in rows]


def recent_messages(chat_id: int, limit: int) -> list[dict]:
    if limit <= 0:
        return []
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT role, content FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
            (chat_id, limit),
        ).fetchall()
    return [{"role": role, "content": content} for role, content in reversed(rows)]


def log_delivery(
    chat_id: int,
    topic: str,
    text: str | None,
    tokens_in: int | None,
    tokens_out: int | None,
    searches: int | None,
    cost_usd: float | None = None,
    error: str | None = None,
    subscription_id: int | None = None,
) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO deliveries (subscription_id, chat_id, topic, text, tokens_in, "
            "tokens_out, searches, cost_usd, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (subscription_id, chat_id, topic, text, tokens_in, tokens_out, searches, cost_usd, error),
        )


def recent_headlines(chat_id: int, topic: str) -> list[str]:
    """Bold headlines from recent successful digests on the same topic, newest first."""
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT text FROM deliveries WHERE chat_id = ? AND LOWER(topic) = LOWER(?) "
            "AND error IS NULL AND text IS NOT NULL "
            "AND sent_at > datetime('now', ?) ORDER BY id DESC",
            (chat_id, topic, f"-{config.RECENT_HEADLINES_DAYS} days"),
        ).fetchall()
    seen: list[str] = []
    for (text,) in rows:
        for headline in re.findall(r"<b>(.*?)</b>", text, flags=re.DOTALL):
            headline = html.unescape(headline).strip()
            if headline and headline not in seen:
                seen.append(headline)
    return seen[: config.RECENT_HEADLINES_MAX]


def deliveries_last_hour(chat_id: int) -> int:
    with closing(_connect()) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM deliveries WHERE chat_id = ? "
            "AND sent_at > datetime('now', '-1 hour')",
            (chat_id,),
        ).fetchone()[0]


def get_user(chat_id: int) -> dict | None:
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT username, tz, active FROM users WHERE chat_id = ?", (chat_id,)
        ).fetchone()
    return {"username": row[0], "tz": row[1], "active": bool(row[2])} if row else None


def list_subscriptions(chat_id: int) -> list[dict]:
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT topic, schedule, max_items, enabled FROM subscriptions "
            "WHERE chat_id = ? ORDER BY id",
            (chat_id,),
        ).fetchall()
    return [
        {"topic": t, "schedule": s, "max_items": m, "enabled": bool(e)} for t, s, m, e in rows
    ]


def usage_last_30_days(chat_id: int) -> dict:
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(tokens_in), 0), COALESCE(SUM(tokens_out), 0), "
            "COALESCE(SUM(searches), 0), COALESCE(SUM(cost_usd), 0) FROM deliveries "
            "WHERE chat_id = ? AND error IS NULL AND sent_at > datetime('now', '-30 days')",
            (chat_id,),
        ).fetchone()
    return {
        "digests": row[0],
        "tokens_in": row[1],
        "tokens_out": row[2],
        "searches": row[3],
        "cost_usd": row[4],
    }
