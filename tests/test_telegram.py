
import unittest
from unittest.mock import MagicMock, Mock, patch

import requests

from core.articles import Article
from publishers import telegram


class TestTelegramFormatting(unittest.TestCase):

    def make_article(self):
        return Article(
            title="Linux & Open Source News",
            url="https://example.com/news",
            published="",
            summary="A Linux update",
            source="https://www.example.com/feed",
        )

    def test_clean_summary_escapes_html(self):
        result = telegram.clean_summary("Linux & <Open Source>")

        self.assertEqual(
            result,
            "Linux &amp; &lt;Open Source&gt;",
        )

    def test_clean_summary_limits_length(self):
        result = telegram.clean_summary("A" * 400)

        self.assertEqual(len(result), 300)
        self.assertTrue(result.endswith("..."))

    def test_get_source_name_removes_www(self):
        result = telegram.get_source_name(
            "https://www.example.com/feed"
        )

        self.assertEqual(result, "example.com")

    def test_format_message_contains_article_details(self):
        article = self.make_article()

        result = telegram.format_message(article)

        self.assertIn("Linux &amp; Open Source News", result)
        self.assertIn("example.com", result)
        self.assertIn("A Linux update", result)
        self.assertIn("https://example.com/news", result)

    def test_format_message_rejects_missing_url(self):
        article = self.make_article()
        article.url = ""

        self.assertIsNone(telegram.format_message(article))


class TestTelegramAPI(unittest.TestCase):

    def test_publish_message_success(self):
        session = Mock()
        response = Mock()
        response.json.return_value = {"ok": True}
        session.post.return_value = response

        result = telegram.publish_message(
            "Test message",
            "https://api.telegram.org/test",
            "12345",
            session,
        )

        self.assertTrue(result)
        session.post.assert_called_once()

    def test_publish_message_api_rejection(self):
        session = Mock()
        response = Mock()
        response.json.return_value = {
            "ok": False,
            "description": "Message rejected",
        }
        session.post.return_value = response

        result = telegram.publish_message(
            "Test message",
            "https://api.telegram.org/test",
            "12345",
            session,
        )

        self.assertFalse(result)

    def test_publish_message_http_rejection(self):
        session = Mock()
        response = Mock()
        response.raise_for_status.side_effect = requests.HTTPError(
            "Bad request",
            response=Mock(status_code=400),
        )
        session.post.return_value = response

        result = telegram.publish_message(
            "Test message",
            "https://api.telegram.org/test",
            "12345",
            session,
        )

        self.assertFalse(result)

    def test_publish_message_uncertain_error(self):
        session = Mock()
        session.post.side_effect = requests.Timeout(
            "Connection timed out"
        )

        result = telegram.publish_message(
            "Test message",
            "https://api.telegram.org/test",
            "12345",
            session,
        )

        self.assertIsNone(result)


