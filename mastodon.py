import logging
import re
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import feedparser
import requests
from dotenv import load_dotenv

import time


# Configuration


load_dotenv()

FEEDS = [
    "https://www.omgubuntu.co.uk/feed",
    "https://www.phoronix.com/rss.php",
    "https://lwn.net/headlines/newrss",
    "https://www.gamingonlinux.com/article_rss.php",
    "https://archlinux.org/feeds/news/",
    "https://bits.debian.org/feeds/atom.xml",
]

DATABASE_PATH = Path(os.getenv("DATABASE_PATH", "bot.db"))
FEED_TIMEOUT = int(os.getenv("FEED_TIMEOUT", "20"))
MASTODON_TIMEOUT = int(os.getenv("MASTODON_TIMEOUT", "15"))
MAX_STATUS_LENGTH = int(os.getenv("MAX_STATUS_LENGTH", "500"))
POSTING_WINDOW_HOURS = int(os.getenv("POSTING_WINDOW_HOURS", "24"))



# Logging and configuration validation


def configure_logging():
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def get_mastodon_config():
    instance = os.getenv("MASTODON_INSTANCE", "").strip().rstrip("/")
    token = os.getenv("MASTODON_TOKEN", "").strip()

    if not instance or not token:
        raise RuntimeError(
            "MASTODON_INSTANCE and MASTODON_TOKEN must be configured."
        )

    return instance, {"Authorization": f"Bearer {token}"}

# Database
def get_database_connection():
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=30)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


