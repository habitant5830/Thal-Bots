
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import feedparser
import requests

from core.articles import Article
from core.feeds import FEEDS


HEADERS = {
    "User-Agent": "ThalLinuxBot/1.0 (RSS feed reader)"
}

TIMEOUT = 20
MAX_RETRIES = 3
RETRY_DELAY = 5
MAX_RETRY_DELAY = 60


def get_retry_delay(response, attempt):
    retry_after = response.headers.get("Retry-After")

    if retry_after:
        try:
            return min(float(retry_after), MAX_RETRY_DELAY)
        except ValueError:
            try:
                retry_time = parsedate_to_datetime(retry_after)
                delay = (
                    retry_time - datetime.now(timezone.utc)
                ).total_seconds()

                return min(max(delay, 0), MAX_RETRY_DELAY)
            except (TypeError, ValueError, OverflowError):
                pass

    return min(RETRY_DELAY * (2 ** (attempt - 1)), MAX_RETRY_DELAY)


def fetch_feed(url):
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = requests.get(
                url,
                headers=HEADERS,
                timeout=TIMEOUT
            )

            status_code = response.status_code

            if status_code in (429, 500, 502, 503, 504):
                if attempt < MAX_RETRIES:
                    delay = get_retry_delay(response, attempt)
                    print(
                        f"[RETRY] {url} — HTTP {status_code}, "
                        f"waiting {delay:g}s ({attempt}/{MAX_RETRIES})"
                    )
                    time.sleep(delay)
                    continue

            response.raise_for_status()

            parsed = feedparser.parse(response.content)

            if parsed.bozo and not parsed.entries:
                print(f"[INVALID] {url}")
                return []

            articles = []

            for entry in parsed.entries:
                date_struct = (
                    entry.get("published_parsed")
                    or entry.get("updated_parsed")
                )

                published = entry.get("published") or ""

                if date_struct:
                    try:
                        published = datetime(
                            *date_struct[:6],
                            tzinfo=timezone.utc
                        ).isoformat()
                    except (TypeError, ValueError, OverflowError):
                        published = entry.get("published") or ""

                articles.append(
                    Article(
                        title=str(entry.get("title") or "").strip(),
                        url=str(entry.get("link") or "").strip(),
                        published=str(published).strip(),
                        summary=str(entry.get("summary") or "").strip(),
                        source=url,
                        tags=[
                            str(tag.get("term") or "").strip()
                            for tag in entry.get("tags", [])
                            if tag.get("term")
                        ],
                    )
                )

            print(f"[OK] {url} — {len(articles)} articles")
            return articles

        except requests.exceptions.Timeout:
            if attempt < MAX_RETRIES:
                delay = min(
                    RETRY_DELAY * (2 ** (attempt - 1)),
                    MAX_RETRY_DELAY
                )
                print(f"[RETRY] {url} — timeout, waiting {delay}s")
                time.sleep(delay)
            else:
                print(f"[TIMEOUT] {url}")

        except requests.exceptions.RequestException as error:
            print(f"[ERROR] {url} — {error}")
            return []

        except Exception as error:
            print(f"[ERROR] Failed to parse {url} — {error}")
            return []

    return []


def fetch_all_feeds():
    articles = []

    for feed_url in FEEDS:
        articles.extend(fetch_feed(feed_url))

    return articles
