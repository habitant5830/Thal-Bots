
import logging
import os
import uuid

from core.deduplicator import remove_duplicates
from core.fetcher import fetch_all_feeds
from core.filter import filter_recent_articles
from core.publication import (
    reserve_article,
    record_publication_result,
)


def configure_logging():
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def create_run_id():
    return os.getenv("GITHUB_RUN_ID") or uuid.uuid4().hex


def collect_articles(max_age_hours=24, include_expired=False):
    """
    Fetch and deduplicate feeds.

    include_expired=True preserves older articles for publishers
    that need to record them, such as Lemmy.
    """

    articles = fetch_all_feeds()

    logging.info("Fetched %s articles.", len(articles))

    if include_expired:
        candidates = articles
        logging.info(
            "Keeping all fetched articles for platform-specific filtering."
        )
    else:
        candidates = filter_recent_articles(
            articles,
            max_age_hours,
        )

        logging.info(
            "Recent articles: %s",
            len(candidates),
        )

    unique_articles = remove_duplicates(candidates)

    logging.info(
        "Unique articles: %s",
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
    """Process articles through the shared immediate-publication workflow."""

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

        from core.deduplicator import normalize_url

        canonical_url = normalize_url(article.url)

        if not canonical_url:
            stats["invalid_entries"] += 1
            continue

        if dry_run:
            stats["dry_run_posts"] += 1
            selected_articles += 1

            logging.info(
                "[DRY RUN] Eligible %s post: %s",
                platform,
                canonical_url,
            )
            continue

        reservation = reserve_article(
            platform,
            article,
            run_id,
        )

        if reservation is None:
            stats["duplicate_skips"] += 1
            continue

        canonical_url, normalized_title = reservation
        selected_articles += 1

        result = publish_function(
            content,
            *publish_args,
        )

        outcome = record_publication_result(
            platform,
            canonical_url,
            normalized_title,
            run_id,
            result,
        )

        if outcome == "posted":
            stats["success_posts"] += 1
        else:
            stats["failed_posts"] += 1

    return stats
