
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[1]

SOURCES = {
    "mastodon": ROOT / "data/source_snapshots/mastodon-production.db",
    "lemmy": ROOT / "data/source_snapshots/lemmy-production.db",
    "telegram": ROOT / "data/source_snapshots/telegram-production.db",
}

BACKUPS = {
    name: ROOT / "data/backups" / f"{name}-original.db"
    for name in SOURCES
}

OUTPUTS = {
    name: ROOT / "data" / f"{name}.db"
    for name in SOURCES
}

SCHEMA = """
CREATE TABLE processed_articles (
    canonical_url TEXT PRIMARY KEY,
    normalized_title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('posted', 'expired')),
    processed_at INTEGER NOT NULL
);

CREATE INDEX idx_processed_normalized_title
ON processed_articles(normalized_title);

CREATE TABLE publication_attempts (
    canonical_url TEXT PRIMARY KEY,
    normalized_title TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending', 'posted', 'uncertain')),
    run_id TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    article_title TEXT NOT NULL DEFAULT ''
);

CREATE TABLE bot_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def timestamp_to_unix(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return int(parsed.timestamp())


def check_integrity(db):
    result = db.execute("PRAGMA integrity_check").fetchone()[0]

    if result != "ok":
        raise RuntimeError(f"SQLite integrity check failed: {result}")


def create_backup(source, destination):
    source_db = sqlite3.connect(
        f"file:{source.resolve()}?mode=ro", uri=True
    )
    backup_db = sqlite3.connect(destination)

    try:
        source_db.backup(backup_db)
        check_integrity(backup_db)
    finally:
        source_db.close()
        backup_db.close()


def migrate_mastodon(source, destination):
    src = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    dst = sqlite3.connect(destination)

    try:
        check_integrity(src)
        dst.executescript(SCHEMA)

        rows = src.execute("""
            SELECT link, posted_at, state
            FROM posted_links
        """).fetchall()

        for link, posted_at, state in rows:
            if state != "posted":
                raise RuntimeError(f"Unexpected Mastodon state: {state}")

            dst.execute("""
                INSERT INTO processed_articles
                (canonical_url, normalized_title, status, processed_at)
                VALUES (?, '', 'posted', ?)
            """, (link, timestamp_to_unix(posted_at)))

        dst.commit()

        expected = len(rows)
        actual = dst.execute(
            "SELECT COUNT(*) FROM processed_articles"
        ).fetchone()[0]

        if actual != expected:
            raise RuntimeError(
                f"Mastodon count mismatch: {expected} != {actual}"
            )

        check_integrity(dst)
        return {"processed_articles": actual}

    finally:
        src.close()
        dst.close()


def migrate_telegram(source, destination):
    src = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    dst = sqlite3.connect(destination)

    try:
        check_integrity(src)
        dst.executescript(SCHEMA)

        rows = src.execute("""
            SELECT link, posted_at, state
            FROM posted_links
        """).fetchall()

        for link, posted_at, state in rows:
            if state != "posted":
                raise RuntimeError(
                    f"Unexpected Telegram state: {state}"
                )

            dst.execute("""
                INSERT INTO processed_articles
                (canonical_url, normalized_title, status, processed_at)
                VALUES (?, '', 'posted', ?)
            """, (link, timestamp_to_unix(posted_at)))

        dst.commit()

        expected = len(rows)
        actual = dst.execute(
            "SELECT COUNT(*) FROM processed_articles"
        ).fetchone()[0]

        if actual != expected:
            raise RuntimeError(
                f"Telegram count mismatch: {expected} != {actual}"
            )

        check_integrity(dst)
        return {"processed_articles": actual}

    finally:
        src.close()
        dst.close()


def migrate_lemmy(source, destination):
    src = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    dst = sqlite3.connect(destination)

    try:
        check_integrity(src)
        dst.executescript(SCHEMA)

        articles = src.execute("""
            SELECT canonical_url, normalized_title, status, processed_at
            FROM processed_articles
        """).fetchall()

        attempts = src.execute("""
            SELECT canonical_url, normalized_title, source, status,
                   run_id, created_at, updated_at, article_title
            FROM publication_attempts
        """).fetchall()

        states = src.execute("""
            SELECT key, value FROM bot_state
        """).fetchall()

        dst.executemany("""
            INSERT INTO processed_articles
            (canonical_url, normalized_title, status, processed_at)
            VALUES (?, ?, ?, ?)
        """, articles)

        dst.executemany("""
            INSERT INTO publication_attempts
            (canonical_url, normalized_title, source, status,
             run_id, created_at, updated_at, article_title)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, attempts)

        dst.executemany("""
            INSERT INTO bot_state (key, value)
            VALUES (?, ?)
        """, states)

        dst.commit()

        expected = {
            "processed_articles": len(articles),
            "publication_attempts": len(attempts),
            "bot_state": len(states),
        }

        actual = {
            table: dst.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
            for table in expected
        }

        if actual != expected:
            raise RuntimeError(
                f"Lemmy count mismatch: expected {expected}, got {actual}"
            )

        check_integrity(dst)
        return actual

    finally:
        src.close()
        dst.close()


def main():
    for name in SOURCES:
        if not SOURCES[name].is_file():
            raise FileNotFoundError(SOURCES[name])

        if BACKUPS[name].exists() or OUTPUTS[name].exists():
            raise FileExistsError(
                f"{name}: backup or output already exists. "
                "Nothing was overwritten."
            )

    for directory in (ROOT / "data/backups", ROOT / "data"):
        directory.mkdir(parents=True, exist_ok=True)

    # Validate all sources before creating migration outputs.
    for source in SOURCES.values():
        db = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
        try:
            check_integrity(db)
        finally:
            db.close()

    created_backups = []

    try:
        for name, source in SOURCES.items():
            create_backup(source, BACKUPS[name])
            created_backups.append(BACKUPS[name])

        results = {}

        for name, source in SOURCES.items():
            fd, temp_name = tempfile.mkstemp(
                prefix=f"{name}-", suffix=".db", dir=ROOT / "data"
            )
            Path(temp_name).unlink()

            try:
                if name == "mastodon":
                    results[name] = migrate_mastodon(
                        source, Path(temp_name)
                    )
                elif name == "lemmy":
                    results[name] = migrate_lemmy(
                        source, Path(temp_name)
                    )
                elif name == "telegram":
                    results[name] = migrate_telegram(
                        source, Path(temp_name)
                    )

                Path(temp_name).replace(OUTPUTS[name])

            except Exception:
                Path(temp_name).unlink(missing_ok=True)
                raise

        print("\n========== MIGRATION SUCCESS ==========")

        for name, counts in results.items():
            print(f"\n{name.upper()}")
            for table, count in counts.items():
                print(f"  {table}: {count} rows")

        print("\nBackups:")
        for path in BACKUPS.values():
            print(f"  {path}")

        print("\nMigrated databases:")
        for path in OUTPUTS.values():
            print(f"  {path}")

    except Exception:
        print("\nMigration failed. Original snapshots remain untouched.")
        print("Any backups already created have been retained.")
        raise


if __name__ == "__main__":
    main()
