
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from migrations import migrate_databases as migration


def create_legacy_source(path, rows):
    """Create a legacy Mastodon/Telegram database."""
    db = sqlite3.connect(path)

    db.execute("""
        CREATE TABLE posted_links (
            link TEXT,
            posted_at TEXT,
            state TEXT
        )
    """)

    db.executemany(
        "INSERT INTO posted_links VALUES (?, ?, ?)",
        rows,
    )

    db.commit()
    db.close()


def create_lemmy_source(path):
    """Create a legacy Lemmy database with all three tables."""
    db = sqlite3.connect(path)

    db.executescript("""
        CREATE TABLE processed_articles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            canonical_url TEXT,
            normalized_title TEXT,
            status TEXT,
            processed_at INTEGER
        );

        CREATE TABLE publication_attempts (
            canonical_url TEXT,
            normalized_title TEXT,
            source TEXT,
            status TEXT,
            run_id TEXT,
            created_at INTEGER,
            updated_at INTEGER,
            article_title TEXT
        );

        CREATE TABLE bot_state (
            key TEXT,
            value TEXT
        );
    """)

    db.execute("""
        INSERT INTO processed_articles
        (canonical_url, normalized_title, status, processed_at)
        VALUES (?, ?, ?, ?)
    """, (
        "https://example.com/lemmy",
        "lemmy article",
        "posted",
        1765000000,
    ))

    db.execute("""
        INSERT INTO publication_attempts
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        "https://example.com/pending",
        "pending article",
        "LWN",
        "pending",
        "run-123",
        1765000000,
        1765000100,
        "Pending article",
    ))

    db.execute("""
        INSERT INTO bot_state VALUES (?, ?)
    """, ("last_run", "1765000000"))

    db.commit()
    db.close()


def read_rows(path, query):
    db = sqlite3.connect(path)

    try:
        return db.execute(query).fetchall()
    finally:
        db.close()


def test_timestamp_to_unix():
    result = migration.timestamp_to_unix(
        "2026-12-11T10:00:00Z"
    )

    assert result == 1796983200


def test_timestamp_without_timezone_uses_utc():
    result = migration.timestamp_to_unix(
        "2026-12-11T10:00:00"
    )

    assert result == 1796983200


@pytest.mark.parametrize(
    "platform,migrate_function",
    [
        ("mastodon", migration.migrate_mastodon),
        ("telegram", migration.migrate_telegram),
    ],
)
def test_social_platform_migration(
    tmp_path,
    platform,
    migrate_function,
):
    source = tmp_path / f"{platform}-source.db"
    destination = tmp_path / f"{platform}-output.db"

    create_legacy_source(
        source,
        [
            (
                "https://example.com/article-1",
                "2026-12-11T10:00:00Z",
                "posted",
            ),
            (
                "https://example.com/article-2",
                "2026-12-11T11:00:00Z",
                "posted",
            ),
        ],
    )

    result = migrate_function(source, destination)

    assert result == {"processed_articles": 2}

    rows = read_rows(
        destination,
        """
        SELECT canonical_url, normalized_title, status, processed_at
        FROM processed_articles
        ORDER BY canonical_url
        """,
    )

    assert len(rows) == 2
    assert rows[0][1] == ""
    assert rows[0][2] == "posted"
    assert rows[1][1] == ""
    assert rows[1][2] == "posted"


@pytest.mark.parametrize(
    "platform,migrate_function",
    [
        ("mastodon", migration.migrate_mastodon),
        ("telegram", migration.migrate_telegram),
    ],
)
def test_social_platform_rejects_unexpected_state(
    tmp_path,
    platform,
    migrate_function,
):
    source = tmp_path / f"{platform}-source.db"
    destination = tmp_path / f"{platform}-output.db"

    create_legacy_source(
        source,
        [
            (
                "https://example.com/article",
                "2026-12-11T10:00:00Z",
                "pending",
            ),
        ],
    )

    with pytest.raises(RuntimeError, match="Unexpected"):
        migrate_function(source, destination)


def test_social_platform_rejects_invalid_timestamp(tmp_path):
    source = tmp_path / "mastodon-source.db"
    destination = tmp_path / "mastodon-output.db"

    create_legacy_source(
        source,
        [
            (
                "https://example.com/article",
                "not-a-valid-timestamp",
                "posted",
            ),
        ],
    )

    with pytest.raises(ValueError):
        migration.migrate_mastodon(source, destination)


def test_lemmy_migration(tmp_path):
    source = tmp_path / "lemmy-source.db"
    destination = tmp_path / "lemmy-output.db"

    create_lemmy_source(source)

    result = migration.migrate_lemmy(source, destination)

    assert result == {
        "processed_articles": 1,
        "publication_attempts": 1,
        "bot_state": 1,
    }

    articles = read_rows(
        destination,
        "SELECT canonical_url, normalized_title, status, processed_at "
        "FROM processed_articles",
    )

    attempts = read_rows(
        destination,
        "SELECT canonical_url, normalized_title, source, status, "
        "run_id, created_at, updated_at, article_title "
        "FROM publication_attempts",
    )

    states = read_rows(
        destination,
        "SELECT key, value FROM bot_state",
    )

    assert articles == [
        (
            "https://example.com/lemmy",
            "lemmy article",
            "posted",
            1765000000,
        )
    ]

    assert attempts == [
        (
            "https://example.com/pending",
            "pending article",
            "LWN",
            "pending",
            "run-123",
            1765000000,
            1765000100,
            "Pending article",
        )
    ]

    assert states == [("last_run", "1765000000")]


def test_validate_sources_rejects_corrupt_database(tmp_path):
    corrupt_source = tmp_path / "corrupt.db"
    corrupt_source.write_bytes(b"This is not a SQLite database")

    with patch.dict(
        migration.SOURCES,
        {"mastodon": corrupt_source},
        clear=True,
    ):
        with pytest.raises(sqlite3.DatabaseError):
            migration.validate_sources()


def test_create_backup_preserves_source_data(tmp_path):
    source = tmp_path / "source.db"
    backup = tmp_path / "backup.db"

    create_legacy_source(
        source,
        [
            (
                "https://example.com/article",
                "2026-12-11T10:00:00Z",
                "posted",
            ),
        ],
    )

    migration.create_backup(source, backup)

    assert backup.is_file()

    rows = read_rows(
        backup,
        "SELECT link, posted_at, state FROM posted_links",
    )

    assert rows == [
        (
            "https://example.com/article",
            "2026-12-11T10:00:00Z",
            "posted",
        )
    ]


def test_migrate_all_rolls_back_when_platform_fails(tmp_path):
    sources = {
        name: tmp_path / f"{name}-source.db"
        for name in ("mastodon", "lemmy", "telegram")
    }

    outputs = {
        name: tmp_path / f"{name}.db"
        for name in sources
    }

    for source in sources.values():
        source.touch()

    def successful_migration(source, destination):
        db = sqlite3.connect(destination)
        db.execute("CREATE TABLE test (value TEXT)")
        db.commit()
        db.close()

        return {"test": 1}

    def failed_migration(source, destination):
        raise RuntimeError("Simulated migration failure")

    with (
        patch.dict(migration.SOURCES, sources, clear=True),
        patch.dict(migration.OUTPUTS, outputs, clear=True),
        patch.object(
            migration,
            "migrate_mastodon",
            side_effect=successful_migration,
        ),
        patch.object(
            migration,
            "migrate_lemmy",
            side_effect=successful_migration,
        ),
        patch.object(
            migration,
            "migrate_telegram",
            side_effect=failed_migration,
        ),
    ):
        with pytest.raises(
            RuntimeError,
            match="Simulated migration failure",
        ):
            migration.migrate_all()

    assert all(not output.exists() for output in outputs.values())

    assert not list(tmp_path.glob("*-migration-*.db"))


def test_main_refuses_to_overwrite_existing_output(tmp_path):
    sources = {
        name: tmp_path / f"{name}-source.db"
        for name in ("mastodon", "lemmy", "telegram")
    }

    backups = {
        name: tmp_path / f"{name}-backup.db"
        for name in sources
    }

    outputs = {
        name: tmp_path / f"{name}.db"
        for name in sources
    }

    outputs["mastodon"].touch()

    with (
        patch.dict(migration.SOURCES, sources, clear=True),
        patch.dict(migration.BACKUPS, backups, clear=True),
        patch.dict(migration.OUTPUTS, outputs, clear=True),
    ):
        with pytest.raises(FileExistsError):
            migration.main()

    assert outputs["mastodon"].exists()
    assert not any(backup.exists() for backup in backups.values())
