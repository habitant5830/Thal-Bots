import os
import requests
import feedparser
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

# import .env
from dotenv import load_dotenv
load_dotenv()

from pathlib import Path

instance = os.environ["MASTODON_INSTANCE"]
token = os.environ["MASTODON_TOKEN"]
headers = {"Authorization": f"Bearer {token}"}

# reverse strip
instance = instance.rstrip('/')

FEEDS = [
    "https://www.omgubuntu.co.uk/feed",
    "https://www.phoronix.com/rss.php",       
    "https://lwn.net/headlines/newrss",              
    "https://www.gamingonlinux.com/article_rss.php",                
    "https://archlinux.org/feeds/news/",           
    "https://bits.debian.org/feeds/atom.xml",
    "https://fedoramagazine.org/feed/"
]

oversize_skips = 0
posted_skips = 0
success_posts = 0

posted_file = Path("posted.txt")
seen = set()

if posted_file.exists():
    seen = set(posted_file.read_text(encoding="utf-8").splitlines())
    
cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

for url in FEEDS:
    d = feedparser.parse(url)

    # Temporary diagnostic prints
    '''print(url)
    print(getattr(d, "status", None))
    print(len(d.entries))
    print(d.bozo)'''

    for entry in d.entries:
        publish_date = entry.get("published") or entry.get("updated")
        try:
            parsed_publish_date = parsedate_to_datetime(publish_date)
        except (TypeError, ValueError):
            try:
                parsed_publish_date = datetime.fromisoformat(publish_date)
            except (TypeError, ValueError):
                continue
        
        if parsed_publish_date.tzinfo is None:
            parsed_publish_date = parsed_publish_date.replace(tzinfo=timezone.utc)

        if parsed_publish_date < cutoff:
            continue
        else:
            # Extracting details from entry
            title = entry.get("title", "No title")
            link = entry.get("link", "")
            tags = entry.get("tags", [])

            # De-duplicate link
            if not link or link in seen:
                posted_skips = posted_skips + 1
                print("Skipping already posted link.")
                continue

            # Curating hashtags
            hashtags = []
            for tag_item in tags:
                raw_term = tag_item.get("term", "")
                cleaned = "".join(ch for ch in raw_term if ch.isalnum())
                if len(cleaned) != 0:
                    hashtags.append(f"#{cleaned}")

            status_text = f"{title}\n{link}"
            
            # Creating tag lines (Actual Hashtag)
            tag_line = " ".join(hashtags)
            if tag_line:
                # Executes if hashtags present
                status_text = f"{title}\n{link}\n{tag_line}"
            else:
                status_text = f"{title}\n{link}"

            # Check mastodon character limit match
            if len(status_text) > 500:
                oversize_skips = oversize_skips + 1
                print("Post contains more than 500 characters")
                continue
            else:
                payload = {"status": status_text, "visibility": "public"}
                try:
                    response = requests.post(f"{instance}/api/v1/statuses", headers=headers, data=payload, timeout=10)
                    response.raise_for_status()
                except requests.RequestException as exc:
                    print(f"Failed to post {link}: {exc}")
                    continue
                seen.add(link)
                success_posts = success_posts + 1
                # write into posted.txt
                with posted_file.open("a", encoding="utf-8") as f:
                    f.write(f"{link}\n")

print("No. of posts skipped that exceeds mastodon character limit: ",oversize_skips)
print("No. of duplicate posts skipped: ",posted_skips)
print("No. of posts successfully posted: ",success_posts)