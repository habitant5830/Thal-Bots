
import logging
import os
import re
import unicodedata
import uuid

import requests
from dotenv import load_dotenv

from core.database import (
    initialize_database,
    create_publication_attempt,
    complete_publication,
    update_publication_attempt,
    release_publication_attempt,
)
from core.deduplicator import normalize_url, remove_duplicates
from core.fetcher import fetch_feed
from core.feeds import FEEDS
from core.filter import filter_recent_articles


load_dotenv()

POSTING_WINDOW_HOURS = int(os.getenv("POSTING_WINDOW_HOURS", "24"))
MAX_ARTICLES_PER_RUN = 3
MAX_STATUS_LENGTH = int(os.getenv("MAX_STATUS_LENGTH", "500"))
MASTODON_TIMEOUT = int(os.getenv("MASTODON_TIMEOUT", "15"))

MASTODON_DRY_RUN = os.getenv(
    "MASTODON_DRY_RUN", "true"
).lower() == "true"

MASTODON_ALLOW_PUBLISH = os.getenv(
    "MASTODON_ALLOW_PUBLISH", "false"
).lower() == "true"


def configure_logging():
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def get_mastodon_config():
    instance = os.getenv(
        "MASTODON_INSTANCE", ""
    ).strip().rstrip("/")

    token = os.getenv(
        "MASTODON_TOKEN", ""
    ).strip()

    if not instance or not token:
        raise RuntimeError(
            "MASTODON_INSTANCE and MASTODON_TOKEN "
            "must be configured."
        )

    return instance, {
        "Authorization": f"Bearer {token}"
    }


def get_trending_hashtags(instance, headers, session):
    endpoint = f"{instance}/api/v1/trends/tags"

    try:
        response = session.get(
            endpoint,
            headers=headers,
            params={"limit": 20},
            timeout=10,
        )
        response.raise_for_status()

        return [
            item["name"]
            for item in response.json()
            if item.get("name")
        ]

    except (requests.RequestException, ValueError, KeyError) as error:
        logging.warning(
            "Could not fetch trending hashtags: %s",
            error,
        )
        return []


def extract_hashtags(article, trending_hashtags=None):
    content = " ".join([
        article.title or "",
        article.summary or "",
    ]).lower()

    topic_rules = {
        "kernel": ["kernel", "linux kernel"],
        "Wayland": ["wayland"],
        "Xorg": ["xorg", "x11"],
        "Gaming": ["gaming", "game", "steam"],
        "Proton": ["proton", "ge-proton"],
        "Firefox": ["firefox"],
        "Privacy": ["privacy", "tracking"],
        "Security": ["security", "vulnerability"],
        "GNOME": ["gnome"],
        "KDE": ["kde plasma", "kde"],
        "Debian": ["debian"],
        "ArchLinux": ["arch linux", "archlinux"],
        "Ubuntu": ["ubuntu"],
        "Fedora": ["fedora"],
        "OpenSource": ["open source", "opensource"],
    }

    hashtags = ["#Linux", "#OpenSource"]
    trending_hashtags = trending_hashtags or []

    for tag in article.tags:
        cleaned_tag = "".join(
            char for char in tag if char.isalnum()
        )

        if cleaned_tag:
            hashtag = f"#{cleaned_tag}"

            if hashtag.lower() not in [
                item.lower() for item in hashtags
            ]:
                hashtags.append(hashtag)

    for hashtag, keywords in topic_rules.items():
        if any(keyword in content for keyword in keywords):
            tag = f"#{hashtag}"

            if tag.lower() not in [
                item.lower() for item in hashtags
            ]:
                hashtags.append(tag)

    for trend in trending_hashtags:
        cleaned_trend = "".join(
            char for char in trend if char.isalnum()
        )

        trend_words = re.sub(
            r"(?<=[a-z0-9])(?=[A-Z])",
            " ",
            trend,
        ).lower()

        if trend_words and re.search(
            rf"(?<!\w){re.escape(trend_words)}(?!\w)",
            content,
        ):
            hashtag = f"#{cleaned_trend}"

            if hashtag.lower() not in [
                item.lower() for item in hashtags
            ]:
                hashtags.append(hashtag)

    return hashtags[:5]


def format_status(article, trending_hashtags=None):
    title = (article.title or "").strip()
    link = (article.url or "").strip()

    if not link:
        return None

    lines = [title or "No title", link]

    hashtags = extract_hashtags(
        article,
        trending_hashtags,
    )

    if hashtags:
        lines.append(" ".join(hashtags))

    return "\n".join(lines)


