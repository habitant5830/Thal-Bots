
import logging
import os
import uuid

from core.articles import normalize_title
from core.database import (
    create_publication_attempt,
    complete_publication,
    release_publication_attempt,
    update_publication_attempt,
)
from core.deduplicator import normalize_url, remove_duplicates
from core.fetcher import fetch_all_feeds
from core.filter import filter_recent_articles


def configure_logging():
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def create_run_id():
    return os.getenv("GITHUB_RUN_ID") or uuid.uuid4().hex


def collect_articles(max_age_hours=24):
    """Fetch feeds, filter old articles, and remove duplicates."""

    articles = fetch_all_feeds()

    logging.info("Fetched %s articles.", len(articles))

    recent_articles = filter_recent_articles(
        articles,
        max_age_hours,
    )

    unique_articles = remove_duplicates(recent_articles)

    logging.info(
        "Recent articles: %s | Unique articles: %s",
        len(recent_articles),
        len(unique_articles),
    )

    return unique_articles


def process_articles(
    platform,
    articles,
    publish_function,
    format_function,
    run_id,
    dry_run=False,
    max_articles=3,
    format_args=(),
    publish_args=(),
    max_content_length=None,
):
    """Shared reservation and immediate publication workflow."""

    stats = {
        "success_posts": 0,
        "dry_run_posts": 0,
        "duplicate_skips": 0,
        "oversize_skips": 0,
        "invalid_entries": 0,
        "failed_posts": 0,
    }

    selected_articles = 0

    for article in articles:
        if selected_articles >= max_articles:
            break

        content = format_function(article, *format_args)

        if content is None:
            stats["invalid_entries"] += 1
            continue

        if (
            max_content_length is not None
            and len(content) > max_content_length
        ):
            stats["oversize_skips"] += 1

            logging.info(
                "Skipping over-limit %s post: %s",
                platform,
                article.url,
            )
            continue

        canonical_url = normalize_url(article.url)

        if not canonical_url:
            stats["invalid_entries"] += 1
            continue

        normalized_title = normalize_title(article.title or "")

        if dry_run:
            stats["dry_run_posts"] += 1
            selected_articles += 1

            logging.info(
                "[DRY RUN] Eligible %s post: %s",
                platform,
                canonical_url,
            )
            continue

        reserved = create_publication_attempt(
            platform,
            canonical_url,
            normalized_title,
            article.source,
            run_id,
            article.title or "",
        )

        if not reserved:
            stats["duplicate_skips"] += 1

            logging.debug(
                "Skipping previously processed or reserved article: %s",
                canonical_url,
            )
            continue

        selected_articles += 1

        result = publish_function(
            content,
            *publish_args,
        )

        if result is True:
            complete_publication(
                platform,
                canonical_url,
                normalized_title,
                run_id,
            )

            stats["success_posts"] += 1

            logging.info("Published: %s", canonical_url)

        elif result is False:
            release_publication_attempt(
                platform,
                canonical_url,
                run_id,
            )

            stats["failed_posts"] += 1

            logging.warning(
                "Reservation released after API rejection: %s",
                canonical_url,
            )

        else:
            update_publication_attempt(
                platform,
                canonical_url,
                run_id,
                "uncertain",
            )

            stats["failed_posts"] += 1

            logging.warning(
                "Publication outcome uncertain: %s",
                canonical_url,
            )

    return stats
