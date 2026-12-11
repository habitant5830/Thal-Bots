
import unittest
from unittest.mock import Mock, MagicMock, patch

import requests

from core.articles import Article
from publishers import mastodon


class TestMastodonFormatting(unittest.TestCase):

    def make_article(
        self,
        title="Linux kernel update",
        url="https://example.com/news",
        summary="",
    ):
        return Article(
            title=title,
            url=url,
            published="",
            summary=summary,
            source="https://example.com/feed",
        )

    def test_baseline_hashtags(self):
        article = self.make_article(
            title="A general technology announcement"
        )

        hashtags = mastodon.extract_hashtags(article)

        self.assertEqual(
            hashtags[:2],
            ["#Linux", "#OpenSource"],
        )

    def test_topic_hashtag_detection(self):
        article = self.make_article(
            title="New Firefox security improvements"
        )

        hashtags = mastodon.extract_hashtags(article)

        self.assertIn("#Firefox", hashtags)
        self.assertIn("#Security", hashtags)

    def test_trending_hashtag_detection(self):
        article = self.make_article(
            title="A new Linux kernel release"
        )

        hashtags = mastodon.extract_hashtags(
            article,
            ["LinuxKernel"],
        )

        self.assertIn("#LinuxKernel", hashtags)

    def test_maximum_five_hashtags(self):
        article = self.make_article(
            title=(
                "Linux kernel Firefox security Wayland "
                "GNOME KDE Debian Ubuntu Fedora gaming"
            )
        )

        hashtags = mastodon.extract_hashtags(article)

        self.assertLessEqual(len(hashtags), 5)

    def test_format_status(self):
        article = self.make_article(
            title="Linux kernel update",
            url="https://example.com/news",
        )

        status = mastodon.format_status(article)

        self.assertIn("Linux kernel update", status)
        self.assertIn("https://example.com/news", status)
        self.assertIn("#Linux", status)

    def test_format_status_without_url(self):
        article = self.make_article(url="")

        self.assertIsNone(mastodon.format_status(article))


class TestMastodonAPI(unittest.TestCase):

    def test_successful_publication(self):
        session = Mock()
        session.post.return_value = Mock(
            raise_for_status=Mock()
        )

        result = mastodon.publish_status(
            "Test post",
            "https://mastodon.example",
            {},
            session,
        )

        self.assertIs(result, True)
        session.post.assert_called_once()

        args = session.post.call_args

        self.assertEqual(
            args.kwargs["data"]["status"],
            "Test post",
        )

        self.assertEqual(
            args.kwargs["data"]["visibility"],
            "public",
        )

    def test_definite_api_rejection(self):
        session = Mock()

        response = Mock(status_code=401)

        session.post.side_effect = requests.HTTPError(
            "Unauthorized",
            response=response,
        )

        result = mastodon.publish_status(
            "Test post",
            "https://mastodon.example",
            {},
            session,
        )

        self.assertIs(result, False)

    def test_uncertain_publication(self):
        session = Mock()

        session.post.side_effect = requests.Timeout(
            "Connection timed out"
        )

        result = mastodon.publish_status(
            "Test post",
            "https://mastodon.example",
            {},
            session,
        )

        self.assertIsNone(result)


class TestMastodonProcessing(unittest.TestCase):

    def make_article(self):
        return Article(
            title="Linux kernel update",
            url="https://example.com/news",
            published="",
            summary="A Linux update",
            source="https://example.com/feed",
        )

    @patch("publishers.mastodon.create_publication_attempt")
    @patch("publishers.mastodon.complete_publication")
    @patch("publishers.mastodon.publish_status", return_value=True)
    def test_successful_post(
        self,
        mock_publish,
        mock_complete,
        mock_reserve,
    ):
        mock_reserve.return_value = True

        stats = mastodon.process_articles(
            [self.make_article()],
            "https://mastodon.example",
            {},
            Mock(),
            "test-run",
            [],
        )

        self.assertEqual(stats["success_posts"], 1)
        self.assertEqual(stats["failed_posts"], 0)

        mock_complete.assert_called_once()

    @patch("publishers.mastodon.create_publication_attempt")
    @patch("publishers.mastodon.release_publication_attempt")
    @patch("publishers.mastodon.publish_status", return_value=False)
    def test_rejected_post_releases_reservation(
        self,
        mock_publish,
        mock_release,
        mock_reserve,
    ):
        mock_reserve.return_value = True

        stats = mastodon.process_articles(
            [self.make_article()],
            "https://mastodon.example",
            {},
            Mock(),
            "test-run",
            [],
        )

        self.assertEqual(stats["failed_posts"], 1)
        mock_release.assert_called_once()

    @patch("publishers.mastodon.create_publication_attempt")
    @patch("publishers.mastodon.update_publication_attempt")
    @patch("publishers.mastodon.publish_status", return_value=None)
    def test_uncertain_post_keeps_reservation(
        self,
        mock_publish,
        mock_update,
        mock_reserve,
    ):
        mock_reserve.return_value = True

        stats = mastodon.process_articles(
            [self.make_article()],
            "https://mastodon.example",
            {},
            Mock(),
            "test-run",
            [],
        )

        self.assertEqual(stats["failed_posts"], 1)

        mock_update.assert_called_once_with(
            "mastodon",
            "https://example.com/news",
            "test-run",
            "uncertain",
        )

    @patch("publishers.mastodon.create_publication_attempt")
    @patch("publishers.mastodon.publish_status")
    def test_duplicate_is_not_published(
        self,
        mock_publish,
        mock_reserve,
    ):
        mock_reserve.return_value = False

        stats = mastodon.process_articles(
            [self.make_article()],
            "https://mastodon.example",
            {},
            Mock(),
            "test-run",
            [],
        )

        self.assertEqual(stats["duplicate_skips"], 1)
        mock_publish.assert_not_called()

    @patch("publishers.mastodon.create_publication_attempt")
    @patch("publishers.mastodon.publish_status")
    def test_oversized_post_is_skipped(
        self,
        mock_publish,
        mock_reserve,
    ):
        article = self.make_article()

        with patch(
            "publishers.mastodon.MAX_STATUS_LENGTH",
            10,
        ):
            stats = mastodon.process_articles(
                [article],
                "https://mastodon.example",
                {},
                Mock(),
                "test-run",
                [],
            )

        self.assertEqual(stats["oversize_skips"], 1)
        mock_reserve.assert_not_called()
        mock_publish.assert_not_called()


