
import logging
import os
import sys

from dotenv import load_dotenv

load_dotenv()

from core.database import initialize_database
from core.filter import filter_recent_articles
from core.pipeline import (
    collect_articles,
    configure_logging,
    create_run_id,
)
from publishers import lemmy, mastodon, telegram


PLATFORMS = ("mastodon", "lemmy", "telegram")

POSTING_WINDOW_HOURS = int(
    os.getenv("POSTING_WINDOW_HOURS", "24")
)


def publishing_enabled(platform):
    return (
        os.getenv(
            f"{platform.upper()}_PUBLISH_ENABLED",
            "false",
        ).lower() == "true"
    )


def initialize_databases():
    for platform in PLATFORMS:
        initialize_database(platform)


def prepare():
    """Collect feeds once and prepare all three publishers."""

    configure_logging()

    if not os.getenv("GITHUB_RUN_ID"):
        raise RuntimeError(
            "GITHUB_RUN_ID is required for unified execution."
        )

    initialize_databases()
    run_id = create_run_id()

    logging.info("Starting unified Thal Bots preparation.")

    all_articles = collect_articles(include_expired=True)

    recent_articles = filter_recent_articles(
        all_articles,
        POSTING_WINDOW_HOURS,
    )

    logging.info(
        "Shared collection: %s total articles, %s recent articles.",
        len(all_articles),
        len(recent_articles),
    )

    logging.info("Preparing Mastodon.")
    mastodon.run(articles=recent_articles)

    logging.info("Preparing Telegram.")
    telegram.run(articles=recent_articles)

    if publishing_enabled("lemmy"):
        logging.info("Reserving Lemmy articles.")
        lemmy.reserve_feeds(
            run_id,
            articles=all_articles,
        )
    else:
        logging.info("Lemmy publishing disabled; running dry-run.")
        lemmy.process_dry_run(articles=all_articles)

    logging.info("Unified preparation completed.")


def publish():
    """Publish Lemmy articles after reservations have been persisted."""

    configure_logging()

    if not os.getenv("GITHUB_RUN_ID"):
        raise RuntimeError(
            "GITHUB_RUN_ID is required for unified execution."
        )

    initialize_databases()

    if not publishing_enabled("lemmy"):
        logging.info("Lemmy publishing is disabled. Skipping.")
        return

    run_id = create_run_id()

    logging.info("Starting Lemmy publication stage.")
    lemmy.publish_reserved(run_id)

    logging.info("Unified publication stage completed.")


def main():
    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: python main.py {prepare|publish}"
        )

    command = sys.argv[1].lower()

    if command == "prepare":
        prepare()
    elif command == "publish":
        publish()
    else:
        raise SystemExit(
            "Unknown command. Use prepare or publish."
        )


if __name__ == "__main__":
    main()
