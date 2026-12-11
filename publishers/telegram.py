
import html
import logging
import os
import uuid
from urllib.parse import urlparse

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
TELEGRAM_TIMEOUT = int(os.getenv("TELEGRAM_TIMEOUT", "15"))

TELEGRAM_DRY_RUN = os.getenv(
    "TELEGRAM_DRY_RUN", "true"
).lower() == "true"

TELEGRAM_ALLOW_PUBLISH = os.getenv(
    "TELEGRAM_ALLOW_PUBLISH", "false"
).lower() == "true"


def configure_logging():
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def get_telegram_config():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    if not token or not chat_id:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID "
            "must be configured."
        )

    return (
        f"https://api.telegram.org/bot{token}/sendMessage",
        chat_id,
    )


def clean_summary(summary):
    summary = html.unescape(summary or "")
    summary = html.escape(
        summary.replace("\n", " ").strip()
    )

    if len(summary) > 300:
        summary = summary[:297].rstrip() + "..."

    return summary


def get_source_name(source):
    hostname = urlparse(source).hostname or source
    return hostname.removeprefix("www.")


def format_message(article):
    title = html.escape(
        (article.title or "No title").strip()
    )

    source = html.escape(
        get_source_name(article.source)
    )

    summary = clean_summary(article.summary)

    link = (article.url or "").strip()

    if not link:
        return None

    safe_link = html.escape(link, quote=True)

    message = (
        f"📰 <b>{title}</b>\n"
        f"📡 <i>{source}</i>\n\n"
        f"{summary}\n\n"
        f'🔗 <a href="{safe_link}">Read full article</a>'
    )

    return message


def publish_message(message, endpoint, chat_id, session):
    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }

    try:
        response = session.post(
            endpoint,
            json=payload,
            timeout=TELEGRAM_TIMEOUT,
        )

        response.raise_for_status()

        result = response.json()

        if not result.get("ok"):
            logging.error(
                "Telegram rejected the message: %s",
                result.get("description", "Unknown error"),
            )
            return False

        return True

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
                "Telegram rejected the publication: %s",
                error,
            )
            return False

        logging.error(
            "Telegram publication outcome is uncertain: %s",
            error,
        )
        return None

    except ValueError as error:
        logging.error(
            "Could not interpret Telegram API response: %s",
            error,
        )
        return None


def normalize_title(title):
    import re
    import unicodedata

    title = unicodedata.normalize("NFKC", title)
    title = title.casefold()
    title = re.sub(r"[^\w\s]", " ", title)

    return " ".join(title.split())


def process_articles(
    articles,
    endpoint,
    chat_id,
    session,
    run_id,
    dry_run=False,
):
    stats = {
        "success_posts": 0,
        "dry_run_posts": 0,
        "duplicate_skips": 0,
        "invalid_entries": 0,
        "failed_posts": 0,
    }

    for article in articles:
        message = format_message(article)

        if message is None:
            stats["invalid_entries"] += 1
            continue

        canonical_url = normalize_url(article.url)

        if not canonical_url:
            stats["invalid_entries"] += 1
            continue

        normalized_title = normalize_title(
            article.title or ""
        )

        if dry_run:
            stats["dry_run_posts"] += 1
            logging.info(
                "[DRY RUN] Eligible Telegram post: %s",
                canonical_url,
            )
            continue

        reserved = create_publication_attempt(
            "telegram",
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

        result = publish_message(
            message,
            endpoint,
            chat_id,
            session,
        )

        if result is True:
            complete_publication(
                "telegram",
                canonical_url,
                normalized_title,
                run_id,
            )

            stats["success_posts"] += 1
            logging.info("Published: %s", canonical_url)

        elif result is False:
            release_publication_attempt(
                "telegram",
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
                "telegram",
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
        not TELEGRAM_DRY_RUN
        and TELEGRAM_ALLOW_PUBLISH
    )

    if publishing_enabled:
        logging.warning(
            "Telegram publishing is ENABLED."
        )
    else:
        logging.info(
            "Telegram is running in DRY-RUN mode. "
            "No messages will be sent."
        )

    if TELEGRAM_DRY_RUN:
        endpoint = None
        chat_id = None
    else:
        endpoint, chat_id = get_telegram_config()

    run_id = (
        os.getenv("GITHUB_RUN_ID")
        or uuid.uuid4().hex
    )

    initialize_database("telegram")

    logging.info("Starting Telegram publisher.")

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

    articles_to_process = unique_articles[
        :MAX_ARTICLES_PER_RUN
    ]

    logging.info(
        "Recent articles: %s | Unique articles: %s | "
        "Selected for processing: %s",
        len(recent_articles),
        len(unique_articles),
        len(articles_to_process),
    )

    with requests.Session() as session:
        stats = process_articles(
            articles_to_process,
            endpoint,
            chat_id,
            session,
            run_id,
            dry_run=not publishing_enabled,
        )

    logging.info("Telegram run summary: %s", stats)


if __name__ == "__main__":
    run()
