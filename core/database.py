import sqlite3
from pathlib import Path
import time
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]

DATABASES = {
    "mastodon": ROOT / "data" / "mastodon.db",
    "lemmy": ROOT / "data" / "lemmy.db",
    "telegram": ROOT / "data" / "telegram.db",
}

def get_connection(platform):
    if platform not in DATABASES:
        raise ValueError(f"Unknown platform: {platform}")

    db_path = DATABASES[platform]

    connection = sqlite3.connect(db_path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 30000")

    return connection

@contextmanager
def database_session(platform):
    connection = get_connection(platform)
    try:
        with connection:
            yield connection
    finally:
        connection.close()

SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_articles (
    canonical_url TEXT PRIMARY KEY,
    normalized_title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('posted', 'expired')),
    processed_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_processed_normalized_title
ON processed_articles(normalized_title);

CREATE TABLE IF NOT EXISTS publication_attempts (
    canonical_url TEXT PRIMARY KEY,
    normalized_title TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending', 'posted', 'uncertain')),
    run_id TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    article_title TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS bot_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def initialize_database(platform):
    with database_session(platform) as connection:
        connection.executescript(SCHEMA)

def article_exists(platform, canonical_url):
    with database_session(platform) as connection:
        result = connection.execute(
            """
            SELECT 1
            FROM processed_articles
            WHERE canonical_url = ?

            UNION ALL

            SELECT 1
            FROM publication_attempts
            WHERE canonical_url = ?
            LIMIT 1
            """,
            (canonical_url, canonical_url)
        ).fetchone()

    return result is not None


def record_article(platform, canonical_url, normalized_title="", status="posted"):
    if status not in ("posted", "expired"):
        raise ValueError(f"Invalid article status: {status}")

    with database_session(platform) as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO processed_articles
            (canonical_url, normalized_title, status, processed_at)
            VALUES (?, ?, ?, ?)
            """,
            (canonical_url, normalized_title, status, int(time.time()))
        )


def create_publication_attempt(
    platform,
    canonical_url,
    normalized_title,
    source,
    run_id,
    article_title=""
):
    now = int(time.time())

    with database_session(platform) as connection:
        cursor = connection.execute(
            """
            INSERT INTO publication_attempts (
                canonical_url,
                normalized_title,
                source,
                status,
                run_id,
                created_at,
                updated_at,
                article_title
            )
            SELECT ?, ?, ?, 'pending', ?, ?, ?, ?
            WHERE NOT EXISTS (
                SELECT 1
                FROM processed_articles
                WHERE canonical_url = ?
            )
            ON CONFLICT(canonical_url) DO NOTHING
            """,
            (
                canonical_url,
                normalized_title,
                source,
                run_id,
                now,
                now,
                article_title,
                canonical_url
            )
        )

    return cursor.rowcount == 1

def update_publication_attempt(platform, canonical_url, run_id, status):
    if status not in ("posted", "uncertain"):
        raise ValueError(f"Invalid publication status: {status}")

    with database_session(platform) as connection:
        cursor = connection.execute(
            """
            UPDATE publication_attempts
            SET status = ?, updated_at = ?
            WHERE canonical_url = ?
              AND run_id = ?
              AND status = 'pending'
            """,
            (status, int(time.time()), canonical_url, run_id)
        )

        if cursor.rowcount != 1:
            raise ValueError(
                f"No matching pending publication attempt for: {canonical_url}"
            )


def complete_publication(platform, canonical_url, normalized_title, run_id):
    now = int(time.time())

    with database_session(platform) as connection:
        connection.execute("BEGIN IMMEDIATE")

        cursor = connection.execute(
            """
            UPDATE publication_attempts
            SET status = 'posted', updated_at = ?
            WHERE canonical_url = ?
              AND run_id = ?
              AND status = 'pending'
            """,
            (now, canonical_url, run_id)
        )

        if cursor.rowcount != 1:
            raise ValueError(
                f"No matching pending publication attempt for: {canonical_url}"
            )

        connection.execute(
            """
            INSERT INTO processed_articles (
                canonical_url, normalized_title, status, processed_at
            )
            VALUES (?, ?, 'posted', ?)
            ON CONFLICT(canonical_url) DO UPDATE SET
                normalized_title = excluded.normalized_title,
                status = 'posted',
                processed_at = excluded.processed_at
            """,
            (canonical_url, normalized_title, now)
        )

def get_pending_articles(platform, run_id):
    with database_session(platform) as connection:
        rows = connection.execute(
            """
            SELECT canonical_url, normalized_title, source, article_title
            FROM publication_attempts
            WHERE run_id = ?
              AND status = 'pending'
            ORDER BY created_at ASC
            """,
            (run_id,)
        ).fetchall()

    return [dict(row) for row in rows]

def release_publication_attempt(platform, canonical_url, run_id):
    with database_session(platform) as connection:
        cursor = connection.execute(
            """
            DELETE FROM publication_attempts
            WHERE canonical_url = ?
              AND run_id = ?
              AND status = 'pending'
            """,
            (canonical_url, run_id)
        )

    return cursor.rowcount == 1


def get_state(platform, key, default=None):
    with database_session(platform) as connection:
        result = connection.execute(
            "SELECT value FROM bot_state WHERE key = ?",
            (key,)
        ).fetchone()

    return result["value"] if result else default


def set_state(platform, key, value):
    with database_session(platform) as connection:
        connection.execute(
            """
            INSERT INTO bot_state (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value
            """,
            (key, str(value))
        )
