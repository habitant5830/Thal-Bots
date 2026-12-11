from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime


DEFAULT_MAX_AGE_HOURS = 24


def is_recent(article, max_age_hours=DEFAULT_MAX_AGE_HOURS):
    if not article.published:
        return False

    try:
        try:
            published = datetime.fromisoformat(
                article.published.replace("Z", "+00:00")
            )
        except ValueError:
            published = parsedate_to_datetime(article.published)

        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=max_age_hours)

        return cutoff <= published <= now

    except (ValueError, TypeError, OverflowError):
        return False


def filter_recent_articles(articles, max_age_hours=DEFAULT_MAX_AGE_HOURS):
    return [
        article for article in articles
        if is_recent(article, max_age_hours)
    ]