class TestMastodonSafety(unittest.TestCase):

    @patch("publishers.mastodon.filter_recent_articles")
    @patch("publishers.mastodon.fetch_feed")
    @patch("publishers.mastodon.remove_duplicates")
    @patch("publishers.mastodon.process_articles")
    def test_run_limits_articles_to_three(
        self,
        mock_process,
        mock_duplicates,
        mock_fetch,
        mock_recent,
    ):
        articles = [
            self.make_article()
            for _ in range(5)
        ]

        mock_fetch.return_value = articles
        mock_recent.return_value = articles
        mock_duplicates.return_value = articles

        session_context = MagicMock()
        session_context.__enter__.return_value = Mock()

        with (
            patch.object(mastodon, "configure_logging"),
            patch.object(mastodon, "MASTODON_DRY_RUN", True),
            patch.object(mastodon, "MASTODON_ALLOW_PUBLISH", False),
            patch.object(
                mastodon,
                "get_mastodon_config",
                return_value=("https://mastodon.example", {}),
            ),
            patch.object(mastodon, "initialize_database"),
            patch.object(mastodon, "FEEDS", ["https://example.com/feed"]),
            patch.object(
                mastodon,
                "get_trending_hashtags",
                return_value=[],
            ),
            patch.object(
                mastodon.requests,
                "Session",
                return_value=session_context,
            ),
        ):
            mastodon.run()

        processed_articles = mock_process.call_args.args[0]

        self.assertEqual(len(processed_articles), 3)


    def make_article(self):
        return Article(
            title="Linux kernel update",
            url="https://example.com/news",
            published="",
            summary="A Linux update",
            source="https://example.com/feed",
        )

    @patch("publishers.mastodon.create_publication_attempt")
    @patch("publishers.mastodon.publish_status")
    def test_dry_run_never_reserves_or_publishes(
        self,
        mock_publish,
        mock_reserve,
    ):
        stats = mastodon.process_articles(
            [self.make_article()],
            "https://mastodon.example",
            {},
            Mock(),
            "test-run",
            [],
            dry_run=True,
        )

        self.assertEqual(stats["dry_run_posts"], 1)
        self.assertEqual(stats["success_posts"], 0)

        mock_reserve.assert_not_called()
        mock_publish.assert_not_called()

    def run_with_settings(self, dry_run, allow_publish):
        session_context = MagicMock()
        session_context.__enter__.return_value = Mock()

        with (
            patch.object(mastodon, "configure_logging"),
            patch.object(mastodon, "MASTODON_DRY_RUN", dry_run),
            patch.object(mastodon, "MASTODON_ALLOW_PUBLISH", allow_publish),
            patch.object(
                mastodon,
                "get_mastodon_config",
                return_value=("https://mastodon.example", {}),
            ),
            patch.object(mastodon, "initialize_database"),
            patch.object(mastodon, "FEEDS", []),
            patch.object(
                mastodon,
                "get_trending_hashtags",
                return_value=[],
            ),
            patch.object(mastodon, "process_articles") as mock_process,
            patch.object(
                mastodon.requests,
                "Session",
                return_value=session_context,
            ),
        ):
            mastodon.run()

            return mock_process.call_args.kwargs["dry_run"]

    def test_dry_run_setting_disables_publishing(self):
        self.assertTrue(
            self.run_with_settings(True, True)
        )

    def test_missing_publish_permission_disables_publishing(self):
        self.assertTrue(
            self.run_with_settings(False, False)
        )

    def test_both_settings_are_required_to_publish(self):
        self.assertFalse(
            self.run_with_settings(False, True)
        )

    def test_both_settings_disabled_enables_publishing(self):
        self.assertFalse(
            self.run_with_settings(False, True)
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