def initialize_database(connection):
    with connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS posted_links (
                link TEXT PRIMARY KEY,
                posted_at TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'posted'
            )
            """
        )

        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(posted_links)")
        }

        if "state" not in columns:
            connection.execute(
                "ALTER TABLE posted_links "
                "ADD COLUMN state TEXT NOT NULL DEFAULT 'posted'"
            )

def reserve_link(connection, link):
    cursor = connection.execute(
        """
        INSERT OR IGNORE INTO posted_links (link, posted_at, state)
        VALUES (?, ?, 'pending')
        """,
        (link, datetime.now(timezone.utc).isoformat()),
    )
    connection.commit()
    return cursor.rowcount == 1


def mark_as_posted(connection, link):
    connection.execute(
        """
        UPDATE posted_links
        SET state = 'posted', posted_at = ?
        WHERE link = ? AND state = 'pending'
        """,
        (datetime.now(timezone.utc).isoformat(), link),
    )
    connection.commit()

def report_pending_links(connection):
    pending_links = connection.execute(
        """
        SELECT link, posted_at
        FROM posted_links
        WHERE state = 'pending'
        ORDER BY posted_at
        """
    ).fetchall()

    if not pending_links:
        return

    logging.warning(
        "Found %s unresolved pending publication(s).",
        len(pending_links),
    )

    for link, reserved_at in pending_links:
        logging.warning(
            "Manual reconciliation required: %s (reserved at %s)",
            link,
            reserved_at,
        )

# Feed handling
def get_retry_delay(response, attempt):
    fallback_delay = 2 ** (attempt + 1)

    if response is None:
        return min(fallback_delay, 60)

    retry_after = response.headers.get("Retry-After")

    if not retry_after:
        return min(fallback_delay, 60)

    try:
        delay = int(retry_after)
    except ValueError:
        try:
            retry_date = parsedate_to_datetime(retry_after)

            if retry_date.tzinfo is None:
                retry_date = retry_date.replace(tzinfo=timezone.utc)

            delay = int(
                (retry_date - datetime.now(timezone.utc)).total_seconds()
            )

        except (TypeError, ValueError, OverflowError):
            delay = fallback_delay

    return min(max(delay, 0), 60)

def fetch_feed(url, session, max_retries=3):
    for attempt in range(max_retries + 1):
        try:
            response = session.get(url, timeout=FEED_TIMEOUT)
            response.raise_for_status()
            break

        except requests.RequestException as exc:
            status_code = getattr(exc.response, "status_code", None)

            retryable = (
                status_code is None
                or status_code == 429
                or status_code >= 500
            )

            if not retryable:
                logging.error(
                    "Permanent HTTP error for %s: %s",
                    url,
                    exc,
                )
                return None

            if attempt == max_retries:
                logging.error(
                    "Failed to fetch %s after %s attempts: %s",
                    url,
                    max_retries + 1,
                    exc,
                )
                return None

            delay = get_retry_delay(exc.response, attempt)

            logging.warning(
                "Temporary feed failure (%s/%s): %s. Retrying in %s seconds.",
                attempt + 1,
                max_retries + 1,
                url,
                delay,
            )

            time.sleep(delay)

    parsed_feed = feedparser.parse(response.content)

    if parsed_feed.bozo:
        logging.warning(
            "Feed parser reported a problem for %s: %s",
            url,
            parsed_feed.bozo_exception,
        )

    return parsed_feed


def parse_publication_date(entry):
    parsed_tuple = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed_tuple:
        return datetime(*parsed_tuple[:6], tzinfo=timezone.utc)

    date_text = entry.get("published") or entry.get("updated")
    if not date_text:
        return None

    try:
        parsed_date = parsedate_to_datetime(date_text)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed_date = datetime.fromisoformat(date_text.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None

    if parsed_date.tzinfo is None:
        parsed_date = parsed_date.replace(tzinfo=timezone.utc)

    return parsed_date.astimezone(timezone.utc)


def get_recent_entries(parsed_feed, cutoff):
    for entry in parsed_feed.entries:
        published_at = parse_publication_date(entry)
        if published_at is None:
            logging.debug("Skipping entry without a usable publication date.")
            continue
        if published_at >= cutoff:
            yield entry



# Post formatting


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

    except (requests.RequestException, ValueError, KeyError) as exc:
        logging.warning("Could not fetch trending hashtags: %s", exc)
        return []


def extract_hashtags(entry, trending_hashtags=None):
    content = " ".join([
        entry.get("title", ""),
        entry.get("summary", ""),
        entry.get("description", ""),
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

    for hashtag, keywords in topic_rules.items():
        if any(keyword in content for keyword in keywords):
            tag = f"#{hashtag}"
            if tag not in hashtags:
                hashtags.append(tag)

    
    for tag in entry.get("tags", []):
        raw_term = tag.get("term", "")
        cleaned_term = "".join(
            char for char in raw_term if char.isalnum()
        )

        if cleaned_term:
            hashtag = f"#{cleaned_term}"
            if hashtag.lower() not in [item.lower() for item in hashtags]:
                hashtags.append(hashtag)

    for trend in trending_hashtags:
        cleaned_trend = "".join(
            char for char in trend if char.isalnum()
        )

        trend_words = re.sub(
            r"(?<=[a-z0-9])(?=[A-Z])",
            " ",
            trend
        ).lower()

        if trend_words and re.search(
            rf"(?<!\w){re.escape(trend_words)}(?!\w)",
            content
        ):
            hashtag = f"#{cleaned_trend}"

            if hashtag.lower() not in [item.lower() for item in hashtags]:
                hashtags.append(hashtag)

                    
    return hashtags[:5]



def format_status(entry, trending_hashtags=None):
    title = entry.get("title", "No title").strip()
    link = entry.get("link", "").strip()
    if not link:
        return None

    lines = [title, link]
    hashtags = extract_hashtags(entry, trending_hashtags)
    if hashtags:
        lines.append(" ".join(hashtags))

    return "\n".join(lines)

# Mastodon API
def publish_status(status, instance, headers, session):
    endpoint = f"{instance}/api/v1/statuses"
    payload = {"status": status, "visibility": "public"}

    try:
        response = session.post(
            endpoint,
            headers=headers,
            data=payload,
            timeout=MASTODON_TIMEOUT,
        )
        response.raise_for_status()

    except requests.RequestException as exc:
        status_code = (
            exc.response.status_code
            if exc.response is not None
            else None
        )

        if status_code is not None and 400 <= status_code < 500:
            logging.error("Mastodon rejected the publication: %s", exc)
            return False

        logging.error("Publication outcome is uncertain: %s", exc)
        return None

    return True

# Application
def process_feed(url, instance, headers, session, connection, cutoff, stats, trending_hashtags):
    parsed_feed = fetch_feed(url, session)
    if parsed_feed is None:
        stats["feed_errors"] += 1
        return

    logging.info("Fetched %s entries from %s", len(parsed_feed.entries), url)

    for entry in get_recent_entries(parsed_feed, cutoff):
        status = format_status(entry, trending_hashtags)
        if status is None:
            stats["invalid_entries"] += 1
            continue

        link = entry.get("link", "").strip()

        if len(status) > MAX_STATUS_LENGTH:
            stats["oversize_skips"] += 1
            logging.info("Skipping over-limit post: %s", link)
            continue

        if not reserve_link(connection, link):
            stats["duplicate_skips"] += 1
            logging.debug("Skipping previously reserved or posted link: %s", link)
            continue

        result = publish_status(status, instance, headers, session)

        if result is True:
            mark_as_posted(connection, link)
            stats["success_posts"] += 1
            logging.info("Published: %s", link)

        elif result is False:
            connection.execute(
                "DELETE FROM posted_links WHERE link = ? AND state = 'pending'",
                (link,),
            )
            connection.commit()
            stats["failed_posts"] += 1
            logging.warning("Reservation released after API rejection: %s", link)

        else:
            stats["failed_posts"] += 1
            logging.warning(
                "Keeping reservation because publication outcome is uncertain: %s",
                link,
            )

def main():
    configure_logging()
    instance, headers = get_mastodon_config()

    connection = get_database_connection()

    try:
        initialize_database(connection)
        report_pending_links(connection)

        cutoff = datetime.now(timezone.utc) - timedelta(hours=POSTING_WINDOW_HOURS)

        stats = {
            "success_posts": 0,
            "duplicate_skips": 0,
            "oversize_skips": 0,
            "invalid_entries": 0,
            "failed_posts": 0,
            "feed_errors": 0,
        }

        with requests.Session() as session:
            trending_hashtags = get_trending_hashtags(
                instance, headers, session
            )
            logging.info(
                "Fetched %s trending hashtags.",
                len(trending_hashtags),
            )

            for feed_url in FEEDS:
                process_feed(
                    feed_url,
                    instance,
                    headers,
                    session,
                    connection,
                    cutoff,
                    stats,
                    trending_hashtags,
                )

        logging.info("Run summary: %s", stats)

    finally:
        connection.close()


if __name__ == "__main__":
    main()
