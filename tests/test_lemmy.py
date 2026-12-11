
import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from core.articles import Article
from publishers import lemmy


class TestLemmyFiltering(unittest.TestCase):

    def make_article(self, title="Linux news", url="https://example.com/news",
                     published=None):
        return Article(
            title=title,
            url=url,
            published=published or datetime.now(timezone.utc).isoformat(),
            summary="Test summary",
            source="Test Feed",
        )

    def test_normalize_title(self):
        self.assertEqual(
            lemmy.normalize_title("  Linux NEWS!  "),
            "linux news",
        )

    def test_recent_article_is_not_old(self):
        article = self.make_article()
        self.assertFalse(lemmy.is_older_than_window(article))

    def test_old_article_is_detected(self):
        old_date = (
            datetime.now(timezone.utc) - timedelta(hours=48)
        ).isoformat()

        article = self.make_article(published=old_date)
        self.assertTrue(lemmy.is_older_than_window(article))

    def test_missing_date_is_not_rejected(self):
        article = self.make_article(published="")
        self.assertFalse(lemmy.is_older_than_window(article))

    def test_invalid_date_is_not_rejected(self):
        article = self.make_article(published="not-a-date")
        self.assertFalse(lemmy.is_older_than_window(article))

    @patch.object(lemmy, "article_exists", return_value=True)
    def test_duplicate_article_is_skipped(self, mock_exists):
        article = self.make_article()

        self.assertTrue(lemmy.should_skip_article(article))
        mock_exists.assert_called_once()

    @patch.object(lemmy, "record_article")
    @patch.object(lemmy, "article_exists", return_value=False)
    def test_subscription_article_is_expired(
        self, mock_exists, mock_record
    ):
        article = self.make_article(title="[$] Premium Linux report")

        self.assertTrue(lemmy.should_skip_article(article))

        mock_record.assert_called_once_with(
            "lemmy",
            lemmy.normalize_url(article.url),
            lemmy.normalize_title(article.title),
            "expired",
        )

    @patch.object(lemmy, "record_article")
    @patch.object(lemmy, "article_exists", return_value=False)
    def test_weekly_edition_is_expired(
        self, mock_exists, mock_record
    ):
        article = self.make_article(title="Linux Weekly Edition")

        self.assertTrue(lemmy.should_skip_article(article))
        mock_record.assert_called_once()

    @patch.object(lemmy, "record_article")
    @patch.object(lemmy, "article_exists", return_value=False)
    def test_old_article_is_expired(
        self, mock_exists, mock_record
    ):
        old_date = (
            datetime.now(timezone.utc) - timedelta(hours=48)
        ).isoformat()

        article = self.make_article(published=old_date)

        self.assertTrue(lemmy.should_skip_article(article))
        mock_record.assert_called_once()


class TestLemmyConfiguration(unittest.TestCase):

    @patch.dict(os.environ, {
        "LEMMY_INSTANCE": "https://lemmy.example",
        "JWT_TOKEN": "test-token",
        "COMMUNITY_ID": "123",
    }, clear=True)
    def test_valid_configuration(self):
        instance, token, community_id = lemmy.get_lemmy_config()

        self.assertEqual(instance, "https://lemmy.example")
        self.assertEqual(token, "test-token")
        self.assertEqual(community_id, 123)

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_instance_is_rejected(self):
        with self.assertRaises(ValueError):
            lemmy.get_lemmy_config()

    @patch.dict(os.environ, {
        "LEMMY_INSTANCE": "https://lemmy.example",
        "JWT_TOKEN": "test-token",
    }, clear=True)
    def test_missing_community_id_is_rejected(self):
        with self.assertRaises(ValueError):
            lemmy.get_lemmy_config()

    @patch.dict(os.environ, {
        "LEMMY_INSTANCE": "https://lemmy.example",
        "JWT_TOKEN": "test-token",
        "COMMUNITY_ID": "invalid",
    }, clear=True)
    def test_invalid_community_id_is_rejected(self):
        with self.assertRaises(ValueError):
            lemmy.get_lemmy_config()