def publish_status(status, instance, headers, session):
    endpoint = f"{instance}/api/v1/statuses"

    payload = {
        "status": status,
        "visibility": "public",
    }

    try:
        response = session.post(
            endpoint,
            headers=headers,
            data=payload,
            timeout=MASTODON_TIMEOUT,
        )
        response.raise_for_status()

    except requests.RequestException as error:
        response_status = (
            error.response.status_code
            if error.response is not None
            else None
        )

        if (
            response_status is not None
            and 400 <= response_status < 500
        ):
            logging.error(
                "Mastodon rejected the publication: %s",
                error,
            )
            return False

        logging.error(
            "Publication outcome is uncertain: %s",
            error,
        )
        return None

    return True


def normalize_title(title):
    title = unicodedata.normalize("NFKC", title)
    title = title.casefold()
    title = re.sub(r"[^\w\s]", " ", title)
    return " ".join(title.split())


def process_articles(
    articles,
    instance,
    headers,
    session,
    run_id,
    trending_hashtags,
    dry_run=False,
):
    stats = {
        "success_posts": 0,
        "dry_run_posts": 0,
        "duplicate_skips": 0,
        "oversize_skips": 0,
        "invalid_entries": 0,
        "failed_posts": 0,
    }

    for article in articles:
        status = format_status(
            article,
            trending_hashtags,
        )

        if status is None:
            stats["invalid_entries"] += 1
            continue

        if len(status) > MAX_STATUS_LENGTH:
            stats["oversize_skips"] += 1
            logging.info(
                "Skipping over-limit post: %s",
                article.url,
            )
            continue

        canonical_url = normalize_url(article.url)

        if not canonical_url:
            stats["invalid_entries"] += 1
            continue

        if dry_run:
            stats["dry_run_posts"] += 1
            logging.info(
                "[DRY RUN] Eligible post: %s",
                canonical_url,
            )
            continue

        normalized_title = normalize_title(
            article.title or ""
        )

        reserved = create_publication_attempt(
            "mastodon",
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

        result = publish_status(
            status,
            instance,
            headers,
            session,
        )

        if result is True:
            complete_publication(
                "mastodon",
                canonical_url,
                normalized_title,
                run_id,
            )

            stats["success_posts"] += 1
            logging.info("Published: %s", canonical_url)

        elif result is False:
            release_publication_attempt(
                "mastodon",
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
                "mastodon",
                canonical_url,
                run_id,
                "uncertain",
            )

            stats["failed_posts"] += 1
            logging.warning(
                "Keeping reservation because publication outcome "
                "is uncertain: %s",
                canonical_url,
            )

    return stats


def run():
    configure_logging()

    publishing_enabled = (
        not MASTODON_DRY_RUN
        and MASTODON_ALLOW_PUBLISH
    )

    if publishing_enabled:
        logging.warning(
            "Mastodon publishing is ENABLED."
        )
    else:
        logging.info(
            "Mastodon is running in DRY-RUN mode. "
            "No posts will be submitted."
        )

    instance, headers = get_mastodon_config()

    run_id = (
        os.getenv("GITHUB_RUN_ID")
        or uuid.uuid4().hex
    )

    initialize_database("mastodon")

    logging.info("Starting Mastodon publisher.")

    articles = []

    for feed_url in FEEDS:
        articles.extend(fetch_feed(feed_url))

    logging.info(
        "Fetched %s articles across %s feeds.",
        len(articles),
        len(FEEDS),
    )

    recent_articles = filter_recent_articles(
        articles,
        POSTING_WINDOW_HOURS,
    )

    unique_articles = remove_duplicates(
        recent_articles
    )

    articles_to_process = unique_articles[:MAX_ARTICLES_PER_RUN]

    logging.info(
        "Recent articles: %s | Unique articles: %s",
        len(recent_articles),
        len(unique_articles),
    )

    with requests.Session() as session:
        trending_hashtags = get_trending_hashtags(
            instance,
            headers,
            session,
        )

        logging.info(
            "Fetched %s trending hashtags.",
            len(trending_hashtags),
        )

        stats = process_articles(
            articles_to_process,
            instance,
            headers,
            session,
            run_id,
            trending_hashtags,
            dry_run=not publishing_enabled,
        )

    logging.info("Mastodon run summary: %s", stats)


if __name__ == "__main__":
    run()
