
import html
import logging
import os
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

from core.database import initialize_database
from core.pipeline import (
    collect_articles,
    configure_logging,
    create_run_id,
    process_articles as run_pipeline,
)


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

    return (
        f"📰 <b>{title}</b>\n"
        f"📡 <i>{source}</i>\n\n"
        f"{summary}\n\n"
        f'🔗 <a href="{safe_link}">Read full article</a>'
    )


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


def process_articles(
    articles,
    endpoint,
    chat_id,
    session,
    run_id,
    dry_run=False,
    max_articles=MAX_ARTICLES_PER_RUN,
):
    """Run Telegram articles through the shared publication pipeline."""

    return run_pipeline(
        platform="telegram",
        articles=articles,
        publish_function=publish_message,
        format_function=format_message,
        run_id=run_id,
        dry_run=dry_run,
        max_articles=max_articles,
        publish_args=(endpoint, chat_id, session),
    )


def run():
    configure_logging()

    publishing_enabled = (
        not TELEGRAM_DRY_RUN
        and TELEGRAM_ALLOW_PUBLISH
    )

    if publishing_enabled:
        logging.warning("Telegram publishing is ENABLED.")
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

    run_id = create_run_id()

    initialize_database("telegram")

    logging.info("Starting Telegram publisher.")

    articles = collect_articles(POSTING_WINDOW_HOURS)

    with requests.Session() as session:
        stats = process_articles(
            articles,
            endpoint,
            chat_id,
            session,
            run_id,
            dry_run=not publishing_enabled,
        )

    logging.info("Telegram run summary: %s", stats)


if __name__ == "__main__":
    run()