class TestLemmyPublishing(unittest.TestCase):

    @patch.object(lemmy.requests, "post")
    @patch.object(lemmy, "get_lemmy_config", return_value=(
        "https://lemmy.example",
        "test-token",
        123,
    ))
    def test_successful_publication(self, mock_config, mock_post):
        lemmy.DRY_RUN = False
        lemmy.ALLOW_PUBLISH = True

        mock_post.return_value.status_code = 200

        try:
            result = lemmy.publish_article(
                "Linux news",
                "https://example.com/news",
                "Test Feed",
            )

            self.assertTrue(result)
            mock_post.assert_called_once()

            arguments = mock_post.call_args
            self.assertEqual(
                arguments.kwargs["json"]["community_id"],
                123,
            )
        finally:
            lemmy.DRY_RUN = True
            lemmy.ALLOW_PUBLISH = False

    def test_publishing_blocked_in_dry_run(self):
        lemmy.DRY_RUN = True
        lemmy.ALLOW_PUBLISH = True

        try:
            with self.assertRaises(RuntimeError):
                lemmy.publish_article(
                    "Linux news",
                    "https://example.com/news",
                    "Test Feed",
                )
        finally:
            lemmy.DRY_RUN = True
            lemmy.ALLOW_PUBLISH = False

    def test_publishing_blocked_without_permission(self):
        lemmy.DRY_RUN = False
        lemmy.ALLOW_PUBLISH = False

        try:
            with self.assertRaises(RuntimeError):
                lemmy.publish_article(
                    "Linux news",
                    "https://example.com/news",
                    "Test Feed",
                )
        finally:
            lemmy.DRY_RUN = True
            lemmy.ALLOW_PUBLISH = False

    @patch.object(lemmy.requests, "post")
    @patch.object(lemmy, "get_lemmy_config", return_value=(
        "https://lemmy.example",
        "test-token",
        123,
    ))
    def test_api_rejection_returns_false(self, mock_config, mock_post):
        lemmy.DRY_RUN = False
        lemmy.ALLOW_PUBLISH = True
        mock_post.return_value.status_code = 400

        try:
            self.assertFalse(
                lemmy.publish_article(
                    "Linux news",
                    "https://example.com/news",
                    "Test Feed",
                )
            )
        finally:
            lemmy.DRY_RUN = True
            lemmy.ALLOW_PUBLISH = False

    @patch.object(lemmy.requests, "post", side_effect=lemmy.requests.Timeout)
    @patch.object(lemmy, "get_lemmy_config", return_value=(
        "https://lemmy.example",
        "test-token",
        123,
    ))
    def test_network_failure_returns_false(self, mock_config, mock_post):
        lemmy.DRY_RUN = False
        lemmy.ALLOW_PUBLISH = True

        try:
            self.assertFalse(
                lemmy.publish_article(
                    "Linux news",
                    "https://example.com/news",
                    "Test Feed",
                )
            )
        finally:
            lemmy.DRY_RUN = True
            lemmy.ALLOW_PUBLISH = False


