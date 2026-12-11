
import os
import re
import sys
import time
import logging
import unicodedata
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv

from core.database import (
    initialize_database,
    article_exists,
    record_article,
    create_publication_attempt,
    get_pending_articles,
    complete_publication,
    update_publication_attempt,
    get_state,
    set_state,
)
from core.deduplicator import normalize_url
from core.fetcher import fetch_feed
from core.feeds import FEEDS

load_dotenv()

DRY_RUN = os.getenv("DRY_RUN", "true").lower() == "true"
ALLOW_PUBLISH = os.getenv("ALLOW_PUBLISH", "false").lower() == "true"

MAX_ARTICLES_PER_RUN = 10
POSTING_WINDOW_HOURS = 24
COOLDOWN_SECONDS = 2 * 60 * 60
LEMMY_TIMEOUT = 15


def configure_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )


def normalize_title(title):
    title = unicodedata.normalize("NFKC", title)
    title = title.casefold()
    title = re.sub(r"[^\w]+", " ", title)
    return " ".join(title.split())


def get_lemmy_config():
    instance = os.getenv("LEMMY_INSTANCE", "").rstrip("/")
    token = os.getenv("JWT_TOKEN", "")
    community_id = os.getenv("COMMUNITY_ID", "")

    if not instance:
        raise ValueError("LEMMY_INSTANCE is missing from .env")

    if not token:
        raise ValueError("JWT_TOKEN is missing from .env")

    if not community_id:
        raise ValueError("COMMUNITY_ID is missing from .env")

    if not instance.startswith(("https://", "http://")):
        raise ValueError("LEMMY_INSTANCE must use HTTP or HTTPS")

    try:
        community_id = int(community_id)
    except ValueError as error:
        raise ValueError("COMMUNITY_ID must be an integer") from error

    if community_id <= 0:
        raise ValueError("COMMUNITY_ID must be positive")

    return instance, token, community_id


def is_older_than_window(article):
    """Skip articles older than the configured posting window."""

    if not article.published:
        return False

    try:
        published = datetime.fromisoformat(
            article.published.replace("Z", "+00:00")
        )

        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)

        age = datetime.now(timezone.utc) - published

        return age.total_seconds() > POSTING_WINDOW_HOURS * 3600

    except (ValueError, TypeError, OverflowError):
        logging.warning("Could not interpret publication date: %s", article.title)
        return False


def should_skip_article(article):
    """Apply duplicate, subscription and age filters."""

    canonical_url = normalize_url(article.url)
    title = article.title or "Untitled article"

    if article_exists("lemmy", canonical_url):
        logging.info("Skipping duplicate: %s", title)
        return True

    if "[$]" in title or "Weekly Edition" in title:
        logging.info("Skipping subscription/weekly article: %s", title)

        record_article(
            "lemmy",
            canonical_url,
            normalize_title(title),
            "expired",
        )
        return True

    if is_older_than_window(article):
        logging.info("Skipping old article: %s", title)

        record_article(
            "lemmy",
            canonical_url,
            normalize_title(title),
            "expired",
        )
        return True

    return False


def publish_article(title, link, source):
    """Publish one article to the configured Lemmy community."""

    if DRY_RUN or not ALLOW_PUBLISH:
        raise RuntimeError(
            "Publishing blocked. Both DRY_RUN=false and "
            "ALLOW_PUBLISH=true are required."
        )

    instance, token, community_id = get_lemmy_config()

    post_data = {
        "community_id": community_id,
        "name": title,
        "url": link,
        "body": f"Source: {source}",
    }

    headers = {
        "Authorization": f"Bearer {token}",
    }

    try:
        response = requests.post(
            f"{instance}/api/v3/post",
            json=post_data,
            headers=headers,
            timeout=LEMMY_TIMEOUT,
        )

        if response.status_code in (200, 201):
            logging.info("Successfully published: %s", title)
            return True

        logging.error(
            "Lemmy returned HTTP %s for: %s",
            response.status_code,
            title,
        )

    except requests.RequestException as error:
        logging.error("Lemmy request failed for %s: %s", title, error)

    return False


def get_last_batch_time():
    value = get_state("lemmy", "last_batch_time")

    if value is None:
        return None

    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise RuntimeError(
            "Invalid Lemmy batch cooldown timestamp in database."
        ) from error


def save_last_batch_time(timestamp):
    set_state("lemmy", "last_batch_time", str(timestamp))