class TestTelegramProcessing(unittest.TestCase):

    def make_article(self, number=1):
        return Article(
            title=f"Linux news {number}",
            url=f"https://example.com/news/{number}",
            published="",
            summary="A Linux update",
            source="https://example.com/feed",
        )

    @patch("core.publication.create_publication_attempt")
    def test_dry_run_never_reserves_or_publishes(
        self,
        mock_reserve,
    ):
        articles = [self.make_article()]

        with patch(
            "publishers.telegram.publish_message"
        ) as mock_publish:
            stats = telegram.process_articles(
                articles,
                None,
                None,
                Mock(),
                "test-run",
                dry_run=True,
            )

        mock_reserve.assert_not_called()
        mock_publish.assert_not_called()
        self.assertEqual(stats["dry_run_posts"], 1)

    @patch("core.publication.create_publication_attempt")
    @patch("publishers.telegram.publish_message", return_value=True)
    @patch("core.publication.complete_publication")
    def test_successful_publication(
        self,
        mock_complete,
        mock_publish,
        mock_reserve,
    ):
        mock_reserve.return_value = True

        stats = telegram.process_articles(
            [self.make_article()],
            "https://api.telegram.org/test",
            "12345",
            Mock(),
            "test-run",
        )

        self.assertEqual(stats["success_posts"], 1)
        mock_publish.assert_called_once()
        mock_complete.assert_called_once()

    @patch("core.publication.create_publication_attempt")
    @patch("publishers.telegram.publish_message")
    def test_duplicate_is_skipped(
        self,
        mock_publish,
        mock_reserve,
    ):
        mock_reserve.return_value = False

        stats = telegram.process_articles(
            [self.make_article()],
            "https://api.telegram.org/test",
            "12345",
            Mock(),
            "test-run",
        )

        self.assertEqual(stats["duplicate_skips"], 1)
        mock_publish.assert_not_called()

    @patch("core.publication.create_publication_attempt")
    @patch("publishers.telegram.publish_message", return_value=False)
    @patch("core.publication.release_publication_attempt")
    def test_rejected_publication_releases_reservation(
        self,
        mock_release,
        mock_publish,
        mock_reserve,
    ):
        mock_reserve.return_value = True

        stats = telegram.process_articles(
            [self.make_article()],
            "https://api.telegram.org/test",
            "12345",
            Mock(),
            "test-run",
        )

        self.assertEqual(stats["failed_posts"], 1)
        mock_release.assert_called_once()

    @patch("core.publication.create_publication_attempt")
    @patch("publishers.telegram.publish_message", return_value=None)
    @patch("core.publication.update_publication_attempt")
    def test_uncertain_publication_keeps_reservation(
        self,
        mock_update,
        mock_publish,
        mock_reserve,
    ):
        mock_reserve.return_value = True

        stats = telegram.process_articles(
            [self.make_article()],
            "https://api.telegram.org/test",
            "12345",
            Mock(),
            "test-run",
        )

        self.assertEqual(stats["failed_posts"], 1)

        mock_update.assert_called_once_with(
            "telegram",
            "https://example.com/news/1",
            "test-run",
            "uncertain",
        )

    @patch("core.publication.create_publication_attempt")
    @patch("publishers.telegram.publish_message", return_value=True)
    @patch("core.publication.complete_publication")
    def test_duplicates_do_not_consume_article_limit(
        self,
        mock_complete,
        mock_publish,
        mock_reserve,
    ):
        mock_reserve.side_effect = [
            False,
            False,
            True,
            True,
            True,
        ]

        articles = [
            self.make_article(number)
            for number in range(1, 6)
        ]

        stats = telegram.process_articles(
            articles,
            "https://api.telegram.org/test",
            "12345",
            Mock(),
            "test-run",
            max_articles=3,
        )

        self.assertEqual(mock_reserve.call_count, 5)
        self.assertEqual(mock_publish.call_count, 3)
        self.assertEqual(mock_complete.call_count, 3)
        self.assertEqual(stats["duplicate_skips"], 2)
        self.assertEqual(stats["success_posts"], 3)


class TestTelegramSafety(unittest.TestCase):

    def make_article(self):
        return Article(
            title="Linux kernel update",
            url="https://example.com/news",
            published="",
            summary="A Linux update",
            source="https://example.com/feed",
        )

    @patch("publishers.telegram.collect_articles")
    @patch("publishers.telegram.process_articles")
    def test_run_passes_all_unique_articles_to_processing(
        self,
        mock_process,
        mock_collect,
    ):
        articles = [
            self.make_article()
            for _ in range(5)
        ]

        mock_collect.return_value = articles

        session_context = MagicMock()
        session_context.__enter__.return_value = Mock()

        with (
            patch.object(telegram, "configure_logging"),
            patch.object(
                telegram,
                "create_run_id",
                return_value="test-run",
            ),
            patch.object(telegram, "TELEGRAM_DRY_RUN", True),
            patch.object(telegram, "TELEGRAM_ALLOW_PUBLISH", False),
            patch.object(telegram, "initialize_database"),
            patch.object(
                telegram.requests,
                "Session",
                return_value=session_context,
            ),
        ):
            telegram.run()

        mock_collect.assert_called_once_with(
            telegram.POSTING_WINDOW_HOURS
        )

        processed_articles = mock_process.call_args.args[0]

        self.assertEqual(len(processed_articles), 5)

    def test_missing_telegram_configuration_raises(self):
        with (
            patch(
                "publishers.telegram.os.getenv",
                side_effect=lambda key, default="": (
                    ""
                    if key in (
                        "TELEGRAM_BOT_TOKEN",
                        "TELEGRAM_CHAT_ID",
                    )
                    else default
                ),
            ),
            self.assertRaises(RuntimeError),
        ):
            telegram.get_telegram_config()


if __name__ == "__main__":
    unittest.main()