class TestLemmyReservations(unittest.TestCase):

    def make_article(self, title="Linux news"):
        return Article(
            title=title,
            url="https://example.com/news",
            published=datetime.now(timezone.utc).isoformat(),
            summary="Summary",
            source="Test Feed",
        )

    @patch.object(lemmy, "create_publication_attempt", return_value=True)
    @patch.object(lemmy, "should_skip_article", return_value=False)
    @patch.object(lemmy, "collect_articles")
    def test_reservation_uses_run_id(
        self, mock_collect, mock_skip, mock_reserve
    ):
        mock_collect.return_value = [self.make_article()]

        result = lemmy.reserve_feeds("test-run-123")

        self.assertEqual(result, 1)
        self.assertEqual(
            mock_reserve.call_args.args[4],
            "test-run-123",
        )

    @patch.object(lemmy, "create_publication_attempt", return_value=True)
    @patch.object(lemmy, "should_skip_article", return_value=False)
    @patch.object(lemmy, "collect_articles")
    def test_reservation_limit_is_ten(
        self, mock_collect, mock_skip, mock_reserve
    ):
        mock_collect.return_value = [
            self.make_article(f"Article {number}")
            for number in range(15)
        ]

        result = lemmy.reserve_feeds("test-run-123")

        self.assertEqual(result, 10)
        self.assertEqual(mock_reserve.call_count, 10)

    @patch.object(lemmy, "complete_publication")
    @patch.object(lemmy, "publish_article", return_value=True)
    @patch.object(lemmy, "get_pending_articles")
    def test_reserved_article_is_completed(
        self, mock_pending, mock_publish, mock_complete
    ):
        lemmy.DRY_RUN = False
        lemmy.ALLOW_PUBLISH = True

        mock_pending.return_value = [{
            "canonical_url": "https://example.com/news",
            "article_title": "Linux news",
            "source": "Test Feed",
        }]

        try:
            result = lemmy.publish_reserved("test-run-123")

            self.assertEqual(result, 1)
            mock_complete.assert_called_once()
        finally:
            lemmy.DRY_RUN = True
            lemmy.ALLOW_PUBLISH = False

    @patch.object(lemmy, "update_publication_attempt")
    @patch.object(lemmy, "publish_article", return_value=False)
    @patch.object(lemmy, "get_pending_articles")
    def test_uncertain_publication_is_not_retried(
        self, mock_pending, mock_publish, mock_update
    ):
        lemmy.DRY_RUN = False
        lemmy.ALLOW_PUBLISH = True

        mock_pending.return_value = [{
            "canonical_url": "https://example.com/news",
            "article_title": "Linux news",
            "source": "Test Feed",
        }]

        try:
            result = lemmy.publish_reserved("test-run-123")

            self.assertEqual(result, 0)
            mock_update.assert_called_once_with(
                "lemmy",
                "https://example.com/news",
                "test-run-123",
                "uncertain",
            )
        finally:
            lemmy.DRY_RUN = True
            lemmy.ALLOW_PUBLISH = False


class TestLemmyCooldown(unittest.TestCase):

    @patch.object(lemmy, "get_state", return_value=None)
    def test_no_previous_batch_means_no_cooldown(self, mock_state):
        self.assertFalse(lemmy.batch_cooldown_active())

    @patch.object(lemmy, "get_state")
    def test_recent_batch_activates_cooldown(self, mock_state):
        mock_state.return_value = str(time.time() - 300)

        self.assertTrue(lemmy.batch_cooldown_active())

    @patch.object(lemmy, "get_state")
    def test_old_batch_does_not_activate_cooldown(self, mock_state):
        mock_state.return_value = str(time.time() - 3 * 60 * 60)

        self.assertFalse(lemmy.batch_cooldown_active())

    @patch.object(lemmy, "set_state")
    def test_batch_timestamp_is_saved(self, mock_set):
        lemmy.save_last_batch_time(123456.0)

        mock_set.assert_called_once_with(
            "lemmy",
            "last_batch_time",
            "123456.0",
        )


class TestLemmyDryRun(unittest.TestCase):

    @patch.object(lemmy, "should_skip_article", return_value=False)
    @patch.object(lemmy, "collect_articles")
    def test_dry_run_counts_eligible_articles(
        self, mock_collect, mock_skip
    ):
        mock_collect.return_value = [
            Article(
                title="Linux news",
                url="https://example.com/news",
                published=datetime.now(timezone.utc).isoformat(),
                summary="Summary",
                source="Test Feed",
            )
        ]

        result = lemmy.process_dry_run()

        self.assertEqual(result, 1)

    @patch.object(lemmy, "publish_article")
    @patch.object(lemmy, "should_skip_article", return_value=False)
    @patch.object(lemmy, "collect_articles")
    def test_dry_run_never_publishes(
        self, mock_collect, mock_skip, mock_publish
    ):
        mock_collect.return_value = [
            Article(
                title="Linux news",
                url="https://example.com/news",
                published=datetime.now(timezone.utc).isoformat(),
                summary="Summary",
                source="Test Feed",
            )
        ]

        lemmy.process_dry_run()

        mock_publish.assert_not_called()


if __name__ == "__main__":
    unittest.main()