def batch_cooldown_active():
    last_run = get_last_batch_time()

    if last_run is None:
        return False

    elapsed = time.time() - last_run

    if elapsed < COOLDOWN_SECONDS:
        remaining = int((COOLDOWN_SECONDS - elapsed) / 60)

        logging.info(
            "Batch cooldown active. Try again in %s minutes.",
            remaining,
        )
        return True

    return False


def collect_articles():
    """Fetch articles from the shared RSS feeds."""

    articles = []

    for feed_url in FEEDS:
        articles.extend(fetch_feed(feed_url))

    return articles


def process_dry_run():
    """Show eligible articles without publishing or reserving them."""

    articles = collect_articles()
    eligible_count = 0

    for article in articles:
        if eligible_count >= MAX_ARTICLES_PER_RUN:
            break

        if not article.url:
            continue

        if should_skip_article(article):
            continue

        logging.info("[DRY RUN] Would publish: %s", article.title)
        eligible_count += 1

    logging.info(
        "Dry-run complete. Eligible articles: %s",
        eligible_count,
    )

    return eligible_count


def reserve_feeds(run_id):
    """Reserve eligible articles for one workflow run."""

    articles = collect_articles()
    reserved_count = 0

    for article in articles:
        if reserved_count >= MAX_ARTICLES_PER_RUN:
            break

        if not article.url:
            continue

        if should_skip_article(article):
            continue

        canonical_url = normalize_url(article.url)
        normalized_title = normalize_title(article.title or "")

        reserved = create_publication_attempt(
            "lemmy",
            canonical_url,
            normalized_title,
            article.source,
            run_id,
            article.title or "Untitled article",
        )

        if reserved:
            reserved_count += 1
            logging.info("Reserved: %s", article.title)

    logging.info(
        "Reservation complete. Articles reserved: %s",
        reserved_count,
    )

    return reserved_count


def publish_reserved(run_id):
    """Publish only articles reserved by the specified workflow run."""

    if DRY_RUN or not ALLOW_PUBLISH:
        raise RuntimeError(
            "Publishing blocked. Both DRY_RUN=false and "
            "ALLOW_PUBLISH=true are required."
        )

    pending_articles = get_pending_articles("lemmy", run_id)
    posted_count = 0

    for article in pending_articles:
        url = article["canonical_url"]
        title = article["article_title"]
        source = article["source"]

        logging.info("Attempting reserved article: %s", title)

        if publish_article(title, url, source):
            complete_publication(
                "lemmy",
                url,
                normalize_title(title),
                run_id,
            )
            posted_count += 1
            logging.info("Publication recorded: %s", title)

        else:
            # Do not retry automatically: the request may have succeeded
            # even if the response was lost.
            update_publication_attempt(
                "lemmy",
                url,
                run_id,
                "uncertain",
            )
            logging.warning(
                "Outcome uncertain; automatic retry prohibited: %s",
                title,
            )

    logging.info(
        "Publication stage complete. Confirmed posts: %s",
        posted_count,
    )

    if posted_count >= MAX_ARTICLES_PER_RUN:
        save_last_batch_time(time.time())
        logging.info("Maximum batch reached. Two-hour cooldown activated.")

    return posted_count


def run(command=None):
    configure_logging()

    if command is None:
        if len(sys.argv) == 1:
            if not DRY_RUN:
                raise SystemExit(
                    "Production requires an explicit command: reserve or publish."
                )
            command = "dry-run"

        elif len(sys.argv) == 2:
            command = sys.argv[1]

        else:
            raise SystemExit(
                "Usage: python -m publishers.lemmy [dry-run|reserve|publish]"
            )

    if command not in ("dry-run", "reserve", "publish"):
        raise SystemExit(
            "Usage: python -m publishers.lemmy [dry-run|reserve|publish]"
        )

    if command == "dry-run" and not DRY_RUN:
        raise RuntimeError("Dry-run requires DRY_RUN=true.")

    if command in ("reserve", "publish") and not os.getenv("GITHUB_RUN_ID"):
        raise RuntimeError(
            "GITHUB_RUN_ID is required for staged execution."
        )

    run_id = os.getenv("GITHUB_RUN_ID")

    logging.info("Starting Lemmy RSS publisher")
    logging.info("Mode: %s", "DRY RUN" if DRY_RUN else "PRODUCTION")

    initialize_database("lemmy")

    if command in ("dry-run", "reserve"):
        if batch_cooldown_active():
            logging.info("Cooldown active. Skipping this run.")
            return

    if command == "dry-run":
        process_dry_run()

    elif command == "reserve":
        reserve_feeds(run_id)

    elif command == "publish":
        publish_reserved(run_id)


if __name__ == "__main__":
    run()
