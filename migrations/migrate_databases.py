
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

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
    parsed = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return int(parsed.timestamp())


def check_integrity(db):
    result = db.execute("PRAGMA integrity_check").fetchone()[0]

    if result != "ok":
        raise RuntimeError(
            f"SQLite integrity check failed: {result}"
        )


def create_backup(source, destination):
    source_db = sqlite3.connect(
        f"file:{source.resolve()}?mode=ro",
        uri=True,
    )

    backup_db = sqlite3.connect(destination)

    try:
        source_db.backup(backup_db)
        check_integrity(backup_db)
    finally:
        source_db.close()
        backup_db.close()


def migrate_mastodon(source, destination):
    src = sqlite3.connect(
        f"file:{source.resolve()}?mode=ro",
        uri=True,
    )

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
                    f"Unexpected Mastodon state: {state}"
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
                f"Mastodon count mismatch: {expected} != {actual}"
            )

        check_integrity(dst)

        return {"processed_articles": actual}

    finally:
        src.close()
        dst.close()


def migrate_telegram(source, destination):
    src = sqlite3.connect(
        f"file:{source.resolve()}?mode=ro",
        uri=True,
    )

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
    src = sqlite3.connect(
        f"file:{source.resolve()}?mode=ro",
        uri=True,
    )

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


def validate_sources():
    for name, source in SOURCES.items():
        if not source.is_file():
            raise FileNotFoundError(source)

        db = sqlite3.connect(
            f"file:{source.resolve()}?mode=ro",
            uri=True,
        )

        try:
            check_integrity(db)
        finally:
            db.close()


def create_temporary_file(directory, prefix, suffix=".db"):
    fd, filename = tempfile.mkstemp(
        prefix=prefix,
        suffix=suffix,
        dir=directory,
    )

    os.close(fd)

    return Path(filename)


def create_all_backups():
    created_backups = []

    try:
        for name, source in SOURCES.items():
            temporary_backup = create_temporary_file(
                BACKUPS[name].parent,
                f"{name}-backup-",
            )

            try:
                create_backup(source, temporary_backup)
                temporary_backup.replace(BACKUPS[name])
                created_backups.append(BACKUPS[name])

            except Exception:
                temporary_backup.unlink(missing_ok=True)
                raise

    except Exception:
        print("\nBackup creation failed.")
        print("Any completed backups have been retained.")
        raise

    return created_backups


def migrate_all():
    temporary_outputs = {}
    installed_outputs = []
    results = {}

    try:
        # Build and validate every database before installation.
        for name, source in SOURCES.items():
            temporary_output = create_temporary_file(
                OUTPUTS[name].parent,
                f"{name}-migration-",
            )

            temporary_outputs[name] = temporary_output

            if name == "mastodon":
                results[name] = migrate_mastodon(
                    source,
                    temporary_output,
                )

            elif name == "lemmy":
                results[name] = migrate_lemmy(
                    source,
                    temporary_output,
                )

            elif name == "telegram":
                results[name] = migrate_telegram(
                    source,
                    temporary_output,
                )

        # Install only after all three migrations succeed.
        for name in SOURCES:
            temporary_outputs[name].replace(OUTPUTS[name])
            installed_outputs.append(OUTPUTS[name])

        return results

    except Exception:
        # Roll back outputs installed during this migration.
        for output in reversed(installed_outputs):
            output.unlink(missing_ok=True)

        raise

    finally:
        # Remove any remaining temporary databases.
        for temporary_output in temporary_outputs.values():
            temporary_output.unlink(missing_ok=True)


def main():
    for name in SOURCES:
        if BACKUPS[name].exists() or OUTPUTS[name].exists():
            raise FileExistsError(
                f"{name}: backup or output already exists. "
                "Nothing was overwritten."
            )

    for directory in (
        ROOT / "data/backups",
        ROOT / "data",
    ):
        directory.mkdir(parents=True, exist_ok=True)

    print("Validating source databases...")
    validate_sources()

    print("Creating original database backups...")
    create_all_backups()

    print("Migrating databases...")
    results = migrate_all()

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


if __name__ == "__main__":
    main()
