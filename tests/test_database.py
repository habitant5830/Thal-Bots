
import tempfile
import unittest
from pathlib import Path

from core import database


class DatabaseTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_databases = database.DATABASES.copy()

        root = Path(self.temp_dir.name)

        database.DATABASES = {
            "mastodon": root / "mastodon.db",
            "lemmy": root / "lemmy.db",
        }

        database.initialize_database("mastodon")
        database.initialize_database("lemmy")

    def tearDown(self):
        database.DATABASES = self.original_databases
        self.temp_dir.cleanup()

    def test_article_tracking(self):
        url = "https://example.com/article"

        self.assertFalse(database.article_exists("mastodon", url))

        database.record_article(
            "mastodon", url, "example article", "posted"
        )

        self.assertTrue(database.article_exists("mastodon", url))

    def test_expired_article(self):
        url = "https://example.com/expired"

        database.record_article(
            "lemmy", url, "old article", "expired"
        )

        self.assertTrue(database.article_exists("lemmy", url))

    def test_record_article_preserves_existing_record(self):
        url = "https://example.com/preserved"

        database.record_article(
            "lemmy", url, "original title", "posted"
        )

        database.record_article(
            "lemmy", url, "changed title", "expired"
        )

        with database.get_connection("lemmy") as connection:
            row = connection.execute(
                "SELECT normalized_title, status FROM processed_articles "
                "WHERE canonical_url = ?",
                (url,)
            ).fetchone()

        self.assertEqual(row["normalized_title"], "original title")
        self.assertEqual(row["status"], "posted")

    def test_publication_attempt(self):
        url = "https://example.com/post"

        created = database.create_publication_attempt(
            "lemmy",
            url,
            "example post",
            "Phoronix",
            "test-run-001",
            "Example article"
        )

        self.assertTrue(created)
        self.assertTrue(database.article_exists("lemmy", url))

        duplicate = database.create_publication_attempt(
            "lemmy",
            url,
            "example post",
            "Phoronix",
            "test-run-002",
            "Example article"
        )

        self.assertFalse(duplicate)

        database.update_publication_attempt(
            "lemmy", url, "test-run-001", "uncertain"
        )

        self.assertEqual(
            database.get_pending_articles("lemmy", "test-run-001"),
            []
        )

    def test_processed_article_cannot_be_reserved(self):
        url = "https://example.com/already-posted"

        database.record_article(
            "lemmy", url, "existing article", "posted"
        )

        created = database.create_publication_attempt(
            "lemmy",
            url,
            "existing article",
            "Phoronix",
            "test-run-001",
            "Existing article"
        )

        self.assertFalse(created)

    def test_complete_publication(self):
        url = "https://example.com/complete"

        database.create_publication_attempt(
            "lemmy",
            url,
            "example title",
            "Phoronix",
            "run-001",
            "Example article"
        )

        database.complete_publication(
            "lemmy", url, "example title", "run-001"
        )

        self.assertTrue(database.article_exists("lemmy", url))
        self.assertEqual(
            database.get_pending_articles("lemmy", "run-001"),
            []
        )

        with database.get_connection("lemmy") as connection:
            attempt = connection.execute(
                "SELECT status FROM publication_attempts "
                "WHERE canonical_url = ?",
                (url,)
            ).fetchone()

        self.assertEqual(attempt["status"], "posted")


    def test_failed_completion_preserves_pending_attempt(self):
        url = "https://example.com/rollback"

        database.create_publication_attempt(
            "lemmy",
            url,
            "example title",
            "Phoronix",
            "run-001",
            "Example article"
        )

        with self.assertRaises(ValueError):
            database.complete_publication(
                "lemmy", url, "example title", "wrong-run"
            )

        # The pending attempt must still block duplicate publication.
        self.assertTrue(database.article_exists("lemmy", url))

        pending = database.get_pending_articles("lemmy", "run-001")
        self.assertEqual(len(pending), 1)

        # The attempt must remain pending.
        with database.get_connection("lemmy") as connection:
            row = connection.execute(
                """
                SELECT status FROM publication_attempts
                WHERE canonical_url = ?
                """,
                (url,)
            ).fetchone()

        self.assertEqual(row["status"], "pending")

    def test_run_specific_update(self):
        url = "https://example.com/run-check"

        database.create_publication_attempt(
            "lemmy",
            url,
            "example title",
            "Phoronix",
            "run-001",
            "Example article"
        )

        with self.assertRaises(ValueError):
            database.update_publication_attempt(
                "lemmy", url, "run-002", "posted"
            )

        self.assertEqual(
            len(database.get_pending_articles("lemmy", "run-001")),
            1
        )

    def test_release_publication_attempt(self):
        url = "https://example.com/release"

        database.create_publication_attempt(
            "mastodon",
            url,
            "example title",
            "Phoronix",
            "run-001",
            "Example article"
        )

        self.assertFalse(
            database.release_publication_attempt(
                "mastodon", url, "wrong-run"
            )
        )

        self.assertTrue(database.article_exists("mastodon", url))

        self.assertTrue(
            database.release_publication_attempt(
                "mastodon", url, "run-001"
            )
        )

        self.assertFalse(database.article_exists("mastodon", url))

    def test_bot_state(self):
        database.set_state(
            "mastodon", "last_run", "2026-12-11"
        )

        self.assertEqual(
            database.get_state("mastodon", "last_run"),
            "2026-12-11"
        )

        self.assertEqual(
            database.get_state("lemmy", "last_run", "never"),
            "never"
        )


if __name__ == "__main__":
    unittest.main()
