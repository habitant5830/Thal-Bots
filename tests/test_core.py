
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch, Mock

from core.articles import Article
from core.fetcher import fetch_feed
from core.filter import is_recent, filter_recent_articles
from core.deduplicator import normalize_url, remove_duplicates


class TestFetcher(unittest.TestCase):

    @patch("core.fetcher.feedparser.parse")
    @patch("core.fetcher.requests.get")
    def test_fetch_valid_feed(self, mock_get, mock_parse):
        mock_get.return_value = Mock(
            content=b"<rss></rss>",
            raise_for_status=Mock()
        )

        mock_parse.return_value = SimpleNamespace(
            bozo=False,
            entries=[
                {
                    "title": "Linux News",
                    "link": "https://example.com/news",
                    "published": "Today",
                    "summary": "A Linux article",
                    "published_parsed": None,
                    "updated_parsed": None,
                }
            ]
        )

        articles = fetch_feed("https://example.com/feed")

        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0].title, "Linux News")
        self.assertEqual(
            articles[0].url,
            "https://example.com/news"
        )
        self.assertEqual(
            articles[0].source,
            "https://example.com/feed"
        )

    @patch("core.fetcher.feedparser.parse")
    @patch("core.fetcher.requests.get")
    def test_missing_entry_fields(self, mock_get, mock_parse):
        mock_get.return_value = Mock(
            content=b"<rss></rss>",
            raise_for_status=Mock()
        )

        mock_parse.return_value = SimpleNamespace(
            bozo=False,
            entries=[
                {
                    "title": None,
                    "link": None,
                    "published": None,
                    "summary": None,
                }
            ]
        )

        articles = fetch_feed("https://example.com/feed")

        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0].title, "")
        self.assertEqual(articles[0].url, "")
        self.assertEqual(articles[0].published, "")
        self.assertEqual(articles[0].summary, "")

    @patch("core.fetcher.feedparser.parse")
    @patch("core.fetcher.requests.get")
    def test_invalid_feed_without_entries(self, mock_get, mock_parse):
        mock_get.return_value = Mock(
            content=b"invalid",
            raise_for_status=Mock()
        )

        mock_parse.return_value = SimpleNamespace(
            bozo=True,
            entries=[]
        )

        articles = fetch_feed("https://example.com/feed")

        self.assertEqual(articles, [])

    @patch("core.fetcher.requests.get")
    def test_http_error_returns_empty_list(self, mock_get):
        import requests

        mock_get.side_effect = requests.exceptions.HTTPError(
            "Server error"
        )

        articles = fetch_feed("https://example.com/feed")

        self.assertEqual(articles, [])


class TestFilter(unittest.TestCase):

    def make_article(self, published):
        return Article(
            title="Test article",
            url="https://example.com/article",
            published=published,
            summary="",
            source="test"
        )

    def test_recent_article(self):
        published = datetime.now(
            timezone.utc
        ).isoformat()

        self.assertTrue(
            is_recent(self.make_article(published))
        )

    def test_old_article(self):
        published = (
            datetime.now(timezone.utc)
            - timedelta(hours=30)
        ).isoformat()

        self.assertFalse(
            is_recent(self.make_article(published))
        )

    def test_future_article(self):
        published = (
            datetime.now(timezone.utc)
            + timedelta(hours=2)
        ).isoformat()

        self.assertFalse(
            is_recent(self.make_article(published))
        )

    def test_missing_or_invalid_date(self):
        self.assertFalse(
            is_recent(self.make_article(""))
        )

        self.assertFalse(
            is_recent(self.make_article("not a date"))
        )

    def test_filter_recent_articles(self):
        recent = self.make_article(
            datetime.now(timezone.utc).isoformat()
        )

        old = self.make_article(
            (
                datetime.now(timezone.utc)
                - timedelta(hours=30)
            ).isoformat()
        )

        result = filter_recent_articles([recent, old])

        self.assertEqual(result, [recent])


class TestDeduplicator(unittest.TestCase):

    def make_article(self, url):
        return Article(
            title="Test",
            url=url,
            published="",
            summary="",
            source="test"
        )

    def test_remove_tracking_parameters(self):
        result = normalize_url(
            "https://Example.com/article?utm_source=test&fbclid=123"
        )

        self.assertEqual(
            result,
            "https://example.com/article"
        )

    def test_remove_fragment_and_trailing_slash(self):
        result = normalize_url(
            "https://Example.com/article/#section"
        )

        self.assertEqual(
            result,
            "https://example.com/article"
        )

    def test_preserve_legitimate_query_parameters(self):
        result = normalize_url(
            "https://example.com/article?id=10&utm_source=test"
        )

        self.assertEqual(
            result,
            "https://example.com/article?id=10"
        )

    def test_remove_duplicate_articles(self):
        first = self.make_article(
            "https://example.com/article?utm_source=one"
        )

        second = self.make_article(
            "https://example.com/article?utm_source=two"
        )

        third = self.make_article(
            "https://example.com/another-article"
        )

        result = remove_duplicates([first, second, third])

        self.assertEqual(result, [first, third])

    def test_empty_url_is_ignored(self):
        article = self.make_article("")

        result = remove_duplicates([article])

        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